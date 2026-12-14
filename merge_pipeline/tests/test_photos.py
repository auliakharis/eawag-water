"""Photo checks fill the open attributes of the kept record they show, never what a record states."""

import pandas as pd
from test_merge import merge

from merge_pipeline import photos
from merge_pipeline.schema import Merged


def checks(*rows):
    """rows: (mwater feature_id, class, probability[, ok])"""
    rows = [(*r, True)[:4] for r in rows]
    df = pd.DataFrame(rows, columns=["photo_id", "shows", "shows_conf", "ok"])
    return df.assign(photo_ok=df.ok, legit=df.ok)


def run(rows, photo_rows, edit=None):
    merged, _ = merge(rows)
    merged = merged.reset_index()
    if edit:
        edit(merged)
    return Merged.conform(photos.apply(merged, checks(*photo_rows), 0.8)).set_index("feature_id")


def test_merged_photo_fills_the_representative():
    # a WPdx water point merged with an mWater record photographed as a public tap
    r = run(
        [("wpdx:1", "water_point", 0), ("mwater:a", "water_point", 3)], [("mwater:a", "tap / standpipe (public)", 0.97)]
    )
    w = r.loc["wpdx:1"]
    assert (w.feature_type, w.jmp_source, w.jmp_class) == ("water_tap", "public_tap", "improved")
    assert w.who_distribution == "D.4/D.5"  # what water_core gives a stated public tap
    assert (
        w.photo_check == "verified"
        and w.photo_id == "mwater:a"
        and w.photo_refined == "feature_type;jmp_source;jmp_class;who_distribution"
    )
    assert "photo: tap / standpipe (public) (97 %, mwater:a)" in w.evidence
    m = r.loc["mwater:a"]  # the duplicate keeps its own attributes and has no photo columns
    assert m.feature_type == "water_point" and m.jmp_class == "undetermined" and pd.isna(m.photo_check)


def test_hand_pump_gives_improved_and_the_hand_pump_class():
    r = run([("mwater:a", "water_point", 0)], [("mwater:a", "handpump", 0.9)])
    a = r.loc["mwater:a"]
    assert (a.feature_type, a.jmp_source, a.jmp_class) == ("water_well", "conflicting", "improved")
    assert a.who_abstraction == "A.11" and "who_abstraction" in a.photo_refined


def test_stated_values_are_kept():
    def stated(m):  # the record states piped water: improved
        m.loc[m.feature_id == "mwater:a", ["jmp_source", "jmp_class"]] = ["piped", "improved"]

    r = run([("mwater:a", "water_point", 0)], [("mwater:a", "protected dug well", 0.99)], stated)
    a = r.loc["mwater:a"]  # a dug well contradicts piped: neither type nor class change
    assert (a.feature_type, a.jmp_source, a.jmp_class) == ("water_point", "piped", "improved")
    assert pd.isna(a.photo_refined) and a.photo_shows == "protected dug well"
    r = run([("mwater:a", "water_point", 0)], [("mwater:a", "tap / standpipe (public)", 0.99)], stated)
    assert r.loc["mwater:a"].feature_type == "water_tap"  # a public tap refines piped


def test_unusable_photos_fill_nothing():
    r = run([("mwater:a", "water_point", 0), ("mwater:b", "water_point", 100), ("mwater:c", "water_tower", 200),
             ("mwater:d", "water_point", 300)],
            [("mwater:a", "tap / standpipe (public)", 0.6), ("mwater:b", "tap / standpipe (public)", 0.99, False),
             ("mwater:c", "tap / standpipe (public)", 0.99), ("mwater:d", "kiosk", 0.99)])  # fmt: skip
    assert r.photo_refined.isna().all() and (r.jmp_class == "undetermined").all()
    assert r.photo_check.to_dict() == {
        "mwater:a": "verified",
        "mwater:b": "flagged",
        "mwater:c": "verified",
        "mwater:d": "verified",
    }
