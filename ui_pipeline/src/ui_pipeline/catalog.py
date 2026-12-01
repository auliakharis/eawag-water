"""The map's layers, in two kinds, so the map never presents our computations as data:

- **data**: one existing dataset as published: at its native resolution (`native`: raster tiles), or summed into
  coarser units (counts, people) where its resolution allows. No other dataset is mixed in and nothing is distributed
  in space: JMP (national estimates) is shown for countries only.
- **model**: our estimates, combining datasets (`inputs`) and adding assumptions: the access models, and derived
  indicators such as points per person.

Metrics are ratios of additive fields (`value = scale x sum(num) / sum(den)`; a term "-f" subtracts f; "{s}" is the
layer's scenario), so every unit gives the population-weighted value of its parts (never an average of rates).
`levels`: where a metric is defined (native, hex, adm1, countries). Ladder: parts of the population, in order.
`compare`: the metric in the access comparison table (`compare_fine` below country level if it is not defined
there). `range`: numerators at the ends of an uncertainty range (e.g. the hybrid's downscaling). Written to regions.json
(meta.layers); the map builds its layer list, colours and stats from it (ui/src/catalog.ts).
"""

from .config import HYBRID_SCENARIOS, SCENARIOS
from .hazard import HAZARDS
from .raster import SMOD

SEQ = "seq"  # 6 stops, light to dark
DIV = "div"  # 7 stops, the middle one neutral
PCT = [0, 20, 40, 60, 80, 100]
ALL = ["hex", "adm1", "countries"]
COUNTRIES = ["countries"]
HAZARD_LEVELS = ["adm1", "countries"]  # ThinkHazard! is per province: nothing finer
HAZARD_LABELS = dict(HAZARDS)


def metric(id, label, num, den, scale=100, unit="%", stops=PCT, ramp=SEQ, levels=ALL, note="", rng=None, max=None):  # noqa: A002
    """rng: (num at the low end, num at the high end) of a range around the value (same den); max: display cap."""
    return {"id": id, "label": label, "num": num, "den": den, "scale": scale, "unit": unit, "stops": stops,
            "ramp": ramp, "levels": levels, "note": note, **({"range": {"lo": rng[0], "hi": rng[1]}} if rng else {}),
            **({"max": max} if max is not None else {})}  # fmt: skip


def part(label, terms, color, levels=ALL):
    return {"label": label, "terms": terms, "color": color, "levels": levels}


LEGACY_SCENARIOS = {"excl_nf": "Without non-functional", "all": "All kept points"}
HYBRID_LABELS = {"main": "Estimated", "upper": "Upper bound", "lower": "Lower bound"}
assert set(HYBRID_LABELS) == set(HYBRID_SCENARIOS) and set(LEGACY_SCENARIOS) == set(SCENARIOS)
OFF = ["pop_jmp", "-pop_prem"]  # people without water on premises (downscaled JMP)
# at least basic of the hybrid: on premises + served by a point, at the best steepness and the ends of its range
PREM = {k: [f"pop_prem{v}", f"pop_h_off_{{s}}{v}"] for k, v in (("best", ""), ("lo", "_lo"), ("hi", "_hi"))}
JMP_INDICATORS = ("basal", "lim", "unimp", "ns", "imp_prem", "pip")  # jmp_<i>(_u|_r): people (JMP population)

LAYERS = [
    # ---- models: our estimates
    {
        "id": "hybrid", "kind": "model", "label": "Hybrid access (v2)", "inputs": ["jmp", "points", "hrsl"],
        "level": "adm1", "scenarios": {s: HYBRID_LABELS[s] for s in HYBRID_SCENARIOS}, "compare": "basic",
        "description": "At least basic = improved source on premises + the others served by a mapped improved "
        "access point within a 30-minute round trip, capacity-limited (floating catchments). Point data cannot show "
        "water on premises: JMP's national share is spread over each country along population density (denser "
        "places more), with a steepness fitted to JMP's urban and rural values across countries; country totals "
        "stay JMP's. The range (in brackets) is that of a flatter and a steeper gradient fitting JMP almost as well: "
        "wide where a unit mixes dense and sparse places. Upper / lower bound: unknown functionality and JMP class "
        "counted as functional and improved and a faster walk / counted as neither.",
        "metrics": [
            metric("basic", "At least basic (est.)", PREM["best"], ["pop_jmp"], rng=(PREM["lo"], PREM["hi"])),
            metric("off", "No water on premises: served by a mapped point", ["pop_h_off_{s}"], OFF,
                   note="share of the people without an improved source on premises (downscaled)"),
            metric("none", "No water on premises: no improved point in reach", ["pop_h_none_{s}"], OFF,
                   note="share of the people without an improved source on premises (downscaled)"),
            metric("range", "Downscaling range of at least basic", [*PREM["hi"], *("-" + t for t in PREM["lo"])],
                   ["pop_jmp"], unit=" pp", stops=[-30, -15, -5, 0, 5, 15, 30], ramp=DIV,
                   note="steeper minus flatter gradient: how much the figure depends on where JMP's on-premises "
                   "water is placed"),
            metric("diff", "Hybrid − JMP at least basic", [*PREM["best"], "-pop_jmp_basal"], ["pop_jmp"], unit=" pp",
                   stops=[-60, -30, -10, 0, 10, 30, 60], ramp=DIV, levels=COUNTRIES),
        ],
        "ladder": [
            part("On premises (downscaled JMP)", ["pop_prem"], "#084081"),
            part("Served by a mapped point", ["pop_h_off_{s}"], "#43a2ca"),
            part("Improved point in reach, full", ["pop_h_full_{s}"], "#f59e0b"),
            part("No improved point in reach", ["pop_h_none_{s}"], "#cbd5e1"),
        ],
    },
    {
        "id": "legacy", "kind": "model", "label": "Nearest point (v1)", "inputs": ["points", "hrsl"], "level": "hex",
        "scenarios": LEGACY_SCENARIOS, "compare": "served_total", "live": True,
        "description": "Each cell draws on its nearest access point within that point's radius (Sphere "
        "capacities), its unserved rest on the nearest infrastructure facility (placeholder radius and capacity). "
        "Treats the mapped points as complete and ignores water on premises.",
        "metrics": [
            metric("served_total", "Served in total", ["pop_served_ap_{s}", "pop_served_inf_{s}"], ["pop"]),
            metric("served_ap", "Served by access points", ["pop_served_ap_{s}"], ["pop"]),
            metric("within_ap", "Within reach of an access point", ["pop_within_ap_{s}"], ["pop"]),
        ],
        "ladder": [
            part("Served by access points", ["pop_served_ap_{s}"], "#0868ac"),
            part("Served by infrastructure", ["pop_served_inf_{s}"], "#43a2ca"),
            part("Infrastructure in reach, full", ["pop_within_inf_{s}", "-pop_served_inf_{s}"], "#f59e0b"),
            part("Not served", ["pop", "-pop_served_ap_{s}", "-pop_within_inf_{s}"], "#cbd5e1"),
        ],
    },
    {
        "id": "per_person", "kind": "model", "label": "Water points per person", "inputs": ["points", "hrsl"],
        "level": "hex", "scenarios": LEGACY_SCENARIOS,
        "description": "Mapped access points divided by the HRSL population: depends on how complete the mapping "
        "and the population grid are.",
        "metrics": [metric("per1000", "Access points per 1,000 people", ["n_ok_{s}"], ["pop"], scale=1000, unit="",
                           stops=[0.05, 0.25, 0.5, 1, 2, 4])],
    },
    {
        "id": "pop_compare", "kind": "model", "label": "Population: HRSL vs GHS-POP", "inputs": ["hrsl", "ghs_pop"],
        "level": "hex",
        "description": "Where the two population grids disagree, every per-person figure (access shares included) "
        "is uncertain too. HRSL has no data for Sudan, Morocco and Somalia.",
        "metrics": [metric("ratio", "HRSL as % of GHS-POP", ["pop"], ["pop_ghs"], stops=[25, 50, 80, 100, 125, 200, 400],
                           ramp=DIV)],
    },
    {
        "id": "photos", "kind": "model", "label": "Verified photos", "inputs": ["points"], "level": "hex",
        "description": "Mapped access points with a photo that a vision-language model judged to show a water point "
        "(photo check verified: mWater photos, also on the OSM / WPdx points merged with them). Darker: more verified "
        "photos. Only mWater records have photos, so few or none elsewhere says nothing about the points themselves.",
        "metrics": [
            metric("density", "Verified photos per 100 km²", ["n_photo_verified"], ["area_km2"], unit="",
                   stops=[0.01, 0.05, 0.2, 1, 5, 20]),
            metric("share", "Access points with a verified photo", ["n_photo_verified"], ["n"],
                   stops=[0.5, 1, 2, 5, 10, 25]),
            metric("checked_ok", "Verified among checked photos", ["n_photo_verified"], ["n_photo_checked"],
                   stops=[80, 90, 95, 97, 98, 99]),
        ],
    },
    # ---- data: existing datasets as published
    {
        "id": "points", "kind": "data", "label": "Mapped water points", "source": "OSM, mWater, WPdx (merged)",
        "resolution": "points", "level": "hex", "scenarios": LEGACY_SCENARIOS,
        "description": "Kept records of the merged sources, cross-source duplicates removed (merge_pipeline), "
        "counted per unit; as markers from zoom 8 (overlay). Infrastructure: water towers, storage tanks, covered "
        "reservoirs, water works.",
        "metrics": [
            metric("density", "Access points per 100 km²", ["n_ok_{s}"], ["area_km2"], unit="",
                   stops=[0.1, 0.5, 2, 10, 50, 200]),
            metric("inf_density", "Infrastructure per 100 km²", ["n_inf_ok_{s}"], ["area_km2"], unit="",
                   stops=[0.01, 0.05, 0.2, 1, 5, 20]),
        ],
    },
    {
        "id": "hazard", "kind": "data", "label": "Natural hazards (ThinkHazard!)", "source": "GFDRR ThinkHazard! 2021",
        "resolution": "province (FAO GAUL 2015), else country", "level": "adm1", "scenarios": HAZARD_LABELS,
        "description": "Hazard level of each province (very low to high) from ThinkHazard!: the highest level anywhere "
        "in the province, so a high province may be high only in part. Matched to our provinces by name; where the "
        "units were redrawn since 2015 (e.g. Kenya's counties, the DR Congo's provinces) the province takes its "
        "country's level, again the highest anywhere in it (see the share at country level). Shares count the people "
        "(HRSL) and mapped access points in provinces at each level.",
        "metrics": [
            metric("high", "People in high-hazard provinces", ["pop_hz_{s}_hig"], ["pop"], levels=HAZARD_LEVELS),
            metric("medhigh", "People in medium- or high-hazard provinces", ["pop_hz_{s}_hig", "pop_hz_{s}_med"],
                   ["pop"], levels=HAZARD_LEVELS),
            metric("points_high", "Access points in high-hazard provinces", ["n_hz_{s}_hig"], ["n"],
                   levels=HAZARD_LEVELS),
            metric("fallback", "People with the country's level only", ["pop_hz_fallback"], ["pop"],
                   levels=HAZARD_LEVELS, note="provinces not matched to a ThinkHazard! province"),
        ],
        "ladder_title": "Population by hazard level",
        "ladder": [
            part("High", ["pop_hz_{s}_hig"], "#b91c1c", HAZARD_LEVELS),
            part("Medium", ["pop_hz_{s}_med"], "#f59e0b", HAZARD_LEVELS),
            part("Low", ["pop_hz_{s}_low"], "#fde68a", HAZARD_LEVELS),
            part("Very low", ["pop_hz_{s}_vlo"], "#d9f99d", HAZARD_LEVELS),
            part("No data", ["pop_hz_{s}_nd"], "#cbd5e1", HAZARD_LEVELS),
        ],
    },
    {
        "id": "jmp", "kind": "data", "label": "JMP 2025", "source": "WHO/UNICEF JMP", "level": "countries",
        "resolution": "national (urban / rural by national definitions)", "compare": "basal",
        "description": "Household drinking water estimates, latest year (2024 for most countries). Reported per "
        "country, with urban / rural by each country's own definition: no finer resolution, so countries only "
        "(several countries: weighted by JMP's populations).",
        "metrics": [
            metric("basal", "At least basic", ["jmp_basal"], ["jmp_pop"], levels=COUNTRIES),
            metric("imp_prem", "Improved, on premises", ["jmp_imp_prem"], ["jmp_pop"], levels=COUNTRIES),
            metric("pip", "Piped (incl. public taps)", ["jmp_pip"], ["jmp_pop"], levels=COUNTRIES),
            metric("ns", "Surface water", ["jmp_ns"], ["jmp_pop"], stops=[0, 2, 5, 10, 20, 40], levels=COUNTRIES),
        ],
        "ladder": [
            part("At least basic", ["jmp_basal"], "#0868ac", COUNTRIES),
            part("Limited", ["jmp_lim"], "#7bccc4", COUNTRIES),
            part("Unimproved", ["jmp_unimp"], "#f59e0b", COUNTRIES),
            part("Surface water", ["jmp_ns"], "#b91c1c", COUNTRIES),
        ],
    },
    {
        "id": "hrsl", "kind": "data", "label": "Population (HRSL)", "source": "Meta / CIESIN", "resolution": "30 m",
        "level": "native", "native": {"tiles": "population.pmtiles", "label": "30 m raster"},
        "description": "High Resolution Settlement Layer: the population of every model here. Raster drawn from "
        "~90 m (30 arcsec up to zoom 8); hexagons and regions sum its 30 m pixels.",
        "metrics": [metric("density", "People per km²", ["pop"], ["area_km2"], scale=1, unit="",
                           stops=[1, 10, 50, 250, 1000, 5000], levels=["native", *ALL])],
    },
    {
        "id": "ghs_pop", "kind": "data", "label": "Population (GHS-POP 2025)", "source": "JRC GHSL R2023A",
        "resolution": "1 km", "level": "hex",
        "description": "Global Human Settlement population grid, 2025 epoch, 30 arcsec: its pixels summed per "
        "hexagon (res 6 and coarser) and region by pixel centre.",
        "metrics": [metric("density", "People per km²", ["pop_ghs"], ["area_km2"], scale=1, unit="",
                           stops=[1, 10, 50, 250, 1000, 5000])],
    },
    {
        "id": "smod", "kind": "data", "label": "Degree of urbanisation (GHS-SMOD 2025)", "source": "JRC GHSL R2023A",
        "resolution": "1 km", "level": "native", "native": {"tiles": "smod.pmtiles", "label": "1 km classes"},
        "description": "Harmonised settlement classes (UN Degree of Urbanisation, level 2). Not used by the "
        "access models: JMP's urban / rural follows national definitions, which these classes do not reproduce.",
        "metrics": [{"id": "class", "label": "Settlement class", "levels": ["native"],
                     "categories": [[label, color] for label, color in SMOD.values()]}],
    },
]  # fmt: skip


# optional (run --walking, WALKING.md): the hybrid with its mapped-point service restricted to a 30-minute round trip
# over the MAP friction surface; capped at 100 % so that rounded counts never show more than everyone
WALKED = ["pop_prem", "pop_hw_off_{s}"]
WALKING = {
    "id": "walking", "kind": "model", "label": "Walking accessibility (MAP 2019)",
    "inputs": ["jmp", "points", "hrsl", "smod"], "level": "hex", "compare": "covered", "scenarios": HYBRID_LABELS,
    "description": "Hybrid v2 with its on-premises part unchanged and only its service by mapped points restricted to "
    "a 30-minute round trip over the MAP 2019 walking-only friction surface (GHS-SMOD open water a barrier). Within "
    "each res-9 cell and region, the people served by a point are multiplied by the HRSL-weighted share of the cell "
    "within reach, so the result never exceeds the hybrid; where walking access is unknown, the point service is "
    "dropped. The hybrid's capacities and other assumptions stay as they are.",
    "metrics": [
        metric("covered", "Walking-adjusted at least basic", WALKED, ["pop_jmp"], max=100,
               rng=(["pop_prem_lo", "pop_hw_off_{s}_lo"], ["pop_prem_hi", "pop_hw_off_{s}_hi"])),
        metric("original", "Hybrid at least basic (unadjusted)", PREM["best"], ["pop_jmp"], max=100),
        metric("diff", "Walking-adjusted − JMP at least basic", [*WALKED, "-pop_jmp_basal"], ["pop_jmp"], unit=" pp",
               stops=[-60, -30, -10, 0, 10, 30, 60], ramp=DIV, levels=COUNTRIES),
    ],
    "ladder_title": "Population by adjusted service level",
    "ladder": [
        part("On premises (downscaled JMP)", ["pop_prem"], "#084081"),
        part("Served by a mapped point within a 30-min walk", ["pop_hw_off_{s}"], "#43a2ca"),
        part("Not served", ["pop_jmp", "-pop_prem", "-pop_hw_off_{s}"], "#cbd5e1"),
    ],
}  # fmt: skip


def layers(include_walking=False):
    return [*LAYERS, *([WALKING] if include_walking else [])]


def scenarios(layer: dict) -> list[str]:
    return list(layer.get("scenarios") or [""])


def fields(terms: list[str], s: str) -> list[str]:
    return [t.lstrip("-").format(s=s) for t in terms]


def _metric_fields(levels: set[str] | None = None, include_walking=False) -> set[str]:
    out = set()
    for layer in layers(include_walking):
        for s in scenarios(layer):
            for m in layer["metrics"]:
                if "num" in m and (levels is None or levels & set(m["levels"])):
                    out |= set(fields(m["num"] + m["den"] + sum(m.get("range", {}).values(), []), s))
            for p in layer.get("ladder", []) if levels is None else []:
                out |= set(fields(p["terms"], s))
    return out


def used(include_walking=False) -> set[str]:
    """Every field a metric or ladder reads."""
    return _metric_fields(include_walking=include_walking) - {"area_km2"}


def hex_fields(include_walking=False) -> set[str]:
    """The fields hex.pmtiles carries: those of the metrics defined on hexagons."""
    return _metric_fields({"hex"}, include_walking) - {"area_km2"}


def jmp_fields(include_walking=False) -> list[str]:
    """Country fields of the JMP layer: population and people per indicator, total / urban / rural (with walking also
    jmp_lim_pop: the population of the countries with a limited-service estimate)."""
    return [
        f"jmp_{x}{k}"
        for x in ("pop", *JMP_INDICATORS, *(["lim_pop"] if include_walking else []))
        for k in ("", "_u", "_r")
    ]
