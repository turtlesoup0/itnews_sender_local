"""
수신거부 서버 (이 Mac 에서 실행, Cloudflare 터널로만 공개)

GET  /?token=...  확인 화면. 메일 보안 검사기가 링크를 미리 열어도 명단은 바뀌지 않는다.
POST /?token=...  수신거부 처리. 화면의 버튼과 메일 앱의 원클릭(RFC 8058)이 함께 쓴다.

인터넷에 노출되므로 표준 라이브러리만 쓰고, .env 에서는 서명 키 하나만 읽는다.
토큰과 이메일 주소는 로그에 남기지 않는다.
"""
import logging
import os
import sqlite3
import sys
import threading
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.unsubscribe_token import verify_token  # noqa: E402

MAX_TOKEN = 1024
MAX_BODY = 1024
MAX_WORKERS = 16
MIN_SECRET = 32

logger = logging.getLogger(__name__)
# verify_token 은 이메일 주소를 (위조된 것까지) 로그에 쓴다
logging.getLogger("src.unsubscribe_token").disabled = True

PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
body {{ font-family: -apple-system, sans-serif; max-width: 30rem; margin: 4rem auto; padding: 0 1rem; text-align: center; color: #222; }}
button {{ font-size: 1.1rem; padding: .8rem 2rem; border: 0; border-radius: .5rem; background: #b3261e; color: #fff; }}
</style></head>
<body><h1>{title}</h1><p>{text}</p>{form}</body></html>"""
BUTTON = '<form method="post"><button type="submit">수신 거부</button></form>'

HEADERS = {
    "Content-Type": "text/html; charset=utf-8",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                               "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=31536000",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex, nofollow",
}


def unsubscribe(db_path: str, email: str) -> None:
    """명단에서 발송 대상을 해제한다. 이미 해제됐거나 없는 주소면 아무 일도 없다."""
    uri = Path(db_path).resolve().as_uri() + "?mode=rw"  # 없는 DB 를 새로 만들지 않는다
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as con, con:
        con.execute(
            "UPDATE recipients SET status = 'unsubscribed', unsubscribed_at = ? "
            "WHERE email = ? AND status = 'active'",
            (datetime.now(timezone.utc).isoformat(), email),
        )


class Handler(BaseHTTPRequestHandler):
    timeout = 10  # 느리게 보내며 연결을 붙잡는 요청 차단
    server_version = "unsub"
    sys_version = ""

    def log_message(self, *args):
        """기본 로그는 토큰이 든 주소를 그대로 남기므로 쓰지 않는다."""

    def reply(self, code, title, text, form=""):
        body = PAGE.format(title=title, text=text, form=form).encode("utf-8")
        self.send_response(code)
        for k, v in HEADERS.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        logger.info("%s %d", self.command, code)

    def email(self):
        """요청을 검사하고 토큰의 이메일을 돌려준다. 거절했으면 None."""
        if (self.headers.get("Host") or "").lower() != self.server.public_host:
            self.reply(421, "잘못된 요청", "주소를 확인해 주세요.")
            return None
        if self.headers.get("X-Forwarded-Proto") == "http":  # 터널이 붙이는 원래 접속 방식
            self.reply(400, "잘못된 요청", "https 주소로 접속해 주세요.")
            return None
        url = urlsplit(self.path)
        if url.path != "/":
            self.reply(404, "없는 페이지", "주소를 확인해 주세요.")
            return None
        tokens = parse_qs(url.query).get("token", [])
        if len(tokens) == 1 and len(tokens[0]) <= MAX_TOKEN:
            ok, email = verify_token(tokens[0], self.server.secret)
            if ok:
                return email
        self.reply(400, "유효하지 않은 링크", "가장 최근에 받은 메일의 링크를 이용해 주세요.")
        return None

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, "ok", "")
        elif self.email():
            self.reply(200, "IT뉴스 수신 거부", "아래 버튼을 누르면 더 이상 메일을 보내지 않습니다.", BUTTON)

    do_HEAD = do_GET

    def do_POST(self):
        length = self.headers.get("Content-Length", "0")
        if not (length.isascii() and length.isdigit()):
            return self.reply(400, "잘못된 요청", "다시 시도해 주세요.")
        if int(length) > MAX_BODY:
            return self.reply(413, "잘못된 요청", "다시 시도해 주세요.")
        self.rfile.read(int(length))
        email = self.email()
        if not email:
            return
        try:
            unsubscribe(self.server.db_path, email)
        except sqlite3.Error as e:
            logger.error("명단 변경 실패: %s", type(e).__name__)
            return self.reply(500, "처리하지 못했습니다", "잠시 후 다시 시도해 주세요.")
        self.reply(200, "수신 거부 완료", "더 이상 메일을 보내지 않습니다.")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, secret, db_path, public_host):
        self.secret, self.db_path, self.public_host = secret, db_path, public_host.lower()
        self.slots = threading.BoundedSemaphore(MAX_WORKERS)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(timeout=5):  # 동시 처리 수 제한
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        logger.warning("요청 처리 오류: %s", getattr(sys.exc_info()[0], "__name__", "?"))


def create_server(address, secret, db_path, public_host):
    if len(secret) < MIN_SECRET:
        raise ValueError("UNSUBSCRIBE_SECRET 이 없거나 %d자보다 짧습니다" % MIN_SECRET)
    return Server(address, secret, db_path, public_host)


def read_secret(env_file: Path) -> str:
    for line in env_file.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "UNSUBSCRIBE_SECRET":
            return value.strip().strip("\"'")
    return ""


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    server = create_server(
        ("127.0.0.1", int(os.environ.get("UNSUB_PORT", "8031"))),
        read_secret(ROOT / ".env"),
        str(ROOT / "data" / "itnews_sender.db"),
        os.environ["UNSUB_HOST"],
    )
    logger.info("수신거부 서버 시작 %s:%d", *server.server_address)
    server.serve_forever()


if __name__ == "__main__":
    main()
