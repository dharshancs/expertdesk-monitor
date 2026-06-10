import asyncio
import aiohttp
import requests
from pyppeteer import launch


# remote config - accounts live in a json file, no need to redeploy to add accounts
ACCOUNTS_URL   = "https://raw.githubusercontent.com/your_username/your_repo/main/data.json"
ACCOUNTS_START = 2
ACCOUNTS_END   = 22

ADMIN_TOKEN   = "your_admin_bot_token"
ADMIN_CHAT_ID = "your_admin_chat_id"

TG_SEND   = "https://api.telegram.org/bot{token}/sendMessage"

LOGIN_URL     = "https://expertdesk.com/auth"
DASHBOARD_URL = "https://expertdesk.com/qna/authoring/answer"

# xpath for the action button in the page footer
BUTTON_XPATH  = "/html/body/div[1]/main/div/div/footer/div/div[1]/div[2]/button"

POLL_INTERVAL = 20
QUESTION_HOLD = 600
MAX_RETRIES   = 5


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


async def send_alert(session, token, chat_id, text):
    url = TG_SEND.format(token=token)
    try:
        async with session.post(
            url,
            json={"chat_id": chat_id, "text": text},
            timeout=aiohttp.ClientTimeout(total=10)
        ) as r:
            pass
    except Exception:
        pass


async def button_exists(page, xpath):
    # check without throwing an exception if its not there
    return await page.evaluate(
        """(xpath) => {
            const el = document.evaluate(
                xpath, document, null,
                XPathResult.FIRST_ORDERED_NODE_TYPE, null
            ).singleNodeValue;
            return el !== null;
        }""",
        xpath,
    )


async def run_account(browser, account, session):
    name   = account["Account_name"]
    chat   = str(account["user_both_chatID"])
    token  = account["user_both_token"]
    accept = bool(account.get("accept_option", False))

    context = None
    logged_in = False
    attempts  = 0

    while not logged_in and attempts < MAX_RETRIES:
        attempts += 1
        try:
            if context:
                await context.close()

            # each account gets its own incognito context inside the same browser
            # this is the whole point - one chrome process, separate sessions
            context = await browser.createIncognitoBrowserContext()
            page    = await context.newPage()
            page.setDefaultNavigationTimeout(60000)

            await send_alert(session, ADMIN_TOKEN, ADMIN_CHAT_ID,
                             f"login attempt {attempts}: {name}")

            await page.goto(LOGIN_URL)

            user_field = await page.waitForXPath('//*[@id="username"]', timeout=30000)
            await user_field.type(account["Username"])
            await asyncio.sleep(0.5)

            pass_field = await page.waitForXPath('//*[@id="password"]', timeout=30000)
            await pass_field.type(account["Password"])
            await asyncio.sleep(0.5)

            login_btn = await page.waitForXPath(
                '/html[1]/body[1]/div[1]/main[1]/section[1]/div[1]/div[1]/div[1]/form[1]/div[2]/button[1]',
                timeout=30000,
            )
            await login_btn.click()
            await asyncio.sleep(4)

            await page.goto(DASHBOARD_URL)
            await page.waitForXPath("/html/body/div/main", timeout=30000)

            if page.url == DASHBOARD_URL:
                logged_in = True
                await send_alert(session, ADMIN_TOKEN, ADMIN_CHAT_ID,
                                 f"logged in: {name}")
            else:
                print(f"[{name}] unexpected url after login: {page.url}")

        except Exception as e:
            print(f"[{name}] login error attempt {attempts}: {e}")
            await asyncio.sleep(5)

    if not logged_in:
        await send_alert(session, ADMIN_TOKEN, ADMIN_CHAT_ID,
                         f"gave up logging in: {name}")
        if context:
            await context.close()
        return

    # watch loop - context stays open the whole time here
    # TODO: close and reopen context periodically, memory builds up over time
    while True:
        try:
            await page.reload()
            await page.waitForXPath(
                '//*[@id="__next"]/main/div/div/div[2]/div[1]', timeout=30000)

            if await button_exists(page, BUTTON_XPATH):
                element = await page.waitForXPath(BUTTON_XPATH, timeout=15000)
                text    = await (await element.getProperty("textContent")).jsonValue()
                text    = text.strip()

                if "Start" in text:
                    if accept:
                        await element.click()
                    print(f"[{name}] new question")
                    await send_alert(session, token, chat,
                                     f"new question on {name}!")
                    await asyncio.sleep(QUESTION_HOLD)

                elif "Exit" in text:
                    print(f"[{name}] question in progress")
                    await send_alert(session, token, chat,
                                     f"question in progress on {name}")
                    await asyncio.sleep(QUESTION_HOLD)

            await asyncio.sleep(POLL_INTERVAL)

        except Exception as e:
            print(f"[{name}] refresh error: {e}")
            await asyncio.sleep(5)


async def main():
    # one browser, all accounts share it via incognito contexts
    browser = await launch(
        headless=True,
        args=[
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--disable-extensions",
        ],
    )

    async with aiohttp.ClientSession() as session:
        accounts = fetch_accounts()
        if not accounts:
            print("no accounts loaded, exiting")
            await browser.close()
            return

        await send_alert(session, ADMIN_TOKEN, ADMIN_CHAT_ID,
                         f"starting up - {len(accounts)} accounts")

        # all accounts run at the same time via gather
        tasks = [run_account(browser, account, session) for account in accounts]
        await asyncio.gather(*tasks)

    await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
