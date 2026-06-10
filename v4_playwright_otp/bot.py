import asyncio
import aiohttp
import requests
from playwright.async_api import async_playwright
from telegram_otp import send_alert, wait_for_otp


ACCOUNTS_URL   = "https://raw.githubusercontent.com/your_username/your_repo/main/data.json"
ACCOUNTS_START = 2
ACCOUNTS_END   = 40

ADMIN_TOKEN   = "your_admin_bot_token"
ADMIN_CHAT_ID = "your_admin_chat_id"

LOGIN_URL     = "https://expertdesk.com/auth"
DASHBOARD_URL = "https://expertdesk.com/qna/authoring/answer"

# selectors
SEL_USERNAME  = '//*[@id="username"]'
SEL_PASSWORD  = '//*[@id="password"]'
SEL_LOGIN_BTN = "xpath=/html[1]/body[1]/div[1]/main[1]/section[1]/div[1]/div[1]/div[1]/form[1]/div[2]/button[1]"
SEL_MAIN      = "xpath=/html/body/div/main"
SEL_NEXT_MAIN = '//*[@id="__next"]/main/div/div/div[2]/div[1]'
SEL_OTP_FIELD = '//*[@id="code"]'
SEL_OTP_BTN   = "xpath=/html/body/div/main/section/div/div/div/div/div/form/div[2]/button"
BUTTON_XPATH  = "/html/body/div[1]/main/div/div/footer/div/div[1]/div[2]/button"

POLL_INTERVAL = 20
QUESTION_HOLD = 600
MAX_RETRIES   = 5
MAX_ERRORS    = 10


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
        print(f"loaded {len(out)} accounts")
        return out
    except Exception as e:
        print(f"could not fetch accounts: {e}")
        return []


async def run_account(browser, account, session):
    name   = account["Account_name"]
    chat   = str(account["user_both_chatID"])
    token  = account["user_both_token"]
    accept = bool(account.get("accept_option", False))

    context   = None
    page      = None
    logged_in = False
    attempts  = 0

    while not logged_in and attempts < MAX_RETRIES:
        attempts += 1

        if context:
            try:
                await context.close()
            except Exception:
                pass

        try:
            context = await browser.new_context()
            page    = await context.new_page()
            page.set_default_navigation_timeout(60000)

            await send_alert(session, ADMIN_TOKEN, ADMIN_CHAT_ID,
                             f"login attempt {attempts}: {name}")

            await page.goto(LOGIN_URL)

            user_field = await page.wait_for_selector(SEL_USERNAME, timeout=30000)
            await user_field.click()
            await user_field.type(account["Username"], delay=50)
            await asyncio.sleep(0.5)

            pass_field = await page.wait_for_selector(SEL_PASSWORD, timeout=30000)
            await pass_field.click()
            await pass_field.type(account["Password"], delay=50)
            await asyncio.sleep(0.5)

            login_btn = await page.wait_for_selector(SEL_LOGIN_BTN, timeout=30000)
            await login_btn.click()
            await asyncio.sleep(4)

            # check if otp screen came up
            try:
                otp_field = await page.wait_for_selector(SEL_OTP_FIELD, timeout=8000)
                if otp_field:
                    print(f"[{name}] otp screen")
                    otp = await wait_for_otp(session, account)

                    if otp is None:
                        # timed out waiting for otp, try whole login again
                        continue

                    await otp_field.click()
                    # had to do it one char at a time, pasting the whole thing didnt work
                    for ch in otp:
                        await otp_field.type(ch, delay=80)

                    # double check the field actually has what we typed
                    entered = await otp_field.evaluate("el => el.value")
                    if entered.strip() != otp:
                        print(f"[{name}] field has wrong value, retrying")
                        continue

                    otp_btn = await page.wait_for_selector(SEL_OTP_BTN, timeout=15000)
                    await otp_btn.click()
                    await asyncio.sleep(4)

            except Exception:
                # no otp field, normal login flow
                pass

            await page.goto(DASHBOARD_URL)
            await page.wait_for_selector(SEL_MAIN, timeout=30000)

            if page.url == DASHBOARD_URL:
                logged_in = True
                await send_alert(session, ADMIN_TOKEN, ADMIN_CHAT_ID,
                                 f"logged in: {name}")
                print(f"[{name}] logged in")
            else:
                print(f"[{name}] ended up at wrong url: {page.url}")

        except Exception as e:
            print(f"[{name}] login error attempt {attempts}: {e}")
            await asyncio.sleep(5)

    if not logged_in:
        await send_alert(session, ADMIN_TOKEN, ADMIN_CHAT_ID,
                         f"login gave up: {name}")
        if context:
            await context.close()
        return

    # refresh loop
    # TODO: context stays open forever here - memory builds up, fix in next version
    errors = 0
    while True:
        try:
            await page.reload()
            await page.wait_for_selector(SEL_NEXT_MAIN, timeout=30000)

            button_present = await page.evaluate(
                """(xpath) => {
                    const el = document.evaluate(
                        xpath, document, null,
                        XPathResult.FIRST_ORDERED_NODE_TYPE, null
                    ).singleNodeValue;
                    return el !== null;
                }""",
                BUTTON_XPATH,
            )

            if button_present:
                el   = await page.wait_for_selector(f"xpath={BUTTON_XPATH}", timeout=15000)
                text = (await el.text_content() or "").strip()

                if "Start" in text:
                    if accept:
                        await el.click()
                    print(f"[{name}] new question")
                    await send_alert(session, token, chat, f"new question on {name}!")
                    await asyncio.sleep(QUESTION_HOLD)

                elif "Exit" in text:
                    print(f"[{name}] in progress")
                    await send_alert(session, token, chat,
                                     f"question in progress on {name}")
                    await asyncio.sleep(QUESTION_HOLD)

            errors = 0
            await asyncio.sleep(POLL_INTERVAL)

        except Exception as e:
            errors += 1
            print(f"[{name}] refresh error #{errors}: {e}")
            if errors >= MAX_ERRORS:
                await send_alert(session, ADMIN_TOKEN, ADMIN_CHAT_ID,
                                 f"too many errors, stopping {name}")
                break
            await asyncio.sleep(5)

    if context:
        await context.close()


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--disable-extensions",
                "--disable-background-timer-throttling",
                "--disable-renderer-backgrounding",
                "--no-first-run",
                "--disable-blink-features=AutomationControlled",
            ],
            timeout=30000,
        )

        async with aiohttp.ClientSession() as session:
            accounts = fetch_accounts()
            if not accounts:
                print("no accounts loaded")
                await browser.close()
                return

            await send_alert(session, ADMIN_TOKEN, ADMIN_CHAT_ID,
                             f"starting - {len(accounts)} accounts")

            tasks = [run_account(browser, acc, session) for acc in accounts]
            await asyncio.gather(*tasks)

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
