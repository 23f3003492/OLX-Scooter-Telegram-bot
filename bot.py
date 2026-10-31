
"""
OLX Scooter Monitor - Telegram Alerts
Checks the configured listing page and alerts for new scooters.

Configuration:
    OLX_URL
    MAX_PRICE
    TELEGRAM_BOT_TOKEN
    TELEGRAM_CHAT_ID
    STATE_FILE
    DRY_RUN
"""

import json
import os
import re
import sys
import time
import subprocess

from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup


URL = os.getenv(
    "OLX_URL",
    "https://www.olx.in/gafoor-nagar_g5327858/scooters_c1413?sorting=desc-date"
)

MAX_PRICE = int(os.getenv("MAX_PRICE", "30000"))

STATE = Path(os.getenv("STATE_FILE", "seen.json"))

DRY_RUN = os.getenv("DRY_RUN", "false").lower() == "true"

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
CHAT = os.getenv("TELEGRAM_CHAT_ID", "")


def price_from_text(text):
    text = re.sub(r"\s+", " ", text)

    match = re.search(
        r"(?:₹|Rs\.?|INR)\s*([\d,]+)"
        r"(?:\s*(lakh|lac|k))?",
        text,
        re.IGNORECASE
    )

    if not match:
        return None

    amount = int(match.group(1).replace(",", ""))
    unit = (match.group(2) or "").lower()

    if unit in ("lakh", "lac"):
        amount *= 100000
    elif unit == "k":
        amount *= 1000

    return amount


def item_id(url):
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()

    if hostname != "olx.in" and not hostname.endswith(".olx.in"):
        return None

    path = parsed.path

    if "/item/" not in path and "/items/" not in path:
        return None

    match = (
        re.search(r"-iid-(\d+)", path)
        or re.search(r"/(\d{8,})(?:/|$)", path)
    )

    return match.group(1) if match else path.rstrip("/")


def fetch_page():
    print("Fetching OLX page...", flush=True)

    command = [
        "curl",
        "-L",
        "-sS",
        "--connect-timeout", "10",
        "--max-time", "30",
        "-w", "\n__HTTP_STATUS__:%{http_code}",
        URL
    ]

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            timeout=40,
            check=False
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("OLX curl request timed out")
    except FileNotFoundError:
        raise RuntimeError("curl executable not found")

    if result.returncode != 0:
        error = result.stderr.decode(
            "utf-8", errors="replace"
        ).strip()

        raise RuntimeError(
            f"curl failed (exit {result.returncode}): {error}"
        )

    output = result.stdout.decode(
        "utf-8", errors="replace"
    )

    marker = "\n__HTTP_STATUS__:"

    if marker not in output:
        raise RuntimeError("HTTP status missing from response")

    html, status_text = output.rsplit(marker, 1)
    status = int(status_text.strip())

    print(f"OLX HTTP status: {status}", flush=True)
    print(f"HTML size: {len(html)} characters", flush=True)

    if status in (401, 403, 429):
        raise RuntimeError(
            f"OLX denied access: HTTP {status}"
        )

    if status != 200:
        raise RuntimeError(
            f"OLX returned HTTP {status}"
        )

    if not html.strip():
        raise RuntimeError("OLX returned empty HTML")

    return html


def parse(html, base=URL):
    soup = BeautifulSoup(html, "html.parser")
    found = {}

    for anchor in soup.find_all("a", href=True):
        link = urljoin(base, anchor["href"]).split("?")[0]
        uid = item_id(link)

        if not uid:
            continue

        node = anchor
        price = None

        for _ in range(5):
            if node is None:
                break

            text = node.get_text(" ", strip=True)

            if len(text) < 1100:
                price = price_from_text(text)

            if price is not None:
                break

            node = node.parent

        if price is None:
            continue

        title = (
            anchor.get("title")
            or anchor.get_text(" ", strip=True)
        )

        if not title or len(title) > 180:
            image = anchor.find("img", alt=True)
            title = (
                image.get("alt", "")
                if image else "Scooter listing"
            )

        title = re.sub(
            r"\s+", " ", title
        ).strip()[:150]

        found[uid] = {
            "id": uid,
            "title": title or "Scooter listing",
            "price": price,
            "url": link
        }

    return list(found.values())


def send_message(message):
    if DRY_RUN:
        print("DRY RUN Telegram:")
        print(message)
        return

    if not TOKEN or not CHAT:
        raise RuntimeError(
            "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID"
        )

    response = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        json={
            "chat_id": CHAT,
            "text": message,
            "disable_web_page_preview": False
        },
        timeout=20
    )

    response.raise_for_status()

    if not response.json().get("ok"):
        raise RuntimeError("Telegram API returned an error")


def save_state(seen):
    if DRY_RUN:
        print("DRY RUN: State not saved")
        return

    data = {
        "seen": sorted(seen),
        "updated_utc": datetime.now(
            timezone.utc
        ).isoformat()
    }

    STATE.parent.mkdir(parents=True, exist_ok=True)

    temporary = STATE.with_name(STATE.name + ".tmp")

    temporary.write_text(
        json.dumps(data, indent=2) + "\n",
        encoding="utf-8"
    )

    temporary.replace(STATE)


def main():
    print("=" * 45)
    print("OLX Scooter Telegram Monitor")
    print(f"URL: {URL}")
    print(f"Maximum price: Rs {MAX_PRICE:,}")
    print(f"Dry run: {DRY_RUN}")
    print("=" * 45, flush=True)

    html = fetch_page()
    listings = parse(html, URL)

    if not listings:
        raise RuntimeError(
            "No listings with parseable prices found. "
            "State unchanged."
        )

    qualifying = [
        item for item in listings
        if item["price"] <= MAX_PRICE
    ]

    print(f"Total listings parsed: {len(listings)}")
    print(f"Within Rs {MAX_PRICE:,}: {len(qualifying)}")

    initial = not STATE.exists()

    if initial:
        seen = set()
    else:
        previous = json.loads(
            STATE.read_text(encoding="utf-8")
        )
        seen = set(previous.get("seen", []))

    if initial:
        print(
            "First run: saving existing listings "
            "without sending alerts."
        )

        seen.update(item["id"] for item in listings)
        save_state(seen)

        print(f"Baseline contains {len(seen)} IDs")
        print("Monitoring initialized.")
        return

    fresh = [
        item for item in qualifying
        if item["id"] not in seen
    ]

    print(f"New qualifying listings: {len(fresh)}")

    for item in fresh:
        message = (
            "🛵 New OLX scooter listing!\n\n"
            f"🏷️ {item['title']}\n"
            f"💰 Price: ₹{item['price']:,}\n\n"
            f"🔗 {item['url']}"
        )

        send_message(message)

        print(
            f"Alert sent: {item['title']} "
            f"- Rs {item['price']:,}"
        )

        seen.add(item["id"])
        save_state(seen)

        time.sleep(0.25)

    seen.update(item["id"] for item in listings)
    save_state(seen)

    print(f"Saved listing IDs: {len(seen)}")
    print("Scan completed successfully.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
