#!/usr/bin/env python3
"""Example Playwright job: reuse a persistent browser profile.

The bridge passes three environment variables to every browser script:

    AUTO_PICKLE_PROFILE_DIR   persistent profile directory (cookies, storage)
    AUTO_PICKLE_HEADLESS      "1" or "0"
    AUTO_PICKLE_CHANNEL       chrome | msedge | chromium

Because the profile lives on your own disk and the request runs on your own
connection, a site that blocks "unrecognised environments" sees the same
browser it would see if you had opened it yourself.

Run it directly while developing:

    AUTO_PICKLE_PROFILE_DIR=.profile python examples/browser/visit.py https://example.com
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def main(argv: list[str]) -> int:
    target = argv[1] if len(argv) > 1 else "https://example.com"
    profile = Path(os.environ.get("AUTO_PICKLE_PROFILE_DIR", ".profile")).expanduser()
    profile.mkdir(parents=True, exist_ok=True)
    headless = os.environ.get("AUTO_PICKLE_HEADLESS", "0") == "1"
    channel = os.environ.get("AUTO_PICKLE_CHANNEL") or None

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            headless=headless,
            channel=channel,
            viewport={"width": 1280, "height": 900},
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            response = page.goto(target, wait_until="domcontentloaded", timeout=45_000)
            print(f"url      {page.url}")
            print(f"status   {response.status if response else 'no response'}")
            print(f"title    {page.title()}")
            print(f"cookies  {len(context.cookies())}")
            print(f"profile  {profile}")
        finally:
            context.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
