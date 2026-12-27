"""Runs track.py for the web demo and returns what the page shows."""
import io
import json

import track

THRESHOLDS = [0, 5, 10, 20]


def _load(path: str, which: str) -> track.Snapshot:
    try:
        rows = track.load_csv(path)
    except ValueError as e:
        raise ValueError(f"{which} file: {e}") from None
    if not rows:
        raise ValueError(f"{which} file: it has no products")
    return track.snapshot(rows)


def process(before_path: str, after_path: str) -> dict:
    """Compare two snapshots. Raises ValueError with a readable message if they can't be compared."""
    before, after = _load(before_path, "Earlier"), _load(after_path, "Later")
    shared = before.taken_at.keys() & after.taken_at.keys()
    if not shared:
        raise ValueError("The two files are from different stores")
    swapped = all(before.taken_at[s] > after.taken_at[s] > "" for s in shared)
    if swapped:
        before, after = after, before

    report = track.compare(before, after)
    views = {}
    for threshold in THRESHOLDS:
        lines = track.at_least(report.lines, threshold or None)
        text = io.StringIO()
        track.write_report(lines, text)
        views[threshold] = {"lines": lines, "csv": text.getvalue()}
    return {
        "stores": sorted(after.taken_at),
        "compared": len({(i.store, i.product) for i in after.items.values()}),
        "swapped": swapped,
        "warnings": [*before.warnings, *(w for w in report.warnings if w not in before.warnings)],
        "views": views,
    }


def process_json(before_path: str, after_path: str) -> str:
    return json.dumps(process(before_path, after_path), ensure_ascii=False)
