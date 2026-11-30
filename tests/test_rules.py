import re
from pathlib import Path
import pytest
from dga import rules
from dga.index import load_chunks

CH = {c.id: c for c in load_chunks(Path(__file__).resolve().parent.parent / "data" / "chunks.jsonl")}


def test_sources_exist():
    for s in ["K:Table 1.1", "K:Diagram 3.1", "K:3.2", "M1:Table 1.1", "M1:Table 2.1", "M1:2.22"]:
        assert s in CH, s


def test_stair_limits_match_document():
    t = CH["K:Table 1.1"].text
    assert re.search(r"Private stair.*150\s+220\s+220\s+300", t)
    assert re.search(r"Utility stair\s+150\s+190\s+250\s+400", t)
    assert re.search(r"General access\s+150\s+170\s+250\s+400", t)
    assert "42°" in t and "550mm and 700mm" in t.replace("\n", " ")


def test_guarding_heights_match_document():
    t = " ".join(CH["K:Diagram 3.1"].text.split())
    assert "Single family dwellings" in t and "900mm for all" in t and "1100mm" in t and "800mm" in t


def test_door_table_matches_document():
    for tid in ("M1:Table 1.1", "M1:Table 2.1"):
        t = " ".join(CH[tid].text.split())
        for d, c in [(750, 1200), (775, 1050), (800, 900)]:
            assert f"{d} {c} (when approach is not head" in t, (tid, d, c)
        assert "750 or wider 900 (when approached head on)" in t


@pytest.mark.parametrize("rise,going,ok", [(200, 250, True), (225, 230, False), (220, 220, False), (170, 250, True)])
def test_private_stair(rise, going, ok):
    # 220/220 passes rise and going but the pitch is 45 deg (> 42)
    assert rules.check_stair("private", rise, going)["compliant"] is ok


@pytest.mark.parametrize("door,corr,appr,ok", [
    (775, 1000, "not head-on", False), (775, 1050, "not head-on", True), (800, 900, "not head-on", True),
    (760, 1100, "not head-on", False), (750, 900, "head-on", True), (740, 1500, "head-on", False),
])
def test_door(door, corr, appr, ok):
    assert rules.check_door("M4(1)", door, corr, appr)["compliant"] is ok


def test_guarding():
    assert rules.check_guarding("dwelling_balcony_roof_edge", 1000)["compliant"] is False
    assert rules.check_guarding("dwelling_stair_landing", 900)["compliant"] is True


def test_bad_input():
    with pytest.raises(ValueError):
        rules.check_stair("ladder", 200, 250)
    with pytest.raises(ValueError):
        rules.check_door("M4(1)", "wide", 900, "head-on")
