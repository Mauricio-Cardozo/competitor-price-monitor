import csv
import sqlite3

import pytest

import track

FIELDS = ["store", "platform", "product_id", "variant_id", "sku", "name", "price", "scraped_at", "full_catalog"]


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
    assert "0 price drops, 0 increases, 3 new, 0 gone" in out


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
    assert "1 price drop, 1 increase, 0 new, 0 gone" in out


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
    assert track.row_key({"store": "s", "sku": "X", "variant_id": "1", "product_id": "2"}) == ("s", "id:1")
    assert track.row_key({"store": "s", "sku": "X", "product_id": "2"}) == ("s", "id:2")
    assert track.row_key({"store": "s", "sku": "X", "name": "Mug"}) == ("s", "sku:X")
    assert track.row_key({"store": "s", "name": " Mug "}) == ("s", "name:mug")


def shoe(variant, price, **extra):
    return {"store": "a.com", "platform": "shopify", "product_id": "1", "variant_id": variant,
            "name": f"Runner - {variant}", "price": price, "full_catalog": "True", **extra}


def compare(before, after):
    return track.compare(track.snapshot(before), track.snapshot(after))


def test_variants_that_share_a_sku_are_not_a_false_change():
    rows = [shoe("8", "14", sku="S"), shoe("9", "10", sku="S")]
    assert compare(rows, rows).lines == []


def test_repeated_product_with_two_prices_is_skipped_and_named():
    rows = [{"store": "a.com", "sku": "S", "name": "Mug", "price": p} for p in ("14", "10")]
    report = compare(rows, rows)
    assert report.lines == [] and "Mug" in report.warnings[0]
    assert compare(rows, rows[:1]).lines == []  # known, so not reported as new


def test_sizes_with_the_same_change_are_one_line():
    before = [shoe("8", "100"), shoe("9", "100"), shoe("10", "100")]
    after = [shoe("8", "80"), shoe("9", "80"), shoe("10", "120")]
    lines = [(l["change"], l["product"], l["variants"], l["percent"]) for l in compare(before, after).lines]
    assert lines == [("drop", "Runner", 2, -20.0), ("increase", "Runner - 10", 1, 20.0)]


def test_gone_products_need_a_full_catalog():
    before = [shoe("8", "100"), {**shoe("1", "20"), "product_id": "2", "name": "Socks"}]
    assert [(l["change"], l["product"]) for l in compare(before, before[:1]).lines] == [("gone", "Socks")]

    partial = compare(before, [shoe("8", "100", full_catalog="False")])
    assert partial.lines == [] and "may still be on sale" in partial.warnings[0]


def test_new_products_after_a_partial_snapshot_carry_a_warning():
    report = compare([shoe("8", "100", full_catalog="")], [shoe("8", "100"), shoe("9", "100")])
    assert report.lines[0]["change"] == "new" and "may have been there already" in report.warnings[0]


def test_monitor_prices_with_three_decimals_are_not_thousands():
    assert track.row_price({"platform": "shopify", "price": "12.345"}) == 12.345
    assert track.row_price({"price": "12.345"}) == 12345


def test_several_files_in_any_order_and_the_same_report_twice(tmp_path, capsys):
    old = write_snapshot(tmp_path / "1.csv", [shoe("8", "100", scraped_at="2026-12-01T09:00:00+00:00")])
    mid = write_snapshot(tmp_path / "2.csv", [shoe("8", "90", scraped_at="2026-12-08T09:00:00+00:00")])
    new = write_snapshot(tmp_path / "3.csv", [shoe("8", "81", scraped_at="2026-12-15T09:00:00+00:00")])
    out = tmp_path / "report.csv"
    args = [new, old, mid, "--db", str(tmp_path / "h.db"), "-o", str(out)]
    track.main(args)
    first = capsys.readouterr().out
    assert "90.00" in first and "-10.0%" in first and "1 price drop," in first
    track.main(args)
    assert capsys.readouterr().out == first
    assert out.read_text().splitlines()[1] == "a.com,drop,Runner - 8,1,90.0,81.0,-9.0,-10.0,"


def test_a_product_that_comes_back_is_not_new(tmp_path, capsys):
    for day, rows in enumerate([["8", "9"], ["8"], ["8", "9"]], start=1):
        capsys.readouterr()
        run(tmp_path, [shoe(v, "100", scraped_at=f"2026-12-0{day}") for v in rows], name=f"{day}.csv")
    assert "No price changes" in capsys.readouterr().out


def test_file_without_price_column_is_a_readable_error(tmp_path):
    path = tmp_path / "x.csv"
    path.write_text("name;cost\nMug;2\n")
    with pytest.raises(ValueError, match="Missing column: price"):
        track.load_csv(path)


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
    assert "3 new" in capsys.readouterr().out
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM prices_v3").fetchone()[0] == 3
