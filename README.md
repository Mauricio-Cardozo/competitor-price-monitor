![tests](https://github.com/mauricio-cardozo/competitor-price-monitor/actions/workflows/tests.yml/badge.svg)

# Competitor Price Monitor — Shopify & WooCommerce

**Know the moment a competitor changes prices.**

If you run an online store, checking 200 competitor products by hand every week is impossible. This tool pulls the public catalog of any Shopify or WooCommerce store into a clean CSV, then compares each snapshot with the previous one and tells you exactly what moved: price drops, increases and new products.

No login, no browser, no API keys.

## Quick start

```bash
pip install -r requirements.txt

# 1. Take a snapshot of a store (or several)
python monitor.py https://www.allbirds.com --limit 50

# 2. Compare it with the previous snapshot
python track.py output/prices_*.csv
```

Run the second command again after the next snapshot and you get a report like this:

```
Store                  Product                                       Old        New     Change        %
------------------------------------------------------------------------------------------------------
allbirds.com           Women's Recycled Tee - Logo - Natural       52.00      22.00     -30.00   -57.7%
allbirds.com           Women's Recycled Tee - Logo - Heathere      22.00      19.80      -2.20   -10.0%

2 price drops, 0 increases, 0 new products
```

## How it works

```
store URLs → monitor.py → output/prices_<timestamp>.csv → track.py → price change report
                                                              ↓
                                                    SQLite price history
```

1. **`monitor.py`** detects the platform and reads the store's public catalog endpoints:
   - Shopify: `/products.json`
   - WooCommerce: `/wp-json/wc/store/v1/products`
2. It writes one CSV with the same columns for both platforms (one row per variant on Shopify): `store, platform, product_id, variant_id, sku, name, price, compare_at_price, currency, in_stock, url, scraped_at`.
3. **`track.py`** compares the CSV with the history stored in `output/price_history.db` and prints what changed.

### monitor.py

```bash
python monitor.py https://store1.com https://store2.com
python monitor.py --stores stores.txt --limit 200 --output output/prices.csv --delay 1.0
```

| Option | Description |
|--------|-------------|
| `--stores FILE` | Text file with one URL per line (`#` for comments). See `stores.example.txt` |
| `--limit N` | Max products per store (default 200) |
| `--output PATH` | Output CSV (default `output/prices_<timestamp>.csv`) |
| `--delay S` | Seconds between requests (default 1.0) |

### track.py

```bash
python track.py output/prices_20261201_093000.csv
python track.py output/prices_20261208_093000.csv --alert-threshold 10   # only changes of 10% or more
```

- Products are identified by `(store, sku)`; if there is no SKU, by `(store, variant id or product id)`; otherwise by `(store, name)`.
- Prices are compared as numbers, so `1500` and `1500.0` are not a change, and an empty price never breaks the run.
- The first run reports every product as new and builds the baseline.
- Run it on a schedule to get a weekly report, e.g. with cron:

  ```
  0 9 * * 1 cd /path/to/project && python monitor.py --stores stores.txt -o output/latest.csv && python track.py output/latest.csv
  ```

## Responsible use

- It only reads **public** catalog data. Nothing is logged into or bypassed.
- It checks `robots.txt` before every path and skips a store if the path is disallowed.
- It waits between requests (`--delay`, 1 second by default), uses a 20 s timeout and retries politely on `429`/`5xx` errors with growing waits.
- It identifies itself honestly with the `User-Agent` `CompetitorPriceMonitor/1.0`.
- You are responsible for complying with the terms of use of every site you monitor.

## Extending to other sites

Stores that are not Shopify or WooCommerce can be added with a custom parser, or with Playwright for JavaScript-heavy sites. I offer this as a custom service.

## Project origin

This project started as a scraper for a B2B marketplace in LATAM and was rebuilt to work with any public Shopify or WooCommerce store.

## Running tests

```bash
pip install -r requirements-dev.txt && pytest
```

## License

MIT — see [LICENSE](LICENSE).

---

**Tech stack:** Python · requests · SQLite
