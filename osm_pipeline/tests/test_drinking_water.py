"""Edge cases for the drinking-water rules: one row per decision, so changing a rule shows up here."""

import pytest

from osm_pipeline.categories.drinking_water import CATEGORY

CASES = [
    # tags, expected feature_type, expected included, expected reason
    ({"amenity": "drinking_water"}, "drinking_water_point", True, None),
    ({"amenity": "trinking water"}, "drinking_water_point", True, None),  # value typo
    ({"man_made": "drinking_fountain"}, "drinking_water_point", True, None),  # legacy tag
    ({"amenity": "drinking_water", "drinking_water": "no"}, "drinking_water_point", False, "drinking_water=no"),
    ({"amenity": "fountain", "fountain": "Bubbler"}, "drinking_water_point", True, None),  # case
    ({"amenity": "fountain", "fountain": "drinking_fountain"}, "drinking_water_point", True, None),  # value alias
    ({"amenity": "fountain"}, "fountain", True, None),  # potable=unknown (2026-10-17: graded, not required)
    ({"amenity": "fountain", "fountain": "decorative"}, "fountain", False, "fountain=decorative"),
    ({"amenity": "fountain", "fountain": "decorative", "drinking_water": "yes"}, "fountain", True, None),
    ({"amenity": "fountain", "drinking_water": "yes"}, "fountain", True, None),
    ({"amenity": "fountain", "fountain": "decorative", "drinking_water": "no"}, "fountain", False, "drinking_water=no"),
    ({"man_made": "water_tap"}, "water_tap", True, None),
    ({"amenity": "water_tap", "drinking_water": "yes"}, "water_tap", True, None),  # wrong key
    ({"man_made": "water_tap", "drinking_water": "yes", "access": "private"}, "water_tap", False, "access=private"),
    ({"natural": "spring", "drinking_water": "yes"}, "spring", True, None),
    ({"natural": "spring", "drinking_water": "conditional"}, "spring", True, None),
    ({"natural": "spring", "drinking_water": "legal:no"}, "spring", False, "drinking_water=legal:no"),
    ({"natural": "spring", "drinking_water": "yes", "amenity": "watering_place"}, "spring", False, "animals_only"),
    ({"amenity": "fountain", "fountain": "trough", "drinking_water": "yes"}, "fountain", False, "animals_only"),
    ({"man_made": "water_well"}, "water_well", True, None),  # Nirandjan et al.: all wells
    ({"man_made": "water_well", "disused": "yes"}, "water_well", False, "inactive:disused=yes"),
    (
        {"man_made": "water_well", "operational_status": "broken"},
        "water_well",
        False,
        "inactive:operational_status=broken",
    ),
    ({"disused:amenity": "drinking_water"}, "drinking_water_point", False, "lifecycle:disused"),
    ({"building": "yes", "disused:man_made": "water_tower"}, "water_tower", False, "lifecycle:disused"),
    ({"man_made": "water_tower", "drinking_water": "yes"}, "water_tower", True, None),  # not "other"
    ({"man_made": "reservoir_coveredq"}, "reservoir_covered", True, None),
    ({"man_made": "reservoir_covered", "content": "slurry"}, "reservoir_covered", False, "content:content=slurry"),
    ({"landuse": "reservoir", "reservoir_type": "sewage"}, "reservoir", False, "content:reservoir_type=sewage"),
    ({"natural": "water", "water": "reservoir"}, "reservoir", True, None),
    ({"natural": "water", "water": "wastewater"}, None, False, "unmatched"),
    ({"man_made": "storage_tank", "content": "drinking_water"}, "storage_tank", True, None),
    ({"man_made": "storage_tank", "content": "oil"}, None, False, "unmatched"),
    ({"man_made": "storage_tank", "content": "water"}, "storage_tank", True, None),  # merged 2026-10-20
    ({"man_made": "water_tank"}, "storage_tank", True, None),  # deprecated: storage_tank + content=water
    ({"man_made": "water_tank", "content": "drinking_water"}, "storage_tank", True, None),  # implied only if unset
    ({"man_made": "water_tank", "amenity": "water_point"}, "water_point", True, None),  # access point first
    ({"amenity": "waterpoint"}, "water_point", True, None),  # value typo
    ({"man_made": "reservoir_covered", "emergency": "water_tank"}, "reservoir_covered", False, "emergency=water_tank"),
    ({"landuse": "reservoir", "emergency": "fire_water_pond"}, "reservoir", False, "emergency=fire_water_pond"),
    (
        {"man_made": "storage_tank", "content": "water", "emergency": "water_tank", "drinking_water": "yes"},
        "storage_tank",
        True,
        None,
    ),
    ({"amenity": "fountain", "drinking_water:legal": "no"}, "fountain", False, "drinking_water:legal=no"),
    ({"amenity": "fountain", "drinking_water:legal": "no", "drinking_water": "yes"}, "fountain", True, None),
    ({"man_made": "water_well", "emergency": "drinking_water", "drinking_water:legal": "no"}, "water_well", True, None),
    ({"amenity": "drinking_water", "usage": "livestock"}, "drinking_water_point", False, "animals_only"),
    (
        {"amenity": "drinking_water", "usage": "irrigation; livestock"},
        "drinking_water_point",
        False,
        "usage=irrigation; livestock",
    ),
    ({"amenity": "drinking_water", "usage": "drinking; livestock"}, "drinking_water_point", True, None),
    ({"man_made": "water_well", "usage": "irrigation"}, "water_well", True, None),  # only types implying drinking water
    ({"man_made": "well"}, "water_well", True, None),  # same-key alias (was never applied before 2026-10-17)
    ({"man_made": "water threadment"}, "water_works", True, None),
    ({"amenity": "toilets", "drinking_water": "yes"}, "other_with_drinking_water", True, None),
    ({"amenity": "toilets", "drinking_water": "no"}, "other_with_drinking_water", False, "drinking_water=no"),
    ({"amenity": "bench;drinking_water"}, "drinking_water_point", True, None),  # multi-value
]


@pytest.mark.parametrize(("tags", "feature_type", "included", "reason"), CASES)
def test_classify(tags, feature_type, included, reason):
    r = CATEGORY.classify(tags) or {"feature_type": None, "included": False, "reason": "unmatched"}
    assert (r["feature_type"], r["included"], r["reason"]) == (feature_type, included, reason)


POTABLE_CASES = [
    ({"amenity": "drinking_water"}, "yes"),  # by the tag's definition
    ({"amenity": "drinking_water", "drinking_water": "yes"}, "yes"),
    ({"man_made": "water_tower"}, "undetermined"),  # 2026-10-20: a type no longer implies drinking water
    ({"man_made": "water_works"}, "yes"),
    ({"man_made": "water_well"}, "undetermined"),
    ({"amenity": "fountain"}, "undetermined"),
    ({"natural": "spring", "drinking_water": "boil"}, "conditional"),
    ({"natural": "spring", "drinking_water": "maybe"}, "undetermined"),
    ({"man_made": "water_tap", "drinking_water": "no"}, "no"),
    ({"man_made": "storage_tank", "content": "water"}, "undetermined"),
    ({"man_made": "storage_tank", "content": "drinking_water"}, "yes"),
    ({"man_made": "reservoir_covered", "emergency": "water_tank"}, "no"),
    ({"man_made": "water_well", "emergency": "drinking_water", "drinking_water:legal": "no"}, "conditional"),
    ({"amenity": "fountain", "drinking_water:legal": "no", "drinking_water": "yes"}, "conditional"),
    ({"amenity": "fountain", "drinking_water:legal": "yes"}, "yes"),
    ({"amenity": "drinking_water", "drinking_water:legal": "yes"}, "yes"),
    ({"amenity": "drinking_water", "usage": "livestock"}, "no"),
    ({"amenity": "fountain", "fountain": "decorative"}, "no"),
]


@pytest.mark.parametrize(("tags", "grade"), POTABLE_CASES)
def test_potable(tags, grade):
    assert CATEGORY.classify(tags)["potable"] == grade


ATTRIBUTE_CASES = [
    # tags, expected subset of the derived attributes (unknown stays undetermined: no type defaults)
    ({"amenity": "drinking_water"}, {"jmp_source": "undetermined", "jmp_class": "undetermined"}),
    ({"natural": "spring", "drinking_water": "yes"}, {"jmp_source": "undetermined", "who_source": "S.3"}),
    ({"man_made": "water_well"}, {"jmp_source": "undetermined", "jmp_class": "undetermined", "who_source": "S.2"}),
    ({"natural": "spring", "man_made": "spring_box"}, {"jmp_source": "protected_spring", "who_intake": "I.4"}),
    ({"man_made": "reservoir_covered", "natural": "water"}, {"who_source": "undetermined", "who_distribution": "D.6"}),
    ({"natural": "spring", "man_made": "water_well"}, {"who_source": "undetermined"}),  # spring vs well: conflicting
    ({"amenity": "water_point", "water_source": "tank"}, {"jmp_source": "undetermined", "who_distribution": "D.6"}),
    ({"man_made": "water_well", "pump": "manual"}, {"jmp_class": "undetermined", "who_abstraction": "A.11"}),  # no pump => protected
    ({"man_made": "water_well", "pump": "manual", "pump:type": "india_mk_ii_iii"}, {"who_abstraction": "A.4;A.11"}),
    ({"man_made": "water_tap", "drinking_water": "yes"}, {"jmp_source": "public_tap", "jmp_class": "improved",
                                                         "who_distribution": "D.4/D.5"}),
    ({"amenity": "water_point", "man_made": "borehole", "water_source": "groundwater"},
     {"jmp_source": "borehole", "jmp_class": "improved", "who_source": "S.2", "who_intake": "I.6"}),  # general + specific
    ({"amenity": "drinking_water", "man_made": "unprotected_well"}, {"jmp_class": "unimproved"}),
    ({"amenity": "water_point", "natural": "water", "water": "stream"}, {"jmp_class": "surface_water",
                                                                         "who_source": "S.4"}),
    ({"amenity": "water_point", "man_made": "protected_spring", "water": "pond"},
     {"jmp_source": "conflicting", "jmp_class": "undetermined"}),  # contradiction
    ({"amenity": "water_point", "water_source": "borehole;tap"},
     {"jmp_source": "conflicting", "jmp_class": "improved"}),  # contradicting sources, one class (2026-10-21)
    ({"amenity": "water_point", "water_source": "unprotected_spring;unprotected_well"},
     {"jmp_source": "conflicting", "jmp_class": "unimproved", "who_source": "undetermined"}),
    ({"man_made": "water_tap", "water_source": "water_tank"}, {"jmp_source": "conflicting"}),
    ({"man_made": "water_tower"}, {"jmp_class": "not_applicable", "who_distribution": "D.6"}),
    ({"man_made": "storage_tank", "content": "water"}, {"who_distribution": "D.6"}),
    ({"man_made": "water_works"}, {"who_treatment": "undetermined"}),  # wiki: treatment not stated
    ({"amenity": "water_point", "pump:status": "ok", "seasonal": "wet_season"}, {"availability": "seasonal"}),
    ({"amenity": "water_point", "pump:status": "ok", "operational_status": "broken"}, {"availability": "undetermined"}),
    ({"amenity": "fountain"}, {"evidence": None}),
    ({"amenity": "water_point", "man_made": "borehole", "pump": "manual"},
     {"evidence": "potable: amenity=water_point; source: man_made=borehole; who: pump=manual"}),
]  # fmt: skip


@pytest.mark.parametrize(("tags", "expected"), ATTRIBUTE_CASES)
def test_attributes(tags, expected):
    attrs = CATEGORY.classify(tags)
    assert {k: attrs[k] for k in expected} == expected


def test_tag_aliases_change_the_key():
    from osm_pipeline.tags import TAG_ALIASES

    assert all(k != k2 for (k, _), (k2, _) in TAG_ALIASES.items()), "same-key respellings go in VALUE_ALIASES"


def test_selectors_cover_aliases_and_lifecycle():
    sels = CATEGORY.selectors()
    assert any(s.key == "amenity" and "trinking water" in s.values for s in sels if s.values)
    assert any(s.key == "disused:amenity" for s in sels)
    assert any(s.key == "man_made" and "water_tank" in s.values for s in sels if s.values)


def test_feature_types_follow_the_shared_types():
    from water_core.drinking_water import FeatureType

    assert {r.type for r in CATEGORY.feature_types} == set(FeatureType)
