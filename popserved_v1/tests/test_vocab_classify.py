import numpy as np
import pandas as pd
import pytest

from popserved import classify, vocab


def test_reference_files_are_consistent():
    assert vocab.validate() == []


@pytest.mark.parametrize("label,expected", [
    ("Piped into dwelling", "piped_into_dwelling"),
    ("piped to neighbor", "piped_to_neighbour"),
    ("Tube well or borehole", "borehole_tubewell"),
    ("unprotected dug well", "unprotected_dug_well"),
    ("Protected springs", "protected_spring"),
    ("River/dam/lake/ponds/stream/canal/irrigation channel", "surface_water"),
    ("Poço não protegido", "unprotected_dug_well"),
    ("Água da chuva", "rainwater_collection"),
    ("tanker truck", "tanker_truck"),
    ("sachet water", "sachet_water"),
    ("tap outside the house in the compound", "piped_to_yard_plot"),
])
def test_match_water_labels(label, expected):
    assert vocab.match_label(label, use_crosswalk=False)[0] == expected


@pytest.mark.parametrize("label,expected", [
    ("Flush to piped sewer system", "flush_to_sewer"),
    ("flushed to pit latrine", "flush_to_pit"),
    ("Ventilated improved pit latrine (VIP)", "vip_latrine"),
    ("pit latrine without slab/open pit", "pit_latrine_without_slab"),
    ("No facility/bush/field", "no_facility"),
])
def test_match_sanitation_labels(label, expected):
    assert vocab.match_label(label, "sanitation", use_crosswalk=False)[0] == expected


def test_core_question_codes():
    codes = vocab.cq_codes("water")
    assert codes[11] == "piped_into_dwelling" and codes[91] == "surface_water" and codes[81] == "bottled_water"
    assert vocab.cq_codes("sanitation")[23] == "pit_latrine_without_slab"


def test_classify_water_ladder():
    hh = pd.DataFrame({
        "source": classify.harmonise_codes(pd.Series([11, 14, 14, 32, 91, 81, 21])),
        "secondary_source": [None, None, None, None, None, "piped_into_dwelling", None],
        "W3": [np.nan, np.nan, np.nan, 3, np.nan, np.nan, 2],
        "W4": [np.nan, 20, 45, 60, 30, np.nan, np.nan],
        "W5": [2, 2, 2, 2, 2, 2, 1],
        "W6": [0, np.nan, np.nan, np.nan, np.nan, 0, 0],
    })
    out = classify.classify_water(hh)
    assert out["rung"].tolist() == ["safely_managed", "basic", "limited", "unimproved", "surface_water",
                                    "safely_managed", "basic"]
    assert out.loc[6, "on_premises"] == 1 and out.loc[6, "available"] == 0


def test_survey_data_points_population_weighted():
    hh = pd.DataFrame({"source": ["piped_into_dwelling", "surface_water"], "W5": [2, 2], "W6": [0, np.nan],
                       "weight": [1.0, 1.0], "members": [2, 6], "area": ["u", "u"]})
    pts = classify.survey_data_points(classify.classify_water(hh), "TEST_2024", 2024)
    v = pts.set_index(["area", "var"])["value"]
    assert v[("u", "imp")] == pytest.approx(25.0)   # 2 of 8 people
    assert v[("u", "ns")] == pytest.approx(75.0)


def test_classify_sanitation_and_hygiene():
    s = pd.DataFrame({"facility": ["flush_to_septic_tank", "pit_latrine_with_slab", "bucket", "no_facility"],
                      "S2": [2, 1, 2, np.nan], "S4": [2, np.nan, np.nan, np.nan]})
    out = classify.classify_sanitation(s)
    assert out["rung"].tolist() == ["basic", "limited", "unimproved", "open_defecation"]
    assert out.loc[0, "sm_pathway"] == "in_situ"
    h = classify.classify_hygiene(pd.DataFrame({"H1": [1, 3, 4, 5], "H2": [1, 1, np.nan, np.nan], "H3": [1, 2, np.nan, np.nan]}))
    assert [r if isinstance(r, str) else None for r in h["rung"]] == ["basic", "limited", "no_facility", None]
