# expertdesk-monitor

Bot that watches for new questions on expert answer platforms and sends instant alerts — ran this as a paid service.

> **Platform note:** The target platform name is not disclosed per usage agreement. Referenced throughout as *ExpertDesk*.

> **Why this is public now:** This project was not open sourced earlier because it was running as a paid service — users subscribed for access to the bot across their accounts. Now that the service has wound down, the full codebase is being made public including the full build history from v1 to v5.

---

## What it does

Expert answer platforms show tutors new questions one at a time. You have to manually refresh every 10-15 seconds to check if something new has come in. Miss the refresh window and someone else takes the question.

This bot watches the dashboard automatically and sends a Telegram alert the moment a new question appears. Optionally clicks the accept button too.

Ran this across 150 accounts at peak. One server.

---

## How it evolved

Each version hit a wall at a different scale. This repo keeps all versions so the progression is visible.

| Version | Approach | Broke at |
|---------|----------|----------|
| v1 | Single account, Selenium | Worked — but only one account |
| v2 | One process per account, Selenium | ~15 accounts — ran out of memory |
| v3 | Shared browser, async contexts, Pyppeteer | ~20 accounts — memory leak after a few hours |
| v4 | Playwright, added OTP handling | Memory still grew with persistent contexts |
| v5 | Cookie rotation, short-lived contexts | Stable at 150 accounts |

---

## Stack

- Python 3.11+
- Playwright (v4, v5)
- Pyppeteer (v3)
- Selenium (v1, v2)
- asyncio + aiohttp
- Telegram Bot API

---

## Setup

```bash
pip install -r requirements.txt

# for v4 and v5 only
playwright install chromium
playwright install-deps chromium
```

Each version folder has its own README with specific run instructions.

---

## Folder structure

```
expertdesk-monitor/
├── v1_selenium/          first working version, one account
├── v2_multiprocessing/   scaled to multiple accounts
├── v3_pyppeteer/         replaced selenium with lighter browser lib
├── v4_playwright_otp/    switched to playwright, added 2fa handling
└── v5_cookie_rotation/   final architecture, memory problem solved
```

---

## Config format

Accounts are pulled from a remote JSON file at startup. Row 0 is headers. Each data row needs:

| Field | What it is |
|-------|-----------|
| Account_name | label for this account |
| Username | login email |
| Password | password |
| Status | whether the account is enabled for monitoring |
| accept_option | true = auto-click accept question before notifying|
| user_both_chatID | Telegram chat ID for alerts |
| user_both_token | Telegram bot token for this user |
