#!/usr/bin/env python3
"""Example: is the persistent profile still logged in to Naver?

This is the job that remote browsers cannot do. The profile directory is handed
in by the bridge, so the first login (done by hand, once) is reused by every
later automated run — same cookies, same device fingerprint, same residential
IP as the person sitting at the machine.

    auto-pickle submit --kind local_browser_task --title "naver login check" \
      --set script=naver_login_check.py

Exit codes
    0   logged in
    10  not logged in (run with --login once, by hand)
    1   unexpected error

Flags
    --login        open the login page and wait for a human to finish, then save
    --timeout 180  seconds to wait in --login mode (default 180)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

NAVER_HOME = "https://www.naver.com/"
LOGIN_URL = "https://nid.naver.com/nidlogin.login?mode=form&url=https://www.naver.com/"


def parse_args(argv: list[str]) -> tuple[bool, int]:
    login = "--login" in argv
    timeout = 180
    if "--timeout" in argv:
        index = argv.index("--timeout")
        if index + 1 < len(argv):
            timeout = int(argv[index + 1])
    return login, timeout


def is_logged_in(page) -> bool:
    """Naver renders a logout link only for a signed-in session."""
    page.goto(NAVER_HOME, wait_until="domcontentloaded", timeout=45_000)
    logout = page.locator("a[href*='nidlogin.logout'], a.link_logout")
    return logout.count() > 0


def main(argv: list[str]) -> int:
    login, timeout = parse_args(argv)
    profile = Path(os.environ.get("AUTO_PICKLE_PROFILE_DIR", ".profile")).expanduser()
    profile.mkdir(parents=True, exist_ok=True)
    headless = os.environ.get("AUTO_PICKLE_HEADLESS", "0") == "1"
    channel = os.environ.get("AUTO_PICKLE_CHANNEL") or None

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            headless=False if login else headless,
            channel=channel,
            viewport={"width": 1280, "height": 900},
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()

            if login:
                page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45_000)
                print(f"finish the login by hand within {timeout}s: {LOGIN_URL}")
                try:
                    page.wait_for_selector(
                        "a[href*='nidlogin.logout'], a.link_logout",
                        timeout=timeout * 1000,
                    )
                except PlaywrightTimeoutError:
                    print("not logged in: nothing changed in this profile")
                    return 10
                print("logged in; the profile will remember it")
                return 0

            if is_logged_in(page):
                print(f"logged in · profile {profile}")
                return 0
            print(f"not logged in · profile {profile} · run once with --login")
            return 10
        finally:
            context.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv))
    except Exception as error:  # noqa: BLE001 - a job should fail with a message, not a traceback
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(1) from error
