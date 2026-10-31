"""Monitor public listing page; respect access restrictions and stop on blocked responses."""
import json, os, re, sys, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse, parse_qs
import requests
from bs4 import BeautifulSoup

URL = os.getenv('OLX_URL', 'https://www.olx.in/gafoor-nagar_g5327858/scooters_c1413?sorting=desc-date')
MAX_PRICE = int(os.getenv('MAX_PRICE', '30000'))
STATE = Path(os.getenv('STATE_FILE', 'seen.json'))
DRY_RUN = os.getenv('DRY_RUN', 'false').lower() == 'true'
TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '')
CHAT = os.getenv('TELEGRAM_CHAT_ID', '')
USER_AGENT = 'ScooterListingMonitor/1.0 (personal low-frequency monitor; contact via repository owner)'


def price_from_text(text):
    text = re.sub(r'\s+', ' ', text)
    m = re.search(r'(?:₹\s*|Rs\.?\s*|INR\s*)([\d,]+)(?:\s*(lakh|lac|k))?', text, re.I)
    if not m: return None
    amount = int(m.group(1).replace(',', ''))
    unit = (m.group(2) or '').lower()
    return amount * (100000 if unit in ('lakh','lac') else 1000 if unit == 'k' else 1)


def item_id(url):
    parsed = urlparse(url)
    if not parsed.hostname or not (parsed.hostname == 'olx.in' or parsed.hostname.endswith('.olx.in')):
        return None
    path = parsed.path
    if '/item/' not in path and '/items/' not in path: return None
    found = re.search(r'-iid-(\d+)', path) or re.search(r'/(\d{8,})(?:/|$)', path)
    return found.group(1) if found else path.rstrip('/')


def parse(html, base=URL):
    soup = BeautifulSoup(html, 'html.parser')
    found = {}
    for a in soup.find_all('a', href=True):
        link = urljoin(base, a['href']).split('?')[0]
        uid = item_id(link)
        if not uid: continue
        # Look at increasingly larger parents for a visible price, without taking the entire page.
        node = a
        price = None
        for _ in range(5):
            if node is None: break
            txt = node.get_text(' ', strip=True)
            if len(txt) < 1100:
                price = price_from_text(txt)
            if price is not None: break
            node = node.parent
        title = a.get('title') or a.get_text(' ', strip=True)
        if not title or len(title) > 180:
            title = (a.find('img', alt=True) or {}).get('alt', '') or 'Scooter listing'
        title = re.sub(r'\s+', ' ', title).strip()[:150]
        if price is not None: found[uid] = {'id':uid, 'title':title or 'Scooter listing', 'price':price, 'url':link}
    return list(found.values())


def send_message(message):
    if DRY_RUN:
        print('DRY RUN Telegram:', message)
        return
    if not TOKEN or not CHAT:
        raise RuntimeError('Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (or DRY_RUN=true).')
    response = requests.post(f'https://api.telegram.org/bot{TOKEN}/sendMessage',
        json={'chat_id': CHAT, 'text': message, 'disable_web_page_preview': False}, timeout=20)
    response.raise_for_status()
    if not response.json().get('ok'):
        raise RuntimeError('Telegram returned an error')


def main():
    # One request per scheduled run. No captcha, login, proxy rotation, or block bypass.
    response = requests.get(URL, headers={'User-Agent': USER_AGENT, 'Accept': 'text/html'}, timeout=25)
    if response.status_code in (401, 403, 429):
        raise RuntimeError(f'OLX blocked request ({response.status_code}); stopping, no bypass attempted')
    response.raise_for_status()
    listings = parse(response.text, URL)
    if not listings:
        raise RuntimeError('No listing cards with parseable prices found; site layout/access may have changed. State unchanged.')
    print(f'Found {len(listings)} parseable listing cards, {sum(x["price"] <= MAX_PRICE for x in listings)} within budget')
    initial = not STATE.exists()
    previous = json.loads(STATE.read_text()) if not initial else {'seen': []}
    seen = set(previous.get('seen', []))
    fresh = [x for x in listings if x['id'] not in seen and x['price'] <= MAX_PRICE]
    if initial:
        print('First run: baseline saved; no historical listings sent.')
    else:
        for x in fresh:
            send_message(f'🛵 New OLX scooter listing\n{x["title"]}\n💰 ₹{x["price"]:,}\n🔗 {x["url"]}')
            time.sleep(0.25)
    seen.update(x['id'] for x in listings)
    if not DRY_RUN:
        STATE.write_text(json.dumps({'seen': sorted(seen), 'updated_utc': datetime.now(timezone.utc).isoformat()}, indent=2) + '\n')
    print(f'New qualifying listings: {len(fresh) if not initial else 0}. Saved IDs: {len(seen)}')


if __name__ == '__main__':
    try: main()
    except Exception as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(1)
