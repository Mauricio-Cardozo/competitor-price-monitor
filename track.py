#!/usr/bin/env python3
"""Compare a price snapshot (CSV from monitor.py) against the last known prices."""

import argparse, csv, re, sqlite3, sys
from datetime import datetime
from pathlib import Path

DEFAULT_DB = Path("output") / "price_history.db"
TABLE = "prices_v2"  # old databases had a `prices` table with another schema; it is left untouched


def parse_price(value) -> float | None:
    """'$1,500.00', '1.500,00', '1500', 1500.0 -> 1500.0; empty or unreadable -> None."""
    if value is None:
        return None
    s = re.sub(r"[^\d.,]", "", str(value))
    if not re.search(r"\d", s):
        return None
    if "." in s and "," in s:
        dec = "." if s.rfind(".") > s.rfind(",") else ","
        s = s.replace("," if dec == "." else ".", "").replace(dec, ".")
    elif "." in s or "," in s:
        sep = "." if "." in s else ","
        head, tail = s.rsplit(sep, 1)
        s = head.replace(sep, "") + tail if len(tail) == 3 else head.replace(sep, "") + "." + tail
    try:
        return float(s)
    except ValueError:
        return None


def row_key(row: dict) -> tuple[str, str]:
    """(store, key): SKU if present, else variant/product id, else name."""
    store = (row.get("store") or "").strip()
    sku = (row.get("sku") or "").strip()
    if sku:
        return store, f"sku:{sku}"
    ident = (row.get("variant_id") or row.get("product_id") or "").strip()
    if ident:
        return store, f"id:{ident}"
    return store, f"name:{(row.get('name') or '').strip().lower()}"


def load_csv(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        return list(csv.DictReader(f, dialect=dialect))


def init_db(db_path) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS {TABLE} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            store TEXT,
            key TEXT,
            name TEXT,
            price REAL,
            checked_at TEXT
        )
    """)
    conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{TABLE}_key ON {TABLE} (store, key)")
    conn.commit()
    return conn


def known_state(conn):
    """(set of known (store, key), {(store, key): last non-empty price})."""
    known = {(s, k) for s, k in conn.execute(f"SELECT DISTINCT store, key FROM {TABLE}")}
    last = {
        (s, k): p
        for s, k, p in conn.execute(f"""
            SELECT store, key, price FROM {TABLE}
            WHERE id IN (SELECT MAX(id) FROM {TABLE} WHERE price IS NOT NULL GROUP BY store, key)
        """)
    }
    return known, last


def save_snapshot(conn, rows: list[dict]):
    now = datetime.now().isoformat(timespec="seconds")
    conn.executemany(
        f"INSERT INTO {TABLE} (store, key, name, price, checked_at) VALUES (?, ?, ?, ?, ?)",
        [(*row_key(r), (r.get("name") or "?").strip(), parse_price(r.get("price")), now) for r in rows],
    )
    conn.commit()


def compare(rows: list[dict], known: set, last: dict) -> tuple[list[dict], list[dict]]:
    """Returns (price changes, new products)."""
    changes, new = [], []
    for r in rows:
        key = row_key(r)
        name = (r.get("name") or "?").strip()
        new_price = parse_price(r.get("price"))
        if key not in known:
            new.append({"store": key[0], "name": name, "new": new_price})
            continue
        old_price = last.get(key)
        if old_price is None or new_price is None:
            continue  # nothing to compare against
        if round(old_price, 4) != round(new_price, 4):
            diff = new_price - old_price
            pct = diff / old_price * 100 if old_price else None
            changes.append({"store": key[0], "name": name, "old": old_price, "new": new_price, "diff": diff, "pct": pct})
    return changes, new


def _fmt(value) -> str:
    return "-" if value is None else f"{value:,.2f}"


def print_report(changes: list[dict], new: list[dict], threshold: float | None):
    if threshold is not None:
        changes = [c for c in changes if c["pct"] is not None and abs(c["pct"]) >= threshold]
        new = []  # new products are not price changes
    if not changes and not new:
        suffix = f" of {threshold:g}% or more" if threshold is not None else ""
        print(f"✓ No price changes{suffix}.")
        return

    print(f"{'Store':<22} {'Product':<38} {'Old':>10} {'New':>10} {'Change':>10} {'%':>8}")
    print("-" * 102)
    for c in sorted(changes, key=lambda c: -abs(c["pct"] or 0)):
        pct = "-" if c["pct"] is None else f"{c['pct']:+.1f}%"
        print(f"{c['store'][:22]:<22} {c['name'][:38]:<38} {_fmt(c['old']):>10} {_fmt(c['new']):>10} {c['diff']:>+10.2f} {pct:>8}")
    for n in new:
        print(f"{n['store'][:22]:<22} {n['name'][:38]:<38} {'-':>10} {_fmt(n['new']):>10} {'NEW':>10} {'':>8}")

    drops = sum(1 for c in changes if c["diff"] < 0)
    rises = len(changes) - drops
    print(f"\n{drops} price drops, {rises} increases, {len(new)} new products")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare prices against the last snapshot")
    parser.add_argument("csv", help="Price snapshot CSV (output of monitor.py)")
    parser.add_argument("--alert-threshold", type=float, metavar="PCT",
                        help="Only show price changes of PCT%% or more (hides new products)")
    parser.add_argument("--db", default=str(DEFAULT_DB), help=f"History database (default: {DEFAULT_DB})")
    args = parser.parse_args(argv)

    try:
        rows = load_csv(args.csv)
    except FileNotFoundError:
        sys.exit(f"File not found: {args.csv}")

    conn = init_db(args.db)
    known, last = known_state(conn)
    changes, new = compare(rows, known, last)
    save_snapshot(conn, rows)
    conn.close()

    print_report(changes, new, args.alert_threshold)


if __name__ == "__main__":
    main()
