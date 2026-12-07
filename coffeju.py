#!/usr/bin/env python3
"""
coffeju - poll public feeds for freshly-dropped promo codes and push a notification.

No API keys, no installs beyond `requests`. Sources are plain RSS, which means
no rate-limit games and no Terms-of-Service gray area.

    python3 coffeju.py --once        # single pass, print what it finds
    python3 coffeju.py               # poll forever
    python3 coffeju.py --test-notify # verify your push channel works
"""
from __future__ import annotations

import argparse, html, json, os, random, re, shutil, sqlite3, subprocess, sys, threading, time
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
EXAMPLE_PATH = os.path.join(HERE, "config.example.json")


def load_config(path: str = "") -> dict:
    """config.json is gitignored because it holds a private ntfy topic, so a
    fresh clone has only config.example.json. Seed one from the other rather
    than dying on a missing file."""
    path = path or CONFIG_PATH
    if not os.path.exists(path) and os.path.exists(EXAMPLE_PATH):
        shutil.copyfile(EXAMPLE_PATH, path)
        print(f"  created {os.path.basename(path)} from the example - set "
              f"ntfy_topic in it to get phone pushes", file=sys.stderr)
    with open(path) as fh:
        return json.load(fh)
DB_PATH = os.path.join(HERE, "seen.db")
UA = {"User-Agent": "coffeju/1.0 (personal deal notifier; RSS reader)"}

# ---------------------------------------------------------------- extraction

# Tokens that look like codes but never are. Extend freely via config.
STOPWORDS = {
    # outlets / orgs
    "USA","TODAY","NEWS","CNN","ABC","NBC","CBS","FOX","ESPN","MSNBC","WSJ","NPR",
    "REUTERS","FORBES","CNBC","AXIOS","PEOPLE","PARADE","ZDNET","MASHABLE",
    # time / place
    "EST","EDT","PST","PDT","CST","CDT","GMT","UTC","MONDAY","TUESDAY","WEDNESDAY",
    "THURSDAY","FRIDAY","SATURDAY","SUNDAY","JANUARY","FEBRUARY","MARCH","APRIL",
    "JUNE","JULY","AUGUST","SEPTEMBER","OCTOBER","NOVEMBER","DECEMBER",
    # generic caps noise
    "FREE","COFFEE","DONUT","DONUTS","REWARDS","OFFER","OFFERS","DEAL","DEALS",
    "PROMO","CODE","CODES","APP","MOBILE","ORDER","MEMBERS","MEMBER","LIMITED",
    "WHILE","SUPPLIES","LAST","HERE","CLAIM","YOURS","HOW","WHAT","WHEN","WHERE",
    "THIS","THAT","WITH","FROM","YOUR","ONLY","NEW","NOW","GET","ALL","ONE",
    "MILLION","GIVEAWAY","NATIONAL","DAY","FIRST","FULL","BREAKING","WATCH",
    "LLC","INC","CORP","CEO","COO","CFO","PR","AP","TV","US","UK","ET","AM","PM",
}

# Tier 1: a code explicitly introduced by the word "code". High precision.
CODE_CUE = re.compile(
    r"""(?:promo\s*code|coupon\s*code|offer\s*code|reward\s*code|code)
        \s*(?:is|:|=|-|—)?\s*
        ["'‘’“”]?\s*
        \b([A-Z][A-Z0-9]{3,19})\b""",
    re.VERBOSE,
)

# Tier 2: any shouty token, only trusted when the item is clearly promo-flavored.
SHOUTY = re.compile(r"\b([A-Z][A-Z0-9]{4,19})\b")

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")


def clean(raw: str) -> str:
    """RSS descriptions arrive as escaped HTML; flatten to readable text."""
    if not raw:
        return ""
    return WS_RE.sub(" ", html.unescape(TAG_RE.sub(" ", html.unescape(raw)))).strip()


@dataclass
class Hit:
    code: str
    confidence: str          # "high" | "medium"
    title: str
    link: str
    source: str
    context: str


def extract_codes(text: str, cfg: dict) -> list[tuple[str, str, str]]:
    """Return [(code, confidence, surrounding_context)] found in text."""
    stop = STOPWORDS | {w.upper() for w in cfg.get("extra_stopwords", [])}
    brand_words = {w.upper() for w in cfg.get("brand_terms", [])}
    stop |= brand_words

    found: dict[str, tuple[str, str]] = {}

    for m in CODE_CUE.finditer(text):
        tok = m.group(1)
        if tok in stop:
            continue
        ctx = text[max(0, m.start() - 60): m.end() + 60].strip()
        found[tok] = ("high", ctx)

    lowered = text.lower()
    promo_ish = sum(k in lowered for k in cfg["promo_keywords"]) >= 2
    if promo_ish:
        for m in SHOUTY.finditer(text):
            tok = m.group(1)
            if tok in stop or tok in found:
                continue
            if tok.isalpha() and len(tok) < 6:   # short all-alpha words are usually noise
                continue
            ctx = text[max(0, m.start() - 60): m.end() + 60].strip()
            found[tok] = ("medium", ctx)

    return [(c, conf, ctx) for c, (conf, ctx) in found.items()]


# ------------------------------------------------------------------ sources

def gnews_url(query: str) -> str:
    q = urllib.parse.quote_plus(query)
    return f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"


# Google News rate-limits bursts of RSS queries (HTTP 429). Space out requests
# to any one host, and back off politely when told to.
_LAST_HIT: dict[str, float] = {}
_HIT_LOCK = threading.Lock()
MIN_GAP = 1.5          # seconds between calls to the same host
MAX_RETRIES = 3


def _throttle(url: str) -> None:
    host = urllib.parse.urlparse(url).netloc
    with _HIT_LOCK:
        wait = MIN_GAP - (time.time() - _LAST_HIT.get(host, 0.0))
        if wait > 0:
            time.sleep(wait)
        _LAST_HIT[host] = time.time()


def fetch_feed(name: str, url: str, timeout: int = 15) -> list[dict]:
    """Parse an RSS/Atom feed into uniform item dicts. Never raises."""
    root = None
    for attempt in range(MAX_RETRIES):
        try:
            _throttle(url)
            r = requests.get(url, headers=UA, timeout=timeout)
            if r.status_code == 429:
                backoff = 2 ** attempt * 2 + random.random()
                print(f"  ~ {name}: rate-limited, retrying in {backoff:.1f}s",
                      file=sys.stderr)
                time.sleep(backoff)
                continue
            r.raise_for_status()
            root = ET.fromstring(r.content)
            break
        except Exception as e:
            if attempt == MAX_RETRIES - 1:
                print(f"  ! {name}: {type(e).__name__}: {e}", file=sys.stderr)
                return []
            time.sleep(1.5 * (attempt + 1))
    if root is None:
        return []

    items = []
    # RSS 2.0
    for it in root.findall(".//item"):
        items.append({
            "title": clean(it.findtext("title") or ""),
            "summary": clean(it.findtext("description") or ""),
            "link": (it.findtext("link") or "").strip(),
            "source": name,
        })
    # Atom
    ns = "{http://www.w3.org/2005/Atom}"
    for it in root.findall(f".//{ns}entry"):
        link_el = it.find(f"{ns}link")
        items.append({
            "title": clean(it.findtext(f"{ns}title") or ""),
            "summary": clean(it.findtext(f"{ns}summary") or ""),
            "link": (link_el.get("href") if link_el is not None else "") or "",
            "source": name,
        })
    return items


def collect(cfg: dict) -> list[dict]:
    jobs: list[tuple[str, str]] = []
    for q in cfg.get("news_queries", []):
        jobs.append((f"news:{q[:28]}", gnews_url(q)))
    for feed in cfg.get("feeds", []):
        jobs.append((feed["name"], feed["url"]))

    out: list[dict] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = {pool.submit(fetch_feed, n, u): n for n, u in jobs}
        for f in as_completed(futs):
            out.extend(f.result())
    return out


# ------------------------------------------------------------------- memory

def db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.execute("CREATE TABLE IF NOT EXISTS seen_items (key TEXT PRIMARY KEY, ts TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS seen_codes (code TEXT PRIMARY KEY, ts TEXT, link TEXT)")
    con.commit()
    return con


def is_new_code(con: sqlite3.Connection, code: str, link: str) -> bool:
    cur = con.execute("SELECT 1 FROM seen_codes WHERE code=?", (code,))
    if cur.fetchone():
        return False
    con.execute("INSERT INTO seen_codes VALUES (?,?,?)",
                (code, datetime.now(timezone.utc).isoformat(), link))
    con.commit()
    return True


# -------------------------------------------------------------- notification

def notify(cfg: dict, title: str, body: str, link: str = "") -> None:
    topic = cfg.get("ntfy_topic")
    if topic:
        try:
            headers = {"Title": title, "Priority": "high", "Tags": "coffee"}
            if link:
                headers["Click"] = link
            requests.post(f"https://ntfy.sh/{topic}",
                          data=body.encode("utf-8"), headers=headers, timeout=10)
        except Exception as e:
            print(f"  ! ntfy push failed: {e}", file=sys.stderr)

    if cfg.get("macos_notification", True) and sys.platform == "darwin":
        try:
            safe_t = title.replace('"', "'")
            safe_b = body.replace('"', "'")[:200]
            subprocess.run(
                ["osascript", "-e",
                 f'display notification "{safe_b}" with title "{safe_t}" sound name "Glass"'],
                check=False, capture_output=True, timeout=10)
        except Exception:
            pass


# -------------------------------------------------------------------- driver

def matches_brand(text: str, cfg: dict) -> bool:
    """True when an item is actually about the brand being watched.

    brand_terms already doubles as a stopword list, so DUNKIN is never read
    as a code. This is the other half of its job: the general deal blogs in
    the feed list post about every retailer there is, and without a gate a
    Walmart code fires a Dunkin alert. Word boundaries, so "donut" does not
    match inside some longer word.

    Set brand_filter false to go back to catching every code on the feeds.
    """
    if not cfg.get("brand_filter", True):
        return True
    terms = [t.strip().lower() for t in cfg.get("brand_terms", []) if t.strip()]
    if not terms:
        return True
    low = text.lower()
    return any(re.search(rf"\b{re.escape(t)}\b", low) for t in terms)


def run_once(cfg: dict, con: sqlite3.Connection, quiet: bool = False) -> list[Hit]:
    items = collect(cfg)
    if not quiet:
        print(f"  fetched {len(items)} items across "
              f"{len(cfg.get('news_queries',[]))+len(cfg.get('feeds',[]))} sources")

    hits: list[Hit] = []
    for it in items:
        blob = f"{it['title']} {it['summary']}"
        key = it["link"] or blob[:120]
        cur = con.execute("SELECT 1 FROM seen_items WHERE key=?", (key,))
        first_time = cur.fetchone() is None
        if first_time:
            con.execute("INSERT OR IGNORE INTO seen_items VALUES (?,?)",
                        (key, datetime.now(timezone.utc).isoformat()))

        if not matches_brand(blob, cfg):
            continue

        for code, conf, ctx in extract_codes(blob, cfg):
            if is_new_code(con, code, it["link"]):
                hits.append(Hit(code, conf, it["title"], it["link"], it["source"], ctx))
    con.commit()
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description="coffeju - watch public feeds for promo codes.")
    ap.add_argument("--once", action="store_true", help="single pass then exit")
    ap.add_argument("--interval", type=int, default=None, help="seconds between polls")
    ap.add_argument("--test-notify", action="store_true", help="send a test push and exit")
    ap.add_argument("--reset", action="store_true", help="forget everything seen so far")
    ap.add_argument("--config", default=CONFIG_PATH)
    args = ap.parse_args()

    cfg = load_config(args.config)

    if args.test_notify:
        notify(cfg, "coffeju test", "If you can read this, notifications work.")
        print(f"Test sent. ntfy topic: {cfg.get('ntfy_topic') or '(none configured)'}")
        return 0

    if args.reset and os.path.exists(DB_PATH):
        os.remove(DB_PATH)
        print("Cleared seen history.")

    con = db()
    interval = args.interval or cfg.get("poll_seconds", 60)

    # First run would otherwise fire a notification for every historical code.
    cold_start = con.execute("SELECT COUNT(*) FROM seen_items").fetchone()[0] == 0

    while True:
        stamp = datetime.now().strftime("%H:%M:%S")
        print(f"[{stamp}] polling...")
        hits = run_once(cfg, con)

        if cold_start:
            print(f"  cold start: indexed {len(hits)} existing code(s), not alerting:")
            for h in sorted(hits, key=lambda x: x.confidence):
                print(f"    [{h.confidence:6}] {h.code:18} {h.source}")
            cold_start = False
        else:
            for h in hits:
                if h.confidence == "medium" and not cfg.get("alert_on_medium", False):
                    print(f"  (medium, muted) {h.code} - {h.title[:60]}")
                    continue
                line = f"{h.code}  [{h.confidence}]"
                print(f"  >>> {line}  {h.title[:70]}")
                notify(cfg, f"Code: {h.code}", f"{h.title}\n\n{h.context}", h.link)
            if not hits:
                print("  nothing new")

        if args.once:
            return 0
        time.sleep(interval)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nstopped.")
