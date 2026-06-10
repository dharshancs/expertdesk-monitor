import time
import requests
from multiprocessing import Process
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC


# each account gets its own entry here
# TODO: move this to a config file, editing code to add accounts is messy
ACCOUNTS = [
    {
        "username":     "user1@gmail.com",
        "password":     "password1",
        "account_name": "Account One",
        "chat_id":      "111111111",
        "bot_token":    "token_for_user1",
        "accept":       True,
    },
    {
        "username":     "user2@gmail.com",
        "password":     "password2",
        "account_name": "Account Two",
        "chat_id":      "222222222",
        "bot_token":    "token_for_user2",
        "accept":       False,
    },
]

ADMIN_TOKEN   = "your_admin_bot_token"
ADMIN_CHAT_ID = "your_admin_chat_id"

LOGIN_URL     = "https://expertdesk.com/auth"
DASHBOARD_URL = "https://expertdesk.com/qna/authoring/answer"
POLL_INTERVAL = 15
BUTTON_XPATH  = "/html/body/div[1]/main/div/div/footer/div/div[1]/div[2]/button"


def send_alert(token, chat_id, message):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        requests.get(url, params={"chat_id": chat_id, "text": message}, timeout=5)
    except Exception:
        pass


def create_driver():
    # same flags as v1, keeping memory as low as possible per instance
    options = webdriver.ChromeOptions()
    options.add_argument("--headless")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-extensions")
    # this one reduces the number of sub-processes chrome spawns
    options.add_argument("--single-process")
    return webdriver.Chrome(options=options)


def login(driver, account):
    try:
        driver.get(LOGIN_URL)
        wait = WebDriverWait(driver, 30)

        wait.until(EC.presence_of_element_located(
            (By.XPATH, '//*[@id="username"]'))).send_keys(account["username"])

        wait.until(EC.presence_of_element_located(
            (By.XPATH, '//*[@id="password"]'))).send_keys(
                account["password"] + Keys.ENTER)

        wait.until(EC.url_to_be(DASHBOARD_URL))
        return True

    except Exception as e:
        print(f"[{account['account_name']}] login error: {e}")
        return False


def run_account(account):
    # this whole function runs in its own process
    # so the driver and cookies are completely separate from other accounts
    name   = account["account_name"]
    token  = account["bot_token"]
    chat   = account["chat_id"]
    accept = account["accept"]

    driver = create_driver()
    wait   = WebDriverWait(driver, 10)

    retries = 0
    while not login(driver, account):
        retries += 1
        if retries > 5:
            send_alert(ADMIN_TOKEN, ADMIN_CHAT_ID, f"login failed: {name}")
            driver.quit()
            return
        time.sleep(10)

    send_alert(ADMIN_TOKEN, ADMIN_CHAT_ID, f"bot live: {name}")

    while True:
        try:
            driver.get(DASHBOARD_URL)

            try:
                button = wait.until(
                    EC.presence_of_element_located((By.XPATH, BUTTON_XPATH))
                )
                text = button.text.strip()

                if "Start" in text:
                    if accept:
                        button.click()
                    send_alert(token, chat, f"new question on {name}!")
                    time.sleep(600)

                elif "Exit" in text:
                    send_alert(token, chat, f"question in progress on {name}")
                    time.sleep(600)

            except Exception:
                pass

        except Exception as e:
            print(f"[{name}] error: {e}")

        time.sleep(POLL_INTERVAL)


def main():
    processes = []

    for account in ACCOUNTS:
        p = Process(target=run_account, args=(account,))
        p.start()
        processes.append(p)
        print(f"started: {account['account_name']}")
        # slight delay so they dont all hit login at the same time
        time.sleep(2)

    for p in processes:
        p.join()


if __name__ == "__main__":
    main()
