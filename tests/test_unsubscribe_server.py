"""수신거부 서버 테스트. 임시 DB 만 쓰고 메일은 보내지 않는다."""
import http.client
import logging
import sqlite3
import threading

import pytest

from src.api.unsubscribe_server import create_server
from src.unsubscribe_token import generate_token

SECRET = "unit-test-secret-" + "k" * 32
HOST = "unsub.example.com"
EMAIL = "reader@example.com"
OTHER = "other@example.com"


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "t.db"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE recipients (email TEXT PRIMARY KEY, name TEXT, status TEXT, "
        "created_at TEXT, unsubscribed_at TEXT, last_delivery_date TEXT)"
    )
    for e in (EMAIL, OTHER):
        con.execute("INSERT INTO recipients VALUES (?, 'n', 'active', 'c', NULL, NULL)", (e,))
    con.commit()
    con.close()
    return str(path)


@pytest.fixture
def server(db):
    s = create_server(("127.0.0.1", 0), SECRET, db, HOST)
    t = threading.Thread(target=s.serve_forever, daemon=True)
    t.start()
    yield s
    s.shutdown()
    s.server_close()


def call(server, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    c.request(method, path, body=body, headers=dict({"Host": HOST}, **(headers or {})))
    r = c.getresponse()
    text = r.read().decode("utf-8")
    c.close()
    return r, text


def status(db, email=EMAIL):
    con = sqlite3.connect(db)
    try:
        return con.execute(
            "SELECT status, unsubscribed_at FROM recipients WHERE email = ?", (email,)
        ).fetchone()
    finally:
        con.close()


def link(email=EMAIL, secret=SECRET):
    return "/?token=" + generate_token(email, secret)


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_opening_the_link_changes_nothing(server, db, method):
    r, text = call(server, method, link())
    assert r.status == 200
    assert status(db) == ("active", None)
    assert EMAIL not in text


def test_post_unsubscribes_only_that_person(server, db):
    r, _ = call(server, "POST", link(), "")
    assert r.status == 200
    assert status(db)[0] == "unsubscribed" and status(db)[1]
    assert status(db, OTHER) == ("active", None)


def test_mail_client_one_click(server, db):
    r, _ = call(server, "POST", link(), "List-Unsubscribe=One-Click",
                {"Content-Type": "application/x-www-form-urlencoded"})
    assert r.status == 200
    assert status(db)[0] == "unsubscribed"


def test_repeat_keeps_first_time(server, db):
    call(server, "POST", link(), "")
    first = status(db)
    r, _ = call(server, "POST", link(), "")
    assert r.status == 200
    assert status(db) == first


@pytest.mark.parametrize("path", [
    "/", "/?token=", "/?token=abc", "/?token=" + "A" * 5000,
    link(secret="wrong"), link() + "&token=x", "/?token=%ED%95%9C%EA%B8%80",
])
def test_bad_tokens_are_refused(server, db, path):
    for method in ("GET", "POST"):
        r, _ = call(server, method, path, "" if method == "POST" else None)
        assert r.status == 400
    assert status(db) == ("active", None)


def test_unknown_address_looks_the_same_as_done(server):
    known = call(server, "POST", link(), "")
    unknown = call(server, "POST", link("nobody@example.com"), "")
    assert (known[0].status, known[1]) == (unknown[0].status, unknown[1])


def test_wrong_host_path_method_and_big_body(server, db):
    assert call(server, "GET", link(), headers={"Host": "evil.example"})[0].status == 421
    assert call(server, "GET", "/admin")[0].status == 404
    assert call(server, "PUT", link(), "")[0].status == 501
    assert call(server, "POST", link(), "x" * 5000)[0].status == 413
    assert call(server, "POST", link(), "", {"Content-Length": "abc"})[0].status == 400
    assert status(db) == ("active", None)


def test_health_and_security_headers(server):
    assert call(server, "GET", "/health")[0].status == 200
    r, _ = call(server, "GET", link())
    assert "default-src 'none'" in r.getheader("Content-Security-Policy")
    assert "frame-ancestors 'none'" in r.getheader("Content-Security-Policy")
    assert r.getheader("Referrer-Policy") == "no-referrer"
    assert r.getheader("Cache-Control") == "no-store"
    assert r.getheader("X-Content-Type-Options") == "nosniff"
    assert "Python" not in (r.getheader("Server") or "")


def test_logs_have_no_token_or_address(server, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    path = link()
    call(server, "GET", path)
    call(server, "POST", path, "")
    call(server, "GET", link(secret="wrong"))
    out = caplog.text + "".join(capfd.readouterr())
    assert EMAIL not in out and path[8:30] not in out


def test_db_failure_is_not_reported_as_success(server):
    server.db_path = "/nonexistent/dir/x.db"
    assert call(server, "POST", link(), "")[0].status == 500


def test_weak_or_missing_secret_refuses_to_start(db):
    for bad in ("", "short"):
        with pytest.raises(ValueError):
            create_server(("127.0.0.1", 0), bad, db, HOST)


def test_mail_link_and_header_work_end_to_end(server, db):
    """발송 코드가 만든 링크·헤더를 실제 서버에 그대로 보내 본다 (메일 발송 없음)."""
    import re
    from email import message_from_bytes
    from unittest.mock import Mock

    from src.email_sender import EmailSender

    sender = EmailSender()
    sender.config = Mock(GMAIL_USER="s@example.com", ADMIN_EMAIL="a@example.com")
    sender.unsubscribe_secret = SECRET
    sender.unsubscribe_url_base = "https://" + HOST
    msg = sender._assemble_message(EMAIL, {
        "subject": "s", "itfind_info": None, "is_itfind_only": False,
        "toc_image_bytes": None, "etnews_image_bytes": None,
        "etnews_pdf_data": None, "itfind_pdf_data": None, "etnews_filename": None,
    })
    msg = message_from_bytes(msg.as_bytes())  # 실제 전송 형태로 바꿨다가 다시 읽기
    header = re.fullmatch(r"\s*<https://%s(/\?token=\S+)>" % re.escape(HOST), msg["List-Unsubscribe"])
    assert header
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    html = msg.get_payload()[0].get_payload(decode=True).decode("utf-8")
    assert 'href="https://%s%s"' % (HOST, header.group(1)) in html

    r, _ = call(server, "POST", header.group(1), "List-Unsubscribe=One-Click")
    assert r.status == 200
    assert status(db)[0] == "unsubscribed" and status(db, OTHER)[0] == "active"


def test_plain_http_is_refused(server, db):
    r, _ = call(server, "POST", link(), "", {"X-Forwarded-Proto": "http"})
    assert r.status == 400
    assert status(db) == ("active", None)
    r, _ = call(server, "GET", link(), headers={"X-Forwarded-Proto": "https"})
    assert r.status == 200 and "max-age=" in r.getheader("Strict-Transport-Security")
