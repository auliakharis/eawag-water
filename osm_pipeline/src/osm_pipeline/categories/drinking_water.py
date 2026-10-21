"""Drinking water: direct access points and supply infrastructure.

Infrastructure follows Nirandjan et al. (2022). Semantics are checked against the OSM wiki pages of the tags used.

Confirmed decisions:
- 2026-10-13: keep all wells; reservoirs = landuse=reservoir or water=reservoir minus non-drinking content;
  features that merely offer drinking water (toilets, huts, ...) are their own type; access=private/no excludes
  access points only. Dedup: same type, contained in / overlapping an area, or within 5 m.
- 2026-10-17: storage tanks with content=water are their own type; man_made=water_tank is deprecated for
  storage_tank + content=water (wiki) and aliased accordingly.
- 2026-10-17: potability is graded, not required (see `potable`). Clear negatives exclude unless
  drinking_water=yes/treated: drinking_water=no/legal:no, drinking_water:legal=no ("No drinking water" sign),
  firefighting water (emergency=water_tank/fire_water_pond/suction_point), fountain=decorative ("not used for
  drinking water"), and, for tags defined as drinking water, usage only for livestock or irrigation.
  Emergency wells (emergency=drinking_water) are conditional, even when signed legal=no.
- 2026-10-20: attributes (potable, JMP source/class, WHO components, availability) are derived only from what the
  tags state; anything else is `undetermined` (rules and value lists in `jmp_who`). A type no longer implies
  drinking water: only tags whose wiki definition is drinking water do (DEFINES_POTABLE), so water towers, covered
  reservoirs and spring boxes are `undetermined` unless tagged.
- 2026-10-20: standard columns hold only standard values; `feature_type` is the shared object taxonomy of
  `water_core` (each type declares the source and WHO codes its definition implies). Merged: drinking fountains into
  drinking_water_point, storage tanks with content=water into storage_tank (potability is `potable`).
"""

from water_core import drinking_water as spec
from water_core.columns import Marker
from water_core.drinking_water import FeatureType as T
from water_core.drinking_water import Potable

from ..rules import Category, TypeRule
from ..schema import OsmDrinkingWater
from ..tags import Sel, Tags, sel
from . import jmp_who

POTABLE = {"yes", "treated"}
CONDITIONAL = {"conditional", "seasonal", "boil", "untreated"}
NOT_POTABLE = {"no", "legal:no"}
FIREFIGHTING = {"water_tank", "fire_water_pond", "suction_point"}  # emergency=*
NOT_FOR_PEOPLE = {"irrigation", "livestock"}  # usage=*
DRINKING_FOUNTAINS = {
    "drinking", "bubbler", "bottle_refill", "nasone", "toret", "roman_wolf", "sebilj", "viktorija_zdenac", "wallace",
}  # fmt: skip
# Tags whose OSM wiki definition is drinking water
DEFINES_POTABLE = [
    sel("amenity", "drinking_water"), sel("man_made", "drinking_fountain"), sel("fountain", *DRINKING_FOUNTAINS),
    sel("amenity", "water_point"), sel("man_made", "water_works"), sel("content", "drinking_water"),
]  # fmt: skip
INACTIVE = {
    "disused": {"yes"},
    "abandoned": {"yes"},
    "ruins": {"yes"},
    "dry": {"yes"},
    "operational_status": {
        "broken", "closed", "out_of_order", "out_of_service", "non-operational", "non_operational", "down",
    },
    "condition": {"out of order", "not_working"},
    "status": {"inactive"},
}  # fmt: skip
NOT_DRINKING_CONTENT = {
    "reservoir_type": {
        "sewage", "wastewater", "waste_water", "tailings", "slurry", "secondary_clarifier",
        "digestion_tower", "evaporator", "manure", "silage", "cooling", "cooling water",
    },
    "content": {"sewage", "wastewater", "slurry", "manure", "biomass", "gas", "fertilizer", "drain"},
    "water": {"wastewater"},
}  # fmt: skip
NOT_PUBLIC = {"private", "no"}


def _first_hit(tags: Tags, table: dict[str, set[str]]) -> str | None:
    return next((f"{k}={tags[k]}" for k, vals in table.items() if tags.get(k) in vals), None)


def _tagged_potable(tags: Tags) -> bool:
    return tags.get("drinking_water") in POTABLE


def _usage(tags: Tags) -> set[str]:
    return {u.strip() for u in tags.get("usage", "").split(";") if u.strip()}


def defining_tags(tags: Tags) -> list[str]:
    return [str(s) for s in DEFINES_POTABLE if s(tags)]


def inactive(tags: Tags, ft: TypeRule) -> str | None:
    hit = _first_hit(tags, INACTIVE)
    return hit and f"inactive:{hit}"


def animals_only(tags: Tags, ft: TypeRule) -> str | None:
    if (
        sel("amenity", "watering_place")(tags)
        or "trough" in (tags.get("fountain"), tags.get("drinking_water"))
        or (_usage(tags) == {"livestock"} and defining_tags(tags))
    ):
        return "animals_only"


def not_drinking_content(tags: Tags, ft: TypeRule) -> str | None:
    hit = _first_hit(tags, NOT_DRINKING_CONTENT)
    return hit and f"content:{hit}"


def not_potable(tags: Tags, ft: TypeRule) -> str | None:
    if (dw := tags.get("drinking_water")) in NOT_POTABLE:
        return f"drinking_water={dw}"


def firefighting(tags: Tags, ft: TypeRule) -> str | None:
    if (e := tags.get("emergency")) in FIREFIGHTING and not _tagged_potable(tags):
        return f"emergency={e}"


def signed_not_drinking(tags: Tags, ft: TypeRule) -> str | None:
    emergency_well = tags.get("emergency") == "drinking_water"
    if tags.get("drinking_water:legal") == "no" and not (_tagged_potable(tags) or emergency_well):
        return "drinking_water:legal=no"


def irrigation_only(tags: Tags, ft: TypeRule) -> str | None:
    usage = _usage(tags)
    if usage and usage <= NOT_FOR_PEOPLE and defining_tags(tags) and not _tagged_potable(tags):
        return f"usage={tags['usage']}"


def decorative_fountain(tags: Tags, ft: TypeRule) -> str | None:
    if tags.get("fountain") == "decorative" and not _tagged_potable(tags):
        return "fountain=decorative"


def not_public(tags: Tags, ft: TypeRule) -> str | None:
    if ft.layer == "access_point" and tags.get("access") in NOT_PUBLIC:
        return f"access={tags['access']}"


NOT_DRINKING = (animals_only, not_potable, firefighting, signed_not_drinking, irrigation_only, decorative_fountain)


def potable(tags: Tags, ft: TypeRule) -> tuple[Potable | Marker, list[str]]:
    """Potability with the tags that state it."""
    if hit := next((r for rule in NOT_DRINKING if (r := rule(tags, ft))), None):
        return Potable.no, [hit]
    dw, legal = tags.get("drinking_water"), tags.get("drinking_water:legal")
    stated = [f"{k}={tags[k]}" for k in ("drinking_water", "drinking_water:legal", "emergency") if k in tags]
    if dw in POTABLE:
        return (Potable.conditional if legal == "no" else Potable.yes), stated
    if dw in CONDITIONAL or tags.get("emergency") == "drinking_water":
        return Potable.conditional, stated
    if legal == "yes":
        return Potable.yes, stated
    if dw is None and (defining := defining_tags(tags)):
        return Potable.yes, defining
    return Marker.undetermined, []


CATEGORY = Category(
    name=spec.NAME,
    table=OsmDrinkingWater,
    feature_types=[
        # access points, most specific first
        TypeRule(T.drinking_water_point, (sel("amenity", "drinking_water"), sel("man_made", "drinking_fountain"))),
        TypeRule(T.drinking_water_point, (sel("amenity", "fountain"),), sel("fountain", *DRINKING_FOUNTAINS)),
        TypeRule(T.water_point, (sel("amenity", "water_point"), sel("waterway", "water_point"))),
        TypeRule(T.water_tap, (sel("man_made", "water_tap"),)),
        TypeRule(T.fountain, (sel("amenity", "fountain"),)),
        TypeRule(T.spring, (sel("natural", "spring"),)),
        TypeRule(T.water_well, (sel("man_made", "water_well"),)),
        # infrastructure
        TypeRule(T.water_works, (sel("man_made", "water_works"),)),
        TypeRule(T.water_tower, (sel("man_made", "water_tower"),)),
        TypeRule(T.reservoir_covered, (sel("man_made", "reservoir_covered"),)),
        TypeRule(T.spring_box, (sel("man_made", "spring_box"),)),
        TypeRule(T.storage_tank, (sel("man_made", "storage_tank"),), sel("content", "drinking_water", "water")),
        TypeRule(T.reservoir, (sel("landuse", "reservoir"), sel("water", "reservoir"))),
        # anything else that states drinking water (toilets, huts, shelters, camp sites, ...)
        TypeRule(T.other_with_drinking_water, (Sel("drinking_water"),)),
    ],
    exclusions=[
        inactive, animals_only, not_drinking_content, not_potable, firefighting, signed_not_drinking,
        irrigation_only, decorative_fountain, not_public,
    ],
    derive=lambda tags, ft, hit: jmp_who.derive(tags, ft, hit, potable(tags, ft)),
    dedup=spec.DEDUP,
    keys=[
        "name", "operator", "drinking_water", "drinking_water:legal", "access", "fee", "seasonal",
        "fountain", "bottle", "pump", "reservoir_type", "content", "amenity", "man_made",
    ],
)  # fmt: skip
