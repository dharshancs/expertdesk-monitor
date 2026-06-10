import asyncio
import aiohttp
import requests
import gc
import logging
from playwright.async_api import async_playwright
from telegram_otp import send_alert, wait_for_otp
from session import save_cookies, load_cookies, validate_cookies


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("bot.log"),
    ],
)
log = logging.getLogger(__name__)


ACCOUNTS_URL   = "https://raw.githubusercontent.com/your_username/your_repo/main/data.json"
ACCOUNTS_START = 2
ACCOUNTS_END   = 152

SESSION_TOKEN = "your_session_status_bot_token"
LOGIN_TOKEN   = "your_login_notifier_bot_token"
ERROR_TOKEN   = "your_error_bot_token"
ADMIN_CHAT_ID = "your_admin_chat_id"

LOGIN_URL     = "https://expertdesk.com/auth"
DASHBOARD_URL = "https://expertdesk.com/qna/authoring/answer"

SEL_USERNAME  = '//*[@id="username"]'
SEL_PASSWORD  = '//*[@id="password"]'
SEL_LOGIN_BTN = "xpath=/html[1]/body[1]/div[1]/main[1]/section[1]/div[1]/div[1]/div[1]/form[1]/div[2]/button[1]"
SEL_MAIN      = "xpath=/html/body/div/main"
SEL_NEXT_MAIN = '//*[@id="__next"]/main/div/div/div[2]/div[1]'
SEL_OTP_FIELD = '//*[@id="code"]'
SEL_OTP_BTN   = "xpath=/html/body/div/main/section/div/div/div/div/div/form/div[2]/button"
BUTTON_XPATH  = "/html/body/div[1]/main/div/div/footer/div/div[1]/div[2]/button"

# how long one context stays alive before we close it and start fresh
CYCLE_DURATION    = 3600
COOLDOWN          = 60
POLL_INTERVAL     = 20
QUESTION_HOLD     = 600
MAX_LOGIN_RETRIES = 5
MAX_ERRORS        = 10

BROWSER_ARGS = [
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-dev-shm-usage",
    "--disable-extensions",
    "--disable-gpu",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-breakpad",
    "--disable-ipc-flooding-protection",
    "--disable-renderer-backgrounding",
    "--enable-automation",
    "--no-first-run",
    "--disable-blink-features=AutomationControlled",
]


def fetch_accounts():
    try:
        data    = requests.get(ACCOUNTS_URL, timeout=15).json()
        headers = data[0]
        out     = []
        for row in data[ACCOUNTS_START:ACCOUNTS_END]:
            if any(cell is None or str(cell).strip() == "" for cell in row):
                continue
            account = dict(zip(headers, row))
            if account.get("Status") is False:
                continue
            out.append(account)
        log.info(f"loaded {len(out)} accounts")
        return out
    except Exception as e:
        log.error(f"could not fetch accounts: {e}")
        return []


async def login(browser, account, session):
    name     = account["Account_name"]
    username = account["Username"]
    password = account["Password"]

    for attempt in range(1, MAX_LOGIN_RETRIES + 1):
        context = None
        try:
            log.info(f"login attempt {attempt}/{MAX_LOGIN_RETRIES}: {name}")
            await send_alert(session, LOGIN_TOKEN, ADMIN_CHAT_ID,
                             f"login attempt {attempt}: {name}")

            context = await browser.new_context()
            page    = await context.new_page()
            page.set_default_navigation_timeout(120000)

            await page.goto(LOGIN_URL)

            uf = await page.wait_for_selector(SEL_USERNAME, timeout=30000)
            await uf.click()
            await uf.type(username, delay=50)
            await asyncio.sleep(0.5)

            pf = await page.wait_for_selector(SEL_PASSWORD, timeout=30000)
            await pf.click()
            await pf.type(password, delay=50)
            await asyncio.sleep(0.5)

            lb = await page.wait_for_selector(SEL_LOGIN_BTN, timeout=30000)
            await lb.click()
            await asyncio.sleep(4)

            # check if otp screen came up
            try:
                otp_field = await page.wait_for_selector(SEL_OTP_FIELD, timeout=8000)
                if otp_field:
                    log.info(f"otp screen: {name}")
                    otp = await wait_for_otp(session, account)
                    if otp is None:
                        await context.close()
                        continue

                    await otp_field.click()
                    # had to do it one char at a time, pasting the whole thing didnt work
                    for ch in otp:
                        await otp_field.type(ch, delay=80)

                    entered = await otp_field.evaluate("el => el.value")
                    if entered.strip() != otp:
                        log.warning(f"field value wrong after typing otp: {name}")

                    otp_btn = await page.wait_for_selector(SEL_OTP_BTN, timeout=15000)
                    await otp_btn.click()
                    await asyncio.sleep(4)

            except Exception:
                pass  # no otp screen, carry on

            await page.goto(DASHBOARD_URL)
            await page.wait_for_selector(SEL_MAIN, timeout=30000)

            if page.url == DASHBOARD_URL:
                cookies = await context.cookies()
                storage = await context.storage_state()
                # close immediately, save to disk, done
                await context.close()
                await save_cookies(name, cookies, storage)
                await send_alert(session, LOGIN_TOKEN, ADMIN_CHAT_ID,
                                 f"logged in: {name}")
                log.info(f"login ok: {name}")
                return cookies, storage

            log.warning(f"wrong url after login {name}: {page.url}")
            await context.close()

        except Exception as e:
            log.error(f"login error {name} attempt {attempt}: {e}")
            if context:
                try:
                    await context.close()
                except Exception:
                    pass

    await send_alert(session, ERROR_TOKEN, ADMIN_CHAT_ID,
                     f"login gave up after {MAX_LOGIN_RETRIES} tries: {name}")
    return None, None


async def get_valid_session(browser, account, session):
    name             = account["Account_name"]
    cookies, storage = await load_cookies(name)

    if cookies is not None:
        log.info(f"found saved cookies for {name}, checking if still valid")
        if await validate_cookies(browser, cookies, storage, name):
            return cookies, storage
        log.info(f"cookies expired for {name}, logging in again")

    return await login(browser, account, session)


async def run_refresh_cycle(browser, cookies, storage, account, session,
                             cycle_idx, cycle_duration):
    name      = account["Account_name"]
    chat      = str(account["user_both_chatID"])
    token     = account["user_both_token"]
    accept    = bool(account.get("accept_option", False))

    await send_alert(session, SESSION_TOKEN, ADMIN_CHAT_ID,
                     f"cycle {cycle_idx} starting: {name}")

    context = None
    try:
        context = await browser.new_context(storage_state=storage)
        await context.add_cookies(cookies)
        page = await context.new_page()

        await page.goto(DASHBOARD_URL)
        await page.wait_for_selector(SEL_MAIN, timeout=30000)

        if page.url != DASHBOARD_URL:
            # cookies worked for validation but session dropped during navigation
            # happens sometimes, just bail and relogin next cycle
            log.warning(f"session dropped mid-cycle for {name}")
            await send_alert(session, ERROR_TOKEN, ADMIN_CHAT_ID,
                             f"session dropped: {name}, will relogin next cycle")
            await context.close()
            return cookies, storage

        errors     = 0
        start_time = asyncio.get_event_loop().time()

        while asyncio.get_event_loop().time() - start_time < cycle_duration:
            try:
                await page.reload()
                await page.wait_for_selector(SEL_NEXT_MAIN, timeout=30000)

                button_here = await page.evaluate(
                    """(xpath) => {
                        const el = document.evaluate(
                            xpath, document, null,
                            XPathResult.FIRST_ORDERED_NODE_TYPE, null
                        ).singleNodeValue;
                        return el !== null;
                    }""",
                    BUTTON_XPATH,
                )

                if button_here:
                    el   = await page.wait_for_selector(f"xpath={BUTTON_XPATH}", timeout=15000)
                    text = (await el.text_content() or "").strip()

                    if "Start" in text:
                        if accept:
                            await el.click()
                        log.info(f"new question: {name}")
                        await send_alert(session, token, chat,
                                         f"new question on {name}!")
                        await asyncio.sleep(QUESTION_HOLD)

                    elif "Exit" in text:
                        log.info(f"in progress: {name}")
                        await send_alert(session, token, chat,
                                         f"question in progress on {name}")
                        await asyncio.sleep(QUESTION_HOLD)

                errors = 0
                gc.collect()
                await asyncio.sleep(POLL_INTERVAL)

            except Exception as e:
                errors += 1
                log.warning(f"refresh error #{errors} for {name}: {e}")
                if errors >= MAX_ERRORS:
                    log.error(f"too many errors for {name}, ending cycle early")
                    await send_alert(session, ERROR_TOKEN, ADMIN_CHAT_ID,
                                     f"too many errors for {name}, relogging in")
                    break
                await asyncio.sleep(5)

    except Exception as e:
        log.error(f"cycle error for {name}: {e}")
        await send_alert(session, ERROR_TOKEN, ADMIN_CHAT_ID,
                         f"cycle crashed for {name}: {e}")
    finally:
        if context:
            try:
                # grab fresh cookies before we close the context
                cookies = await context.cookies()
                storage = await context.storage_state()
                await save_cookies(name, cookies, storage)
                await context.close()
            except Exception:
                pass

    log.info(f"cycle {cycle_idx} done: {name}")
    return cookies, storage


async def account_lifecycle(browser, account, session, cycle_duration):
    name          = account["Account_name"]
    cycle_idx     = 0
    cookies       = None
    storage       = None

    while True:
        try:
            cookies, storage = await get_valid_session(browser, account, session)

            if cookies is None:
                log.error(f"could not get session for {name}, waiting 5 min")
                await send_alert(session, ERROR_TOKEN, ADMIN_CHAT_ID,
                                 f"no session for {name}, retrying in 5 min")
                await asyncio.sleep(300)
                continue

            cycle_idx += 1
            cookies, storage = await run_refresh_cycle(
                browser, cookies, storage,
                account, session, cycle_idx, cycle_duration
            )

            # context is closed inside run_refresh_cycle
            # during this sleep there is no open context for this account
            # that is the point - memory is free here
            log.info(f"cooldown {COOLDOWN}s: {name}")
            await asyncio.sleep(COOLDOWN)

        except asyncio.CancelledError:
            log.info(f"cancelled: {name}")
            return
        except Exception as e:
            log.error(f"lifecycle error for {name}: {e}")
            await send_alert(session, ERROR_TOKEN, ADMIN_CHAT_ID,
                             f"lifecycle error {name}: {e}")
            await asyncio.sleep(60)


async def main():
    accounts = fetch_accounts()
    if not accounts:
        log.error("no accounts, exiting")
        return

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=BROWSER_ARGS,
            timeout=30000,
        )

        async with aiohttp.ClientSession() as session:
            await send_alert(session, LOGIN_TOKEN, ADMIN_CHAT_ID,
                             f"bot starting - {len(accounts)} accounts")

            tasks = [
                account_lifecycle(browser, account, session,
                                  cycle_duration=CYCLE_DURATION)
                for account in accounts
            ]
            await asyncio.gather(*tasks)

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
