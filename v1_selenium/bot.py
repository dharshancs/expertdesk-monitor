import time
import requests
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC


# fill these in before running
USERNAME  = "your_email@gmail.com"
PASSWORD  = "your_password"
BOT_TOKEN = "your_telegram_bot_token"
CHAT_ID   = "your_telegram_chat_id"

LOGIN_URL     = "https://expertdesk.com/auth"
DASHBOARD_URL = "https://expertdesk.com/qna/authoring/answer"

# how long to wait between page reloads
POLL_INTERVAL = 15


def send_alert(message):
    # simple get request, no need for anything fancier here
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        requests.get(url, params={"chat_id": CHAT_ID, "text": message}, timeout=5)
    except Exception:
        pass


def create_driver():
    options = webdriver.ChromeOptions()
    options.add_argument("--headless")
    options.add_argument("--no-sandbox")
    # this was crashing on the server without this flag
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    return webdriver.Chrome(options=options)


def login(driver):
    try:
        driver.get(LOGIN_URL)
        wait = WebDriverWait(driver, 30)

        user_field = wait.until(
            EC.presence_of_element_located((By.XPATH, '//*[@id="username"]'))
        )
        user_field.send_keys(USERNAME)

        pass_field = wait.until(
            EC.presence_of_element_located((By.XPATH, '//*[@id="password"]'))
        )
        pass_field.send_keys(PASSWORD + Keys.ENTER)

        # wait until we actually land on the dashboard
        wait.until(EC.url_to_be(DASHBOARD_URL))
        print("logged in")
        return True

    except Exception as e:
        print(f"login failed: {e}")
        return False


def watch(driver):
    # TODO: add reconnect logic if session drops
    wait = WebDriverWait(driver, 10)
    button_xpath = "/html/body/div[1]/main/div/div/footer/div/div[1]/div[2]/button"

    while True:
        try:
            driver.get(DASHBOARD_URL)

            try:
                button = wait.until(
                    EC.presence_of_element_located((By.XPATH, button_xpath))
                )
                text = button.text.strip()

                if "Start" in text:
                    print("new question found")
                    send_alert("new question available!")
                    button.click()
                    # hold for the answering window before checking again
                    time.sleep(600)

                elif "Exit" in text:
                    print("question already open")
                    send_alert("question in progress.")
                    time.sleep(600)

            except Exception:
                # no button means no question right now
                print("nothing yet, refreshing...")

        except Exception as e:
            print(f"page error: {e}")
            time.sleep(5)

        time.sleep(POLL_INTERVAL)


def main():
    driver = create_driver()

    # keep retrying login until it works
    while not login(driver):
        print("retrying login...")
        time.sleep(10)

    send_alert("bot is live")
    print("watching for questions...")

    try:
        watch(driver)
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
