"""전자신문 로그인/다운로드 진단 (발송 없음)"""
import asyncio, os, sys, json
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.config import Config
from playwright.async_api import async_playwright

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs", "diag")
os.makedirs(OUT, exist_ok=True)
log = open(os.path.join(OUT, "diag.txt"), "w")
def p(*a):
    print(*a, file=log, flush=True)

async def main():
    today = datetime.now().strftime("%Y%m%d")
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=True, args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu'])
        ctx = await b.new_context(accept_downloads=True)
        page = await ctx.new_page()
        page.on("response", lambda r: p("RESP", r.status, r.url[:200], r.headers.get("content-type",""), r.headers.get("content-disposition","")) if "etnews" in r.url and not any(x in r.url for x in (".js",".css",".png",".jpg",".gif",".woff")) else None)
        page.on("dialog", lambda d: (p("DIALOG", d.type, d.message), asyncio.ensure_future(d.dismiss())))
        await page.goto(Config.ETNEWS_LOGIN_URL, timeout=60000)
        p("LOGIN_PAGE_URL", page.url)
        await page.fill('input[name="login_id"]', Config.ETNEWS_USER_ID)
        await page.fill('input[name="login_pw"]', Config.ETNEWS_PASSWORD)
        await page.click('input[type="submit"]')
        await page.wait_for_load_state("networkidle", timeout=60000)
        p("AFTER_LOGIN_URL", page.url)
        p("AFTER_LOGIN_TITLE", await page.title())
        await page.screenshot(path=os.path.join(OUT, "1_after_login.png"), full_page=False)
        txt = await page.inner_text("body")
        p("AFTER_LOGIN_TEXT", txt[:1500].replace("\n"," | "))
        p("COOKIES", [c["name"]+"@"+c["domain"] for c in await ctx.cookies()])
        url = f"https://pdf.etnews.com/download.html?ymd={today}&serial=T"
        p("DOWNLOAD_URL", url)
        try:
            async with page.expect_download(timeout=40000) as di:
                await page.evaluate(f'window.location.href = "{url}"')
            d = await di.value
            path = os.path.join(OUT, "test.pdf")
            await d.save_as(path)
            p("DOWNLOAD_OK", os.path.getsize(path))
        except Exception as e:
            p("DOWNLOAD_FAIL", str(e)[:300])
            p("NOW_URL", page.url)
            try:
                await page.screenshot(path=os.path.join(OUT, "2_download.png"))
                p("NOW_TEXT", (await page.inner_text("body"))[:1500].replace("\n"," | "))
            except Exception as e2:
                p("SHOT_FAIL", e2)
        await b.close()

asyncio.run(main())
p("DONE")
