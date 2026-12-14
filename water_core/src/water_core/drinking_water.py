"""Drinking-water vocabularies shared by all sources: feature types, stated sources, the standards they map to (JMP 2017
service ladder, WHO system template), and the duplicate rules within and across sources. The table built from them: `schema.DrinkingWater`.

The rule: standard columns (`jmp_*`, `who_*`) hold only standard values or a `Marker`. `feature_type` is our own
object taxonomy, since neither standard classifies objects. Standard values come from two places, resolved here for
every source:

- the record's statements about its source and the source its feature type defines (`Source`): the most specific
  one gives JMP and WHO values, contradicting ones only the JMP class they share (2026-10-21);
- the WHO codes its feature type is by definition (a water tower is D.6), and codes the record states directly.

A source pipeline maps its records' fields to these statements; `attributes` turns them into the attribute columns,
so every source resolves them the same way.
"""

from collections.abc import Iterable
from enum import StrEnum, auto

from .columns import Marker
from .dedup import Contained, Near, Overlap
from .who import Code, Who, columns

NAME = "drinking_water"
DEDUP = [Contained(), Overlap(0.5), Near(5)]  # same feature_type: contained in / overlapping an area, or within 5 m


class Layer(StrEnum):
    access_point = auto()
    infrastructure = auto()


class JmpClass(StrEnum):
    improved = auto()
    unimproved = auto()
    surface_water = auto()


class Source(StrEnum):
    """Where the water comes from, as stated: a JMP source category (with its class) or a statement that leaves the
    class open (well, dug well, spring, tank); `who`: the template codes it implies."""

    def __new__(cls, value: str, jmp: JmpClass | None, who: tuple[Code, ...]):
        obj = str.__new__(cls, value)
        obj._value_, obj.jmp, obj.who = value, jmp, who
        return obj

    piped = auto(), JmpClass.improved, (Who.D_4 | Who.D_5,)
    public_tap = auto(), JmpClass.improved, (Who.D_4 | Who.D_5,)  # JMP "public tap/standpipe"
    borehole = auto(), JmpClass.improved, (Who.S_2, Who.I_6)  # JMP "tubewell/borehole"
    protected_well = auto(), JmpClass.improved, (Who.S_2, Who.I_5)  # JMP "protected dug well"
    protected_spring = auto(), JmpClass.improved, (Who.S_3, Who.I_4)
    rainwater = auto(), JmpClass.improved, (Who.S_1,)
    delivered = auto(), JmpClass.improved, (Who.D_2,)  # JMP "tanker truck, cart with small tank"
    packaged = auto(), JmpClass.improved, ()  # JMP "packaged water" (bottles, sachets)
    unprotected_well = auto(), JmpClass.unimproved, (Who.S_2,)  # JMP "unprotected dug well"
    unprotected_spring = auto(), JmpClass.unimproved, (Who.S_3,)
    surface_water = auto(), JmpClass.surface_water, (Who.S_4 | Who.S_5,)
    well = auto(), None, (Who.S_2,)
    dug_well = auto(), None, (Who.S_2,)
    spring = auto(), None, (Who.S_3,)
    tank = auto(), None, (Who.D_6,)
    sand_dam = auto(), None, (Who.I_3,)  # sand / sub-surface dam (WPdx), not a JMP category


REFINED_BY = {  # a general statement yields to these more specific ones
    Source.well: {Source.borehole, Source.protected_well, Source.unprotected_well, Source.dug_well},
    Source.dug_well: {Source.protected_well, Source.unprotected_well},
    Source.spring: {Source.protected_spring, Source.unprotected_spring},
    Source.piped: {Source.public_tap},
}

JmpSource = StrEnum("JmpSource", [s.name for s in Source if s.jmp])  # jmp_source values


class FeatureType(StrEnum):
    """What the object is: its layer, the source its definition states, and the WHO codes it is by definition."""

    _ignore_ = ["A", "I"]  # shorthands for the layers, not members
    A, I = Layer.access_point, Layer.infrastructure  # noqa: E741

    def __new__(cls, value: str, layer: Layer, description: str, source: Source | None, who: tuple[Code, ...]):
        obj = str.__new__(cls, value)
        obj._value_, obj.layer, obj.description, obj.source, obj.who = value, layer, description, source, who
        return obj

    drinking_water_point = auto(), A, "public place to get drinking water (tap, bubbler, fountain)", None, ()
    water_point = auto(), A, "place to get larger amounts of drinking water, e.g. to fill tanks", None, ()
    water_tap = auto(), A, "publicly accessible tap", Source.public_tap, ()
    fountain = auto(), A, "fountain, use not stated", None, ()
    spring = auto(), A, "place where groundwater emerges", Source.spring, ()
    water_well = auto(), A, "structure to obtain groundwater", Source.well, ()
    other_with_drinking_water = auto(), A, "other facility stating drinking water", None, ()
    water_works = auto(), I, "facility feeding a supply network (treatment not implied)", None, ()
    water_tower = auto(), I, "elevated storage of a distribution system", None, (Who.D_6,)
    reservoir_covered = auto(), I, "covered storage reservoir", None, (Who.D_6,)
    spring_box = auto(), I, "structure protecting a spring", Source.protected_spring, ()
    storage_tank = auto(), I, "tank holding water", None, (Who.D_6,)
    reservoir = auto(), I, "open water reservoir", None, (Who.S_5,)


# cross-source matching: the types one point water source gets in different datasets (a WPdx well is an OSM
# water_point); every other type is its own group
POINT_SOURCE = (FeatureType.water_well, FeatureType.water_point, FeatureType.water_tap,
                FeatureType.drinking_water_point, FeatureType.spring, FeatureType.other_with_drinking_water)  # fmt: skip
MATCH_GROUP = {t.value: "point_source" if t in POINT_SOURCE else t.value for t in FeatureType}


class Potable(StrEnum):
    yes = auto()
    conditional = auto()
    no = auto()


class Availability(StrEnum):
    functional = auto()
    seasonal = auto()
    non_functional = auto()


def specific(feature_type: FeatureType, stated: Iterable[Source]) -> frozenset[Source]:
    """A record's statements and the source its type's definition states, minus those a more specific one refines."""
    stated = {*stated, *([feature_type.source] if feature_type.source else [])}
    return frozenset(s for s in stated if not REFINED_BY.get(s, set()) & stated)


def source(feature_type: FeatureType, stated: Iterable[Source]) -> Source | Marker:
    """The one most specific source, else conflicting (contradicting statements) or undetermined (none)."""
    found = specific(feature_type, stated)
    return next(iter(found)) if len(found) == 1 else Marker.conflicting if found else Marker.undetermined


def jmp(found: frozenset[Source], layer: Layer) -> tuple[JmpSource | Marker, JmpClass | Marker]:
    """jmp_source and jmp_class of the most specific sources: a category only where one source is one, the class
    also where contradicting sources share it (borehole or public tap: improved); infrastructure: not_applicable."""
    if layer == Layer.infrastructure:
        return Marker.not_applicable, Marker.not_applicable
    classes = {s.jmp for s in found}
    jmp_class = classes.pop() if len(classes) == 1 and None not in classes else Marker.undetermined
    if len(found) > 1:
        return Marker.conflicting, jmp_class
    return (JmpSource(next(iter(found))) if jmp_class != Marker.undetermined else Marker.undetermined), jmp_class


def attributes(
    feature_type: FeatureType,
    stated: Iterable[Source] = (),
    codes: Iterable[Code] = (),
    potable: Potable | Marker = Marker.undetermined,
    availability: Availability | Marker = Marker.undetermined,
    evidence: dict[str, list[str]] | None = None,
) -> dict[str, str | None]:
    """The attribute columns of `schema.DrinkingWater` from what a record states: the sources, the WHO codes (its
    type's and source's are added), potability, availability, and `evidence`, the fields behind each attribute."""
    src = source(feature_type, stated)
    jmp_source, jmp_class = jmp(specific(feature_type, stated), feature_type.layer)
    who = columns([*codes, *feature_type.who, *(src.who if isinstance(src, Source) else ())])
    text = "; ".join(f"{name}: {', '.join(ev)}" for name, ev in (evidence or {}).items() if ev)
    return {
        "potable": potable, "jmp_source": jmp_source, "jmp_class": jmp_class,
        **{f"who_{c}": v for c, v in who.items()}, "availability": availability, "evidence": text or None,
    }  # fmt: skip
