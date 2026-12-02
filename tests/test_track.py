import csv
import sqlite3

import pytest

import track

FIELDS = ["store", "platform", "product_id", "variant_id", "sku", "name", "price"]


def write_snapshot(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({**dict.fromkeys(FIELDS, ""), **r})
    return str(path)


def run(tmp_path, rows, *extra, name="snap.csv"):
    path = write_snapshot(tmp_path / name, rows)
    track.main([path, "--db", str(tmp_path / "h.db"), *extra])


ROWS = [
    {"store": "a.com", "sku": "A1", "name": "Mug", "price": "20.00"},
    {"store": "a.com", "variant_id": "77", "name": "Bag", "price": "50.00"},
    {"store": "b.com", "name": "Hat", "price": "10"},
]


def test_first_run_marks_everything_new(tmp_path, capsys):
    run(tmp_path, ROWS)
    out = capsys.readouterr().out
    assert "0 price drops, 0 increases, 3 new products" in out


def test_identical_second_run_has_no_changes(tmp_path, capsys):
    run(tmp_path, ROWS)
    capsys.readouterr()
    run(tmp_path, ROWS)
    assert "No price changes" in capsys.readouterr().out


def test_price_change_reports_difference_and_percent(tmp_path, capsys):
    run(tmp_path, ROWS)
    capsys.readouterr()
    changed = [dict(ROWS[0], price="25.00"), ROWS[1], dict(ROWS[2], price="9")]
    run(tmp_path, changed)
    out = capsys.readouterr().out
    assert "+5.00" in out and "+25.0%" in out
    assert "-1.00" in out and "-10.0%" in out
    assert "1 price drops, 1 increases, 0 new products" in out


def test_integer_vs_float_is_not_a_change(tmp_path, capsys):
    run(tmp_path, [dict(ROWS[0], price="1500")])
    capsys.readouterr()
    run(tmp_path, [dict(ROWS[0], price="1500.0")])
    assert "No price changes" in capsys.readouterr().out


def test_empty_price_does_not_crash(tmp_path, capsys):
    run(tmp_path, ROWS)
    capsys.readouterr()
    run(tmp_path, [dict(ROWS[0], price=""), ROWS[1], ROWS[2]])
    assert "No price changes" in capsys.readouterr().out
    # and the old price is still remembered afterwards
    run(tmp_path, [dict(ROWS[0], price="30"), ROWS[1], ROWS[2]])
    assert "+10.00" in capsys.readouterr().out


def test_alert_threshold_filters_small_changes(tmp_path, capsys):
    run(tmp_path, ROWS)
    capsys.readouterr()
    changed = [dict(ROWS[0], price="20.50"), ROWS[1], dict(ROWS[2], price="5")]
    run(tmp_path, changed, "--alert-threshold", "10")
    out = capsys.readouterr().out
    assert "Hat" in out and "Mug" not in out


def test_row_key_priority():
    assert track.row_key({"store": "s", "sku": "X", "variant_id": "1"}) == ("s", "sku:X")
    assert track.row_key({"store": "s", "variant_id": "1", "product_id": "2"}) == ("s", "id:1")
    assert track.row_key({"store": "s", "product_id": "2"}) == ("s", "id:2")
    assert track.row_key({"store": "s", "name": " Mug "}) == ("s", "name:mug")


@pytest.mark.parametrize("raw, expected", [("1500", 1500.0), ("1500.0", 1500.0), ("$1,500.00", 1500.0), ("1.500,00", 1500.0), ("", None), ("n/a", None)])
def test_parse_price(raw, expected):
    assert track.parse_price(raw) == expected


def test_reads_bom_and_semicolon_csv(tmp_path):
    path = tmp_path / "x.csv"
    path.write_text("store;name;price\na.com;Mug;20\na.com;Bag;30\n", encoding="utf-8-sig")
    rows = track.load_csv(path)
    assert rows[0]["name"] == "Mug" and rows[1]["price"] == "30"


def test_old_database_schema_is_not_touched(tmp_path, capsys):
    db = tmp_path / "h.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE prices (id INTEGER PRIMARY KEY, name TEXT, price TEXT, source TEXT, checked_at TEXT)")
    conn.execute("INSERT INTO prices (name, price, source, checked_at) VALUES ('Mug', '20', 's', 't')")
    conn.commit(); conn.close()
    run(tmp_path, ROWS)
    assert "3 new products" in capsys.readouterr().out
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM prices_v2").fetchone()[0] == 3
