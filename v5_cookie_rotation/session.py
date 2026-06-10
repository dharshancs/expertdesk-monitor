import asyncio
import aiofiles
import os
import json


DASHBOARD_URL = "https://expertdesk.com/qna/authoring/answer"


def _path(name):
    return f"cookies_{name}.json"


async def save_cookies(name, cookies, storage_state):
    path = _path(name)
    data = {"cookies": cookies, "storage_state": storage_state}
    async with aiofiles.open(path, "w") as f:
        await f.write(json.dumps(data))
    print(f"cookies saved: {name}")


async def load_cookies(name):
    path = _path(name)
    if not os.path.exists(path):
        return None, None
    try:
        async with aiofiles.open(path, "r") as f:
            raw = await f.read()
        data    = json.loads(raw)
        cookies = data.get("cookies")
        storage = data.get("storage_state")
        # make sure we actually have something usable
        if not isinstance(cookies, list) or not cookies:
            return None, None
        return cookies, storage
    except Exception as e:
        # file got corrupted somehow, treat as missing
        print(f"cookie load failed for {name}: {e}")
        return None, None


async def validate_cookies(browser, cookies, storage, name):
    # open a throwaway context just to check if the session still works
    # close it immediately after, no point keeping it around
    context = None
    try:
        context = await browser.new_context(storage_state=storage)
        await context.add_cookies(cookies)
        page = await context.new_page()
        await page.goto(DASHBOARD_URL, timeout=30000)
        await asyncio.sleep(3)
        valid = (page.url == DASHBOARD_URL)
        print(f"cookie check {'ok' if valid else 'failed'}: {name}")
        return valid
    except Exception as e:
        print(f"cookie validation error {name}: {e}")
        return False
    finally:
        # this always runs even if something went wrong above
        if context:
            try:
                await context.close()
            except Exception:
                pass
