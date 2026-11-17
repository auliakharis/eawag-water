import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Point

from water_core.columns import Column
from water_core.drinking_water import FeatureType
from water_core.schema import DrinkingWater, Record


def row(**overrides):
    r = {c.name: "undetermined" for c in DrinkingWater.columns("attributes")}
    r |= {
        "source": "x", "feature_id": "x:1", "feature_type": "spring", "layer": "access_point", "name": None,
        "observed": "2024-05", "raw": "{}",
        "country": "CH", "region": "CH-ZH", "lon": 8.0, "lat": 47.0, "kept": True, "included": True, "reason": None,
        "duplicate_of": None, "dup_rule": None, "evidence": None,
    }  # fmt: skip
    return gpd.GeoDataFrame([r | overrides], geometry=[Point(8, 47)], crs=4326)


def test_columns_are_ordered_by_group_and_subclasses_add_columns():
    names = [c.name for c in DrinkingWater.columns()]
    assert names[:6] == ["source", "feature_id", "name", "observed", "feature_type", "layer"]
    assert names.index("who_household") < names.index("country") and names[-1] == "geometry"
    assert {c.name for c in Record.columns()} < set(names)


def test_conform_accepts_valid_rows_and_codes():
    out = DrinkingWater.conform(row(who_abstraction="A.2/A.4;A.11", who_household="H.5", potable="conflicting"))
    assert out.who_abstraction[0] == "A.2/A.4;A.11" and out.potable[0] == "conflicting"


@pytest.mark.parametrize(
    "bad",
    [
        {"feature_type": "pond"},
        {"potable": "maybe"},
        {"who_source": "S.9"},
        {"who_source": "D.6"},
        {"feature_id": None},
        {"feature_id": "y:1"},  # not prefixed with its source
        {"layer": "infrastructure"},  # not the type's layer
        {"kept": False},  # included and not a duplicate
        {"observed": "17.05.2024"},
        {"feature_type": "undetermined"},  # types take no markers
    ],
)
def test_conform_rejects_values_outside_the_schema(bad):
    with pytest.raises(ValueError):
        DrinkingWater.conform(row(**bad))


def test_feature_types_carry_layer_and_who_codes():
    assert FeatureType.spring_box.source.who == ("S.3", "I.4") and FeatureType.spring_box.layer == "infrastructure"
    assert FeatureType.water_tower.who == ("D.6",) and FeatureType.water_tower.source is None
    assert FeatureType("reservoir") is FeatureType.reservoir


def test_multi_value_column_splits_codes():
    c = Column("str", "", values=["A.2", "A.4"], multi=True)
    c.__set_name__(None, "x")
    assert c.problems(pd.Series(["A.2/A.4"])) == [] and c.problems(pd.Series(["A.2;A.9"]))


def test_who_columns_drop_vague_codes():
    from water_core.who import Who, columns

    out = columns([Who.A, Who.A_2 | Who.A_4, Who.A_11, Who.S_4 | Who.S_5, Who.S_5, Who.A_1 | Who.A_2])
    assert (
        out["abstraction"] == "A.1/A.2;A.2/A.4;A.11" and out["source"] == "S.5" and out["treatment"] == "undetermined"
    )


def test_attributes_resolve_a_survey_record_like_any_source():
    from water_core.drinking_water import Availability, Source, attributes
    from water_core.who import Who

    # a WPdx-style borehole with an India Mark II hand pump, chlorinated, reported functional
    ft = FeatureType.water_well
    out = attributes(ft, [Source.borehole], [Who.A_4, Who.T_2_1], availability=Availability.functional,
                     evidence={"source": ["water_source=Borehole"]})  # fmt: skip
    assert (out["jmp_source"], out["jmp_class"], out["who_source"], out["who_intake"]) == (
        "borehole",
        "improved",
        "S.2",
        "I.6",
    )
    assert (out["who_abstraction"], out["who_treatment"], out["potable"]) == ("A.4", "T.2.1", "undetermined")
    assert out["evidence"] == "source: water_source=Borehole"
    assert DrinkingWater.conform(row(**out)).availability[0] == "functional"


def test_match_groups_join_point_sources_only():
    from water_core.drinking_water import MATCH_GROUP

    assert set(MATCH_GROUP) == set(FeatureType)
    assert {t for t, g in MATCH_GROUP.items() if g == "point_source"} == {
        "water_well", "water_point", "water_tap", "drinking_water_point", "spring", "other_with_drinking_water"}  # fmt: skip
    assert MATCH_GROUP["water_tower"] == "water_tower" and MATCH_GROUP["spring_box"] == "spring_box"
    assert len(set(MATCH_GROUP.values())) == len(FeatureType) - 5
