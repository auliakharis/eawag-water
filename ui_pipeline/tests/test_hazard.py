"""ThinkHazard! levels: matching our regions to GAUL provinces, country fallback, population and point fields."""

import numpy as np
import pandas as pd

from ui_pipeline import hazard


def test_names_match_exactly_fuzzily_by_iso_name_and_parent_but_not_across_compass_points():
    adm1 = pd.DataFrame({"ADM1_CODE": [1, 2, 3, 4, 5], "country": ["CF", "BW", "EG", "MW", "BW"],
                         "ADM1_NAME": ["Nana-Gribizi", "North East", "Al Qahirah", "Southern Region", "Central"]})  # fmt: skip
    regions = pd.DataFrame({"iso": ["CF-KB", "BW-NW", "EG-C", "MW-BL", "BW-CE"],
                            "name": ["Nana-Grébizi", "North-West District", "محافظة القاهرة", "Blantyre", "Central District"],
                            "country": ["CF", "BW", "EG", "MW", "BW"]})  # fmt: skip
    m = hazard.match(regions, adm1)
    assert m.loc["CF-KB"].tolist() == ["fuzzy", 1]  # accents and one letter apart
    assert m.loc["BW-NW", "how"] == "none"  # north-west is not north-east
    assert m.loc["EG-C"].tolist() == ["exact", 3]  # Arabic OSM name: the ISO 3166-2 name (Al Qāhirah)
    assert m.loc["MW-BL"].tolist() == ["parent_exact", 4]  # a district inside its ISO parent region
    assert m.loc["BW-CE"].tolist() == ["exact", 5]  # "District" dropped


def test_fixes_the_tables_encoding():
    assert hazard._fix("Mamb├®r├®") == "Mambéré" and hazard._fix("Kémo") == "Kémo"


def test_fields_add_up_to_the_population_and_count_access_points_only():
    lv = pd.DataFrame({h: ["hig", "low", "nd"] for h in hazard.HAZARDS} | {"fallback": [False, True, True]})
    pop, region = np.array([10.0, 20.0, 30.0, 5.0]), np.array([0, 1, 2, 0])
    f = hazard.pop_fields(pop, region, lv)
    for h in hazard.HAZARDS:
        np.testing.assert_allclose(sum(f[f"pop_hz_{h}_{k}"] for k in hazard.LEVELS), pop)
    assert f["pop_hz_fl_hig"].sum() == 15 and f["pop_hz_fallback"].sum() == 50
    pts = pd.DataFrame({"layer": ["access_point", "infrastructure", "access_point"]})
    n = hazard.point_counts(pts, np.array([0, 0, 1]), lv)
    assert n.n_hz_fl_hig.tolist() == [1.0, 0.0, 0.0] and n.n_hz_fl_med.sum() == 0


def test_without_the_table_every_region_has_no_data(tmp_path):
    regions = pd.DataFrame({"iso": ["XX-A"], "name": ["A"], "country": ["XX"]})
    lv, info = hazard.levels(tmp_path / "missing.xlsx", regions)
    assert (lv[list(hazard.HAZARDS)] == "nd").all().all() and lv.fallback.all() and info["file"] is None
