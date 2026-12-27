#!/usr/bin/env python3
"""Compare price snapshots (CSVs from monitor.py) and report what changed."""

import argparse, csv, re, sqlite3, sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

DEFAULT_DB = Path("output") / "price_history.db"
TABLE = "prices_v3"  # `prices` and `prices_v2` had other schemas; they are left untouched

REPORT_COLUMNS = ["store", "change", "product", "variants", "before", "now", "difference", "percent", "url"]


@dataclass
class Item:
    """One product or variant of a snapshot."""
    store: str
    key: str
    product: str  # shared by the variants of one product
    name: str
    price: float | None
    url: str = ""
    listed: bool = True  # False: known from an older snapshot, missing from the last one


@dataclass
class Snapshot:
    items: dict[tuple[str, str], Item] = field(default_factory=dict)
    taken_at: dict[str, str] = field(default_factory=dict)  # by store; "" if the file doesn't say
    full: dict[str, bool] = field(default_factory=dict)  # by store: was the whole catalog read?
    warnings: list[str] = field(default_factory=list)


@dataclass
class Report:
    lines: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- reading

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


def row_price(row: dict) -> float | None:
    """Files from monitor.py always use a decimal point, so 12.345 there is not 12,345."""
    if row.get("platform"):
        try:
            return float(row["price"])
        except (KeyError, TypeError, ValueError):
            pass
    return parse_price(row.get("price"))


def load_csv(path) -> list[dict]:
    """Rows with lowercase column names. Raises ValueError if there is nothing to compare."""
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    lines = text.splitlines()
    if not lines:
        raise ValueError("The file is empty")
    delimiter = max(",;\t|", key=lines[0].count)
    reader = csv.DictReader(text.splitlines(keepends=True), delimiter=delimiter)
    reader.fieldnames = [(name or "").strip().lower() for name in reader.fieldnames]
    missing = [c for c in ("name", "price") if c not in reader.fieldnames]
    if missing:
        raise ValueError(f"Missing column: {' and '.join(missing)}")
    return [{k: v for k, v in row.items() if k} for row in reader if any(row.values())]


def row_key(row: dict) -> tuple[str, str]:
    """(store, key): variant/product id if present, else SKU, else name.

    The id goes first because it is unique in a store. SKUs are typed by hand and can repeat.
    """
    get = lambda column: (row.get(column) or "").strip()
    store = get("store")
    if ident := get("variant_id") or get("product_id"):
        return store, f"id:{ident}"
    if sku := get("sku"):
        return store, f"sku:{sku}"
    return store, f"name:{get('name').lower()}"


def snapshot(rows: list[dict]) -> Snapshot:
    snap = Snapshot()
    repeated = {}
    for row in rows:
        store, key = row_key(row)
        name = (row.get("name") or "").strip() or "?"
        price = row_price(row)
        url = (row.get("url") or "").strip()
        item = Item(store, key, (row.get("product_id") or "").strip() or key, name, price, url)
        first = snap.items.setdefault((store, key), item)
        if first is not item and first.price != price:
            repeated.setdefault((store, key), name)
        snap.taken_at[store] = max(snap.taken_at.get(store, ""), (row.get("scraped_at") or "").strip())
        full = (row.get("full_catalog") or "").strip().lower() == "true"
        snap.full[store] = snap.full.get(store, True) and full
    for key in repeated:
        del snap.items[key]  # two prices for one product: comparing either would be a guess
    if repeated:
        names = ", ".join(list(repeated.values())[:3]) + ("…" if len(repeated) > 3 else "")
        snap.warnings.append(f"Not compared, because the file has them twice with different prices: {names}")
    return snap


# -------------------------------------------------------------- comparing

def _label(items: list[Item]) -> str:
    """'Trail Runner - 8' and 'Trail Runner - 9' -> 'Trail Runner'."""
    if len(items) == 1:
        return items[0].name
    parts = [i.name.split(" - ") for i in items]
    shared = []
    for words in zip(*parts):
        if len(set(words)) > 1:
            break
        shared.append(words[0])
    return " - ".join(shared) or items[0].name


def _line(kind: str, items: list[Item], before: float | None, now: float | None) -> dict:
    diff = pct = None
    if before is not None and now is not None:
        diff = round(now - before, 4)
        pct = round(diff / before * 100, 1) if before else None
    return {
        "store": items[0].store, "change": kind, "product": _label(items), "variants": len(items),
        "before": before, "now": now, "difference": diff, "percent": pct, "url": items[0].url,
    }


def compare(before: Snapshot, after: Snapshot) -> Report:
    """What changed, with one line per product when its variants changed the same way."""
    report = Report(warnings=[*after.warnings])
    groups: dict[tuple, list[Item]] = {}
    for key, item in after.items.items():
        old = before.items.get(key)
        if old is None:
            groups.setdefault((item.store, "new", item.product, None, item.price), []).append(item)
        elif old.price is not None and item.price is not None and round(old.price, 4) != round(item.price, 4):
            kind = "drop" if item.price < old.price else "increase"
            groups.setdefault((item.store, kind, item.product, old.price, item.price), []).append(item)

    missing = {}
    for key, item in before.items.items():
        if item.listed and key not in after.items and item.store in after.full:
            if after.full[item.store]:
                groups.setdefault((item.store, "gone", item.product, item.price, None), []).append(item)
            else:
                missing.setdefault(item.store, set()).add(item.product)
    for store, products in missing.items():
        report.warnings.append(
            f"{len(products)} product{'s' * (len(products) != 1)} from before not found in {store or 'the new file'}. "
            "The snapshot doesn't say it read the whole catalog, so they may still be on sale"
        )
    for store in {g[0] for g in groups if g[1] == "new"}:
        if before.full.get(store) is False:
            report.warnings.append(
                f"The earlier snapshot of {store or 'the store'} doesn't say it read the whole catalog, "
                "so “new” products may have been there already"
            )

    order = {"drop": 0, "increase": 0, "new": 1, "gone": 2}
    report.lines = sorted(
        (_line(kind, items, old, new) for (_, kind, _, old, new), items in groups.items()),
        key=lambda line: (order[line["change"]], -abs(line["percent"] or 0)),
    )
    return report


def at_least(lines: list[dict], threshold: float | None) -> list[dict]:
    """Price changes of `threshold` % or more. New and gone products are not price changes."""
    if threshold is None:
        return lines
    return [line for line in lines if line["percent"] is not None and abs(line["percent"]) >= threshold]


# ---------------------------------------------------------------- history

def init_db(db_path) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS {TABLE} (
            store TEXT, taken_at TEXT, full_catalog INTEGER,
            key TEXT, product TEXT, name TEXT, price REAL, url TEXT,
            PRIMARY KEY (store, taken_at, key)
        )
    """)
    conn.commit()
    return conn


def save_snapshot(conn, snap: Snapshot):
    """Store it once: a file that is already in the history is not added again."""
    for store in snap.taken_at:
        snap.taken_at[store] = snap.taken_at[store] or datetime.now().isoformat()
    conn.executemany(
        f"INSERT OR IGNORE INTO {TABLE} VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [(i.store, snap.taken_at[i.store], snap.full[i.store], i.key, i.product, i.name, i.price, i.url)
         for i in snap.items.values()],
    )
    conn.commit()


def state_before(conn, snap: Snapshot) -> Snapshot:
    """Everything known about each store before `snap`, with the last price that could be read."""
    state = Snapshot()
    for store, taken_at in snap.taken_at.items():
        rows = conn.execute(
            f"SELECT taken_at, full_catalog, key, product, name, price, url FROM {TABLE} "
            "WHERE store = ? AND taken_at < ? ORDER BY taken_at", (store, taken_at),
        ).fetchall()
        for when, full, key, product, name, price, url in rows:
            old = state.items.get((store, key))
            if price is None and old:
                price = old.price
            state.items[store, key] = Item(store, key, product, name, price, url, listed=when == rows[-1][0])
            state.full[store] = bool(full)
    return state


# ----------------------------------------------------------------- output

def _fmt(value) -> str:
    return "-" if value is None else f"{value:,.2f}"


def summary(lines: list[dict]) -> str:
    count = lambda kind: sum(line["change"] == kind for line in lines)
    drops, rises = count("drop"), count("increase")
    text = f"{drops} price drop{'s' * (drops != 1)}, {rises} increase{'s' * (rises != 1)}, {count('new')} new"
    return f"{text}, {count('gone')} gone"


def write_report(lines: list[dict], file):
    writer = csv.DictWriter(file, fieldnames=REPORT_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(lines)


def print_report(lines: list[dict], threshold: float | None = None):
    if not lines:
        suffix = f" of {threshold:g}% or more" if threshold is not None else ""
        print(f"✓ No price changes{suffix}.")
        return
    print(f"{'Store':<22} {'Product':<38} {'Before':>10} {'Now':>10} {'Change':>10} {'%':>8}")
    print("-" * 102)
    for line in lines:
        name = line["product"]
        if line["variants"] > 1:
            tail = f" ({line['variants']} variants)"
            name = name[:38 - len(tail)] + tail
        change = f"{line['difference']:+,.2f}" if line["difference"] is not None else line["change"].upper()
        pct = "" if line["percent"] is None else f"{line['percent']:+.1f}%"
        print(f"{line['store'][:22]:<22} {name[:38]:<38} {_fmt(line['before']):>10} {_fmt(line['now']):>10} {change:>10} {pct:>8}")
    print(f"\n{summary(lines)}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare each store's newest snapshot with what was known before")
    parser.add_argument("csv", nargs="+", help="Snapshot CSVs from monitor.py, in any order")
    parser.add_argument("--alert-threshold", type=float, metavar="PCT",
                        help="Only show price changes of PCT%% or more (hides new and gone products)")
    parser.add_argument("--output", "-o", help="Also write the report to this CSV")
    parser.add_argument("--db", default=str(DEFAULT_DB), help=f"History database (default: {DEFAULT_DB})")
    args = parser.parse_args(argv)

    conn = init_db(args.db)
    newest: dict[str, Snapshot] = {}
    for path in args.csv:
        try:
            snap = snapshot(load_csv(path))
        except FileNotFoundError:
            sys.exit(f"File not found: {path}")
        except ValueError as e:
            sys.exit(f"{path}: {e}")
        save_snapshot(conn, snap)
        for store, taken_at in snap.taken_at.items():
            if store not in newest or taken_at > newest[store].taken_at[store]:
                newest[store] = Snapshot(
                    {k: i for k, i in snap.items.items() if i.store == store},
                    {store: taken_at}, {store: snap.full[store]}, snap.warnings,
                )

    lines, warnings = [], []
    for snap in newest.values():
        report = compare(state_before(conn, snap), snap)
        lines += report.lines
        warnings += [w for w in report.warnings if w not in warnings]
    conn.close()

    lines = at_least(lines, args.alert_threshold)
    print_report(lines, args.alert_threshold)
    for warning in warnings:
        print(f"Warning: {warning}", file=sys.stderr)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        with open(args.output, "w", newline="", encoding="utf-8") as f:
            write_report(lines, f)
        print(f"Report → {args.output}")


if __name__ == "__main__":
    main()
