import asyncio
import aiohttp
import re


TG_SEND    = "https://api.telegram.org/bot{token}/sendMessage"
TG_UPDATES = "https://api.telegram.org/bot{token}/getUpdates"

# how long to wait for the user to reply with the otp
OTP_TIMEOUT = 300


async def send_alert(session, token, chat_id, text):
    url = TG_SEND.format(token=token)
    try:
        async with session.post(
            url,
            json={"chat_id": chat_id, "text": text},
            timeout=aiohttp.ClientTimeout(total=10)
        ) as r:
            if r.status != 200:
                print(f"telegram send failed: {r.status}")
    except Exception as e:
        print(f"telegram error: {e}")


async def get_updates(session, token, offset=0):
    url = TG_UPDATES.format(token=token)
    try:
        async with session.get(
            url,
            params={"offset": offset, "timeout": 30},
            timeout=aiohttp.ClientTimeout(total=40)
        ) as r:
            if r.status == 200:
                data = await r.json()
                return data.get("result", [])
    except Exception as e:
        print(f"get_updates error: {e}")
    return []


async def wait_for_otp(session, account):
    user_id    = str(account["user_both_chatID"])
    user_token = account["user_both_token"]
    username   = account["Username"]

    # snapshot before asking so we dont pick up old messages by mistake
    snapshot = await get_updates(session, user_token)
    seen_ids = {u["update_id"] for u in snapshot}

    await send_alert(
        session, user_token, user_id,
        f"otp needed for {username} - reply here within 5 minutes"
    )

    deadline = asyncio.get_event_loop().time() + OTP_TIMEOUT

    while asyncio.get_event_loop().time() < deadline:
        await asyncio.sleep(3)
        updates = await get_updates(session, user_token)

        new_updates = [u for u in updates if u["update_id"] not in seen_ids]
        seen_ids.update(u["update_id"] for u in new_updates)

        # only care about messages from this specific user
        user_msgs = [
            u for u in new_updates
            if "message" in u
            and "from" in u["message"]
            and str(u["message"]["from"]["id"]) == user_id
            and "text" in u["message"]
        ]

        if not user_msgs:
            continue

        latest  = max(user_msgs, key=lambda x: x["update_id"])
        raw     = latest["message"]["text"]

        # copy pasting from phone can add invisible characters, strip them out
        cleaned = raw.strip()
        cleaned = cleaned.replace("\u200b", "")
        cleaned = re.sub(r"\s+", "", cleaned)

        if cleaned.isdigit():
            print(f"got otp for {username}")
            return cleaned

        await send_alert(
            session, user_token, user_id,
            f"that doesnt look right - send just the numbers"
        )

    await send_alert(
        session, user_token, user_id,
        f"timed out waiting for otp - login failed for {username}"
    )
    return None
