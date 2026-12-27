import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SAMPLES = ROOT / "sample_data"
sys.path.insert(0, str(ROOT / "web"))

import bridge  # noqa: E402

BEFORE, AFTER = str(SAMPLES / "last_week.csv"), str(SAMPLES / "this_week.csv")


def test_sample_result_matches_the_tool():
    """The page shows this file before Python loads, so it must stay in sync."""
    saved = json.loads((ROOT / "web" / "samples" / "report.json").read_text(encoding="utf-8"))
    assert json.loads(bridge.process_json(BEFORE, AFTER)) == saved


def test_files_in_the_wrong_order_are_swapped():
    right, wrong = bridge.process(BEFORE, AFTER), bridge.process(AFTER, BEFORE)
    assert wrong["swapped"] and not right["swapped"]
    assert wrong["views"] == right["views"]


def test_threshold_keeps_only_price_changes():
    views = bridge.process(BEFORE, AFTER)["views"]
    assert {line["change"] for line in views[0]["lines"]} == {"drop", "increase", "new", "gone"}
    assert all(abs(line["percent"]) >= 10 for line in views[10]["lines"])


@pytest.mark.parametrize("content, message", [
    ("name,cost\nMug,2\n", "Later file: Missing column: price"),
    ("store,name,price\nother.com,Mug,2\n", "different stores"),
    ("", "Later file: The file is empty"),
])
def test_files_that_cannot_be_compared(tmp_path, content, message):
    path = tmp_path / "x.csv"
    path.write_text(content)
    with pytest.raises(ValueError, match=message):
        bridge.process(BEFORE, str(path))
