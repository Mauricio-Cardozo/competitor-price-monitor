# Changelog

## [3.0.0] - 2026-12-27

### Added
- Web demo: compare two snapshots in the browser, with a made-up sample store.
- Products no longer listed are reported when the whole catalog was read (new `full_catalog` column).
- `track.py` accepts several files in any order, and `--output` saves the report as CSV.

### Changed
- **BREAKING:** products are identified by variant or product id before SKU, and the history uses the new `prices_v3` table. The first run builds a new baseline.
- Variants of one product with the same change share one line.
- Screenshots and examples use a made-up store.

### Fixed
- Variants that share a SKU no longer show price changes that didn't happen.
- `python track.py output/prices_*.csv` failed with more than one file.
- Names from WooCommerce no longer contain HTML codes such as `&#8217;`.
- Prices with three decimals are no longer read as thousands.

## [2.0.0] - 2026-12-02

### Added
- `monitor.py`: public catalog monitor for Shopify and WooCommerce stores (robots.txt, delay, retries).
- `track.py`: products keyed by store, numeric price comparison, change table with % and `--alert-threshold`.
- Tests, CI workflow and MIT license.

### Removed
- **BREAKING:** the Dropi scraper (`scraper.py`, `clean_csv.py`) and the `--all` option of `track.py`.

### Changed
- **BREAKING:** price history is stored in the `prices_v2` table; older databases are not migrated.
- Repository renamed to `competitor-price-monitor`.
