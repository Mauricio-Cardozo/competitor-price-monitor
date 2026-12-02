# Changelog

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
