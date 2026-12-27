![tests](https://github.com/mauricio-cardozo/competitor-price-monitor/actions/workflows/tests.yml/badge.svg)

# Competitor Price Monitor — Shopify & WooCommerce

**Know the moment a competitor changes prices.**

If you run an online store, checking 200 competitor products by hand every week is impossible. This tool pulls the public catalog of any Shopify or WooCommerce store into a clean CSV, then compares each snapshot with the previous one and tells you exactly what moved: price drops, increases, new products and products no longer listed.

No login, no browser, no API keys.

**[Try the comparison in your browser](https://mauricio-cardozo.github.io/competitor-price-monitor/)** with a sample store or your own CSVs.

![Price changes found between two snapshots](screenshots/price-changes.png)

## Quick start

```bash
pip install -r requirements.txt

# 1. Take a snapshot of a store (or several)
python monitor.py https://store.example

# 2. Compare the newest snapshot with the one before
python track.py output/prices_*.csv
```

No store at hand? The repo includes two snapshots of a made-up one: `python track.py sample_data/*.csv`

![Terminal output](screenshots/terminal-output.png)

## How it works

```
store URLs → monitor.py → output/prices_<timestamp>.csv → track.py → price change report
                                                              ↓
                                                    SQLite price history
```

1. **`monitor.py`** detects the platform and reads the store's public catalog endpoints:
   - Shopify: `/products.json`
   - WooCommerce: `/wp-json/wc/store/v1/products`
2. It writes one CSV with the same columns for both platforms (one row per variant on Shopify): `store, platform, product_id, variant_id, sku, name, price, compare_at_price, currency, in_stock, url, scraped_at, full_catalog`.
3. **`track.py`** compares the CSV with the history stored in `output/price_history.db` and prints what changed. Sizes or colors of one product with the same change share one line.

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
python track.py output/prices_*.csv                            # any number of files, in any order
python track.py output/latest.csv --alert-threshold 10         # only price changes of 10% or more
python track.py output/latest.csv --output output/report.csv   # also save the report
```

- Products are identified by store and variant or product id. The SKU is used only if there is no id, because stores sometimes repeat them.
- A product is reported as gone only if the snapshot read the whole catalog. If it stopped at `--limit` or a page failed, you get a warning instead.
- An empty price never counts as a change, and a product listed twice with different prices is skipped and named.
- The first run reports every product as new and builds the baseline. Running the same file again gives the same report.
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

**Tech stack:** Python · requests · SQLite · Pyodide (demo)
