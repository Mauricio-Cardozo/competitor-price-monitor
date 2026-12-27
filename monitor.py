#!/usr/bin/env python3
"""Competitor Price Monitor: collect public prices from Shopify and WooCommerce stores."""

import argparse, csv, html, sys, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests

USER_AGENT = "CompetitorPriceMonitor/1.0 (+github.com/mauricio-cardozo/competitor-price-monitor)"
ROBOTS_AGENT = "CompetitorPriceMonitor"
TIMEOUT = 20
MAX_RETRIES = 3

COLUMNS = [
    "store", "platform", "product_id", "variant_id", "sku", "name", "price",
    "compare_at_price", "currency", "in_stock", "url", "scraped_at",
    "full_catalog",
]


class RobotsDisallowed(Exception):
    pass


# ---------------------------------------------------------------- pure helpers

def normalize_base(url: str) -> str:
    """'Allbirds.com/collections/x' -> 'https://allbirds.com'"""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc.lower()}"


def store_domain(base_url: str) -> str:
    domain = urlparse(base_url).netloc.lower()
    return domain[4:] if domain.startswith("www.") else domain


def read_stores_file(path) -> list[str]:
    stores = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            stores.append(line)
    return stores


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _to_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_shopify(data: dict, store: str, base_url: str | None = None, scraped_at: str | None = None) -> list[dict]:
    """One row per variant from a /products.json payload."""
    base_url = base_url or f"https://{store}"
    scraped_at = scraped_at or _now()
    rows = []
    for product in data.get("products", []):
        for variant in product.get("variants", []):
            title = product.get("title", "")
            variant_title = variant.get("title")
            name = title if not variant_title or variant_title == "Default Title" else f"{title} - {variant_title}"
            compare_at = _to_float(variant.get("compare_at_price"))
            rows.append({
                "store": store,
                "platform": "shopify",
                "product_id": product.get("id", ""),
                "variant_id": variant.get("id", ""),
                "sku": variant.get("sku") or "",
                "name": html.unescape(name),
                "price": _to_float(variant.get("price")),
                "compare_at_price": compare_at if compare_at is not None else "",
                "currency": "",
                "in_stock": variant.get("available", ""),
                "url": f"{base_url}/products/{product.get('handle', '')}",
                "scraped_at": scraped_at,
            })
    return rows


def _minor_units(value, minor_unit: int) -> float | None:
    number = _to_float(value)
    if number is None:
        return None
    return round(number / 10 ** minor_unit, minor_unit)


def parse_woocommerce(data: list, store: str, base_url: str | None = None, scraped_at: str | None = None) -> list[dict]:
    """One row per product from a WooCommerce Store API payload (prices come in minor units)."""
    scraped_at = scraped_at or _now()
    rows = []
    for product in data:
        prices = product.get("prices") or {}
        minor = int(prices.get("currency_minor_unit", 2) or 0)
        price = _minor_units(prices.get("price"), minor)
        regular = _minor_units(prices.get("regular_price"), minor)
        rows.append({
            "store": store,
            "platform": "woocommerce",
            "product_id": product.get("id", ""),
            "variant_id": "",
            "sku": product.get("sku") or "",
            "name": html.unescape(product.get("name", "")),
            "price": price,
            "compare_at_price": regular if regular is not None and regular != price else "",
            "currency": prices.get("currency_code", ""),
            "in_stock": product.get("is_in_stock", ""),
            "url": product.get("permalink", ""),
            "scraped_at": scraped_at,
        })
    return rows


# --------------------------------------------------------------------- network

class Client:
    """requests wrapper: honest User-Agent, delay between requests, retries and robots.txt."""

    def __init__(self, delay: float = 1.0, sleep=time.sleep):
        self.delay = delay
        self.sleep = sleep
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self._last_request = None
        self._robots = {}

    def _throttle(self):
        if self._last_request is not None:
            wait = self.delay - (time.monotonic() - self._last_request)
            if wait > 0:
                self.sleep(wait)

    def get(self, url: str):
        """GET with timeout and up to MAX_RETRIES retries (growing wait) on 429/5xx. May return None."""
        resp = None
        for attempt in range(MAX_RETRIES + 1):
            self._throttle()
            try:
                resp = self.session.get(url, timeout=TIMEOUT)
            except requests.RequestException:
                resp = None
            self._last_request = time.monotonic()
            if resp is not None and resp.status_code != 429 and resp.status_code < 500:
                return resp
            if attempt < MAX_RETRIES:
                self.sleep(2 * 2 ** attempt)
        return resp

    def allowed(self, url: str) -> bool:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self._robots:
            parser = RobotFileParser()
            resp = self.get(f"{origin}/robots.txt")
            if resp is None:
                parser.allow_all = True  # unreachable robots.txt: same as no robots.txt
            elif resp.status_code == 200:
                parser.parse(resp.text.splitlines())
            elif resp.status_code in (401, 403) or resp.status_code >= 500:
                parser.disallow_all = True
            else:
                parser.allow_all = True
            self._robots[origin] = parser
        return self._robots[origin].can_fetch(ROBOTS_AGENT, url)

    def get_json(self, url: str):
        """Parsed JSON, or None on any failure. Raises RobotsDisallowed if robots.txt forbids the URL."""
        if not self.allowed(url):
            raise RobotsDisallowed(url)
        resp = self.get(url)
        if resp is None or resp.status_code != 200:
            return None
        try:
            return resp.json()
        except ValueError:
            return None


def detect_platform(base_url: str, client) -> str:
    data = client.get_json(f"{base_url}/products.json?limit=1")
    if isinstance(data, dict) and "products" in data:
        return "shopify"
    data = client.get_json(f"{base_url}/wp-json/wc/store/v1/products?per_page=1")
    if isinstance(data, list):
        return "woocommerce"
    return "unsupported"


def _paginate(base_url: str, client, path: str, per_page_max: int, limit: int, key=None) -> tuple[list, bool]:
    """(items, whether the whole catalog was read)."""
    items, page, full = [], 1, False
    per_page = min(per_page_max, limit)
    while len(items) < limit:
        param = "limit" if key else "per_page"
        data = client.get_json(f"{base_url}{path}?{param}={per_page}&page={page}")
        batch = data.get(key) if key and isinstance(data, dict) else data
        if not isinstance(batch, list):
            print(f"Warning: page {page} of {base_url} failed, keeping what was collected", file=sys.stderr)
            break
        if not batch:
            full = True
            break
        items.extend(batch)
        page += 1
    return items[:limit], full


def fetch_shopify(base_url: str, client, limit: int) -> tuple[dict, bool]:
    products, full = _paginate(base_url, client, "/products.json", 250, limit, key="products")
    return {"products": products}, full


def fetch_woocommerce(base_url: str, client, limit: int) -> tuple[list, bool]:
    return _paginate(base_url, client, "/wp-json/wc/store/v1/products", 100, limit)


def scrape_store(url: str, client, limit: int) -> tuple[str, list[dict]]:
    base = normalize_base(url)
    store = store_domain(base)
    platform = detect_platform(base, client)
    if platform == "unsupported":
        return platform, []
    fetch, parse = {
        "shopify": (fetch_shopify, parse_shopify),
        "woocommerce": (fetch_woocommerce, parse_woocommerce),
    }[platform]
    data, full = fetch(base, client, limit)
    return platform, [{**row, "full_catalog": full} for row in parse(data, store, base)]


def summarize(store: str, platform: str, rows: list[dict]) -> str:
    products = len({r["product_id"] for r in rows})
    variants = len(rows) if platform == "shopify" else "-"
    return f"{store:<30} {platform:<12} products={products:<6} variants={variants}"


def write_csv(rows: list[dict], path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Collect public prices from Shopify and WooCommerce stores")
    parser.add_argument("stores", nargs="*", help="Store URLs, e.g. https://www.allbirds.com")
    parser.add_argument("--stores", "-s", dest="stores_file", help="Text file with one store URL per line (# for comments)")
    parser.add_argument("--limit", type=int, default=200, help="Max products per store (default: 200)")
    parser.add_argument("--output", "-o", help="Output CSV path (default: output/prices_<timestamp>.csv)")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds to wait between requests (default: 1.0)")
    args = parser.parse_args(argv)

    urls = list(args.stores)
    if args.stores_file:
        urls += read_stores_file(args.stores_file)
    if not urls:
        parser.error("give at least one store URL or --stores FILE")

    client = Client(delay=args.delay)
    all_rows = []
    for url in urls:
        label = store_domain(normalize_base(url))
        try:
            platform, rows = scrape_store(url, client, args.limit)
        except RobotsDisallowed as e:
            print(f"Warning: robots.txt disallows {e}, skipping {label}", file=sys.stderr)
            continue
        if platform == "unsupported":
            print(f"Warning: {label} is not a public Shopify or WooCommerce catalog, skipping", file=sys.stderr)
            continue
        print(summarize(label, platform, rows))
        if rows and not rows[0]["full_catalog"]:
            print(f"Warning: {label} was not read to the end, so products that disappear can't be reported. "
                  "Try a higher --limit", file=sys.stderr)
        all_rows.extend(rows)

    if not all_rows:
        sys.exit("No products collected")

    out = Path(args.output) if args.output else Path("output") / f"prices_{datetime.now():%Y%m%d_%H%M%S}.csv"
    write_csv(all_rows, out)
    print(f"{len(all_rows)} rows → {out}")


if __name__ == "__main__":
    main()
