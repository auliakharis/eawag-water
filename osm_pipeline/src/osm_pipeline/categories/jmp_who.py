"""How OSM tags state the drinking-water standards (values and resolution: `water_core.drinking_water`): the source
(`Source`), WHO codes, availability. Collection time, premises and quality are not on OSM objects.

Only what the tags state counts (2026-10-20): no feature-type defaults beyond a type's definition, contradicting
statements -> `conflicting`, a general statement yields to a specific one (groundwater + borehole -> borehole;
S.4/S.5 + S.4 -> S.4).
"""

from water_core import drinking_water as spec
from water_core.columns import Marker
from water_core.drinking_water import Availability, Layer, Potable, Source
from water_core.who import Who

from ..rules import TypeRule
from ..tags import Sel, Tags

SOURCE_KEYS = (
    "man_made", "natural", "water", "water_source", "water:source", "water:source_of_water", "water_wells:source_type",
    "watsan:type", "water_supply", "drinking_water:type", "type", "well_type", "water_point_type", "type_waterpoint",
    "borehole",
)  # fmt: skip
# Source -> values stating it under any SOURCE_KEYS key ("key=value": only under that key); spaces as _
STATEMENTS = {
    Source.unprotected_spring: {"unprotected_spring"},
    Source.unprotected_well: {"unprotected_well"},
    Source.surface_water: {
        "stream", "river", "creek", "canal", "pond", "lake", "dam", "dam_dugout", "stagnant_water", "surface_water",
        "natural=water",
    },
    Source.protected_spring: {"protected_spring", "spring_box"},  # spring box: the structure protecting a spring
    Source.protected_well: {"protected_well", "protect_well"},
    Source.borehole: {
        "borehole", "bore_hole", "motorized_borehole", "motorised_borehole", "mechanized_borehole",
        "mechanised_borehole", "powered_borehole", "public_borehole", "private_borehole", "deep_borehole", "tubewell",
        "forage", "working_drilling", "borehole=yes",
    },
    Source.rainwater: {"rain", "rainwater", "rainwater_tank", "rainwater_collection"},
    Source.delivered: {"water_trucking", "truck", "tanker", "water_truckers", "paying_water_truckers"},
    Source.piped: {"main", "piped", "piped_water", "pipeline", "running_water", "piped_into_facility", "wasserleitung"},
    Source.public_tap: {  # JMP "public tap/standpipe"
        "tap", "taps", "water_tap", "water_taps", "tap_stand", "piped_tap", "communal_tap", "shared_tap", "standpipe",
    },
    Source.tank: {"water_tank", "tank", "storage_tank", "water_tower"},
    Source.dug_well: {"dug_well", "draw_well", "hand_dug", "puits_busé"},
    Source.well: {
        "well", "groundwater", "underground", "exhaustible_well", "inexhaustible_well", "puits", "shallow_well",
        "mechanised_well", "man_made=water_well",
    },
    Source.spring: {"spring"},
}  # fmt: skip
# (WHO code, key, values or None = any), besides the codes of the source and the feature type; `surface` (the source
# values of a surface-water point) is looked up like a tag. man_made=water_works is not T: its wiki definition states
# no treatment.
CODES = [
    (Who.S_2, "water", {"well"}),  # man_made=water_works + water=well
    (Who.S_4, "surface", {"stream", "river", "creek", "canal"}),
    (Who.S_5, "surface", {"pond", "lake", "dam", "dam_dugout", "stagnant_water"}),
    (Who.S_6, "desalination:method", None),
    (Who.I_2, "type", {"earth_dam"}), (Who.I_3, "type", {"sand_dam"}),
    (Who.A, "pump", {"powered", "yes", "pump", "water_pump"}), (Who.A, "man_made", {"water_pump", "pump"}),
    (Who.A_2 | Who.A_4, "pump:type", {"beam_pump"}), (Who.A_2 | Who.A_4, "pump_mechanism", {"piston"}),
    (Who.A_2 | Who.A_4, "mechanical_coupling", {"nodding_donkey"}),
    (Who.A_4, "pump:type", {"india_mk_ii_iii", "india_mark_ii", "afridev", "pb_mark_ii", "u2"}),  # deep-well piston
    (Who.A_7, "pump_mechanism", {"rope"}), (Who.A_8, "pump_mechanism", {"centrifugal"}),
    (Who.A_10, "pump:type", {"gravity"}),
    (Who.A_11, "pump", {"manual", "hand_pump"}), (Who.A_11, "man_made", {"handpump", "hand_pump"}),
    (Who.A_11, "mechanical_driver", {"manual"}), (Who.A_12, "mechanical_driver", {"wind"}),
    (Who.A_13, "mechanical_driver", {"solar"}), (Who.A_14, "mechanical_driver", {"electric_motor"}),
    (Who.A_14, "pump", {"electrical_pump"}), (Who.A_15, "mechanical_driver", {"combustion_engine"}),
    (Who.T_2_1, "water_purification", {"chlorine"}), (Who.T_5, "desalination:method", None),
    (Who.D_3, "watsan:type", {"water_kiosk"}), (Who.D_3, "shop", {"water"}),
]  # fmt: skip

AVAILABILITY = [  # (value, key, values); functional and non_functional together -> undetermined
    (Availability.non_functional, "operational_status", {
        "broken", "closed", "out_of_order", "out_of_service", "non-operational", "non_operational", "non_functional",
        "down",
    }),
    (Availability.non_functional, "pump:status", {"broken", "out_of_order", "non_functional", "locked", "missing_beam", "blocked"}),
    (Availability.seasonal, "seasonal", {"yes", "wet_season", "dry_season", "summer", "winter", "spring", "autumn"}),
    (Availability.seasonal, "intermittent", {"yes"}),
    (Availability.seasonal, "drinking_water:seasonal", {"yes"}),
    (Availability.functional, "operational_status", {"ok", "operational", "open", "operating", "functional", "yes"}),
    (Availability.functional, "pump:status", {"ok", "functional"}),
]  # fmt: skip


def _tokens(tags: Tags, key: str) -> list[str]:
    return [t.strip().lower().replace(" ", "_") for t in tags.get(key, "").split(";") if t.strip()]


def statements(tags: Tags, ft: TypeRule, matched: Sel) -> tuple[set[Source], list[str]]:
    """The sources the tags state (the type's definition is added by `spec`), and the tags behind them. The
    tag that matched the type is not a statement: the type's definition stands for it. On infrastructure only the
    definition counts: there, keys such as natural=water describe the object, not where its water comes from."""
    hits = (
        set()
        if ft.layer == Layer.infrastructure
        else {
            (label, f"{k}={t}")
            for k in SOURCE_KEYS
            for t in _tokens(tags, k)
            if not (k == matched.key and (matched.values is None or t in matched.values))
            for label, values in STATEMENTS.items()
            if t in values or f"{k}={t}" in values
        }
    )
    return {lb for lb, _ in hits}, sorted(e for _, e in hits)


def who(tags: Tags, src: Source | Marker) -> tuple[list[Who | frozenset[Who]], list[str]]:
    """The WHO codes the tags state (the type's and source's are added by `spec.attributes`), evidence tags."""
    surface = [t for k in SOURCE_KEYS for t in _tokens(tags, k)] if src == Source.surface_water else []
    found = [
        (code, key, t)
        for code, key, values in CODES
        for t in (surface if key == "surface" else _tokens(tags, key))
        if values is None or t in values
    ]
    return [c for c, _, _ in found], sorted({f"{k}={t}" for _, k, t in found if k != "surface"})


def availability(tags: Tags) -> tuple[Availability | Marker, list[str]]:
    hits = [(v, f"{k}={t}") for v, k, values in AVAILABILITY for t in _tokens(tags, k) if t in values]
    states = {v for v, _ in hits}
    if {Availability.functional, Availability.non_functional} <= states:
        return Marker.undetermined, [e for _, e in hits]
    return next((v for v, _ in hits), Marker.undetermined), [e for _, e in hits]


def derive(
    tags: Tags, ft: TypeRule, matched: Sel, potable: tuple[Potable | Marker, list[str]]
) -> dict[str, str | None]:
    """All attributes, given the selector that matched the type and the category's (potable value, evidence)."""
    stated, src_ev = statements(tags, ft, matched)
    codes, who_ev = who(tags, spec.source(ft.type, stated))
    avail, avail_ev = availability(tags)
    evidence = {"potable": potable[1], "source": src_ev, "who": who_ev, "availability": avail_ev}
    return spec.attributes(ft.type, stated, codes, potable[0], avail, evidence)
