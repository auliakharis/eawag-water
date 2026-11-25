"""Country comparison of the walking-adjusted Hybrid with JMP 2025 -> walking-jmp.{csv,png,svg} next to the map's files.

Written by `run --walking`; again from a completed walking-enabled bundle (no routing, no model rerun):

    python -m ui_pipeline.walking_report --area africa [--paths FILE] [--out DIR]

Per country, over Hybrid's denominator `pop_jmp` and for each Hybrid scenario: the original Hybrid coverage
(`pop_prem + pop_h_off`), the walking-adjusted coverage (`pop_prem + pop_hw_off`) and the mapped-point service the
walking restriction removes (`pop_h_off - pop_hw_off`: served by a point, but beyond a 30-minute round trip). JMP's
national `basal_t` (at least basic) and `lim_t` (improved, over 30 minutes including queueing) are the counterparts.
Different measures, not a validation target. National values only: nothing is assigned to admin regions.
"""

import argparse
import json
from pathlib import Path

import pandas as pd

from water_core.utils import atomic

from . import config

SCENARIOS = tuple(config.HYBRID_SCENARIOS)  # main, upper, lower


def comparison(countries: pd.DataFrame, jmp: pd.DataFrame, names: dict) -> pd.DataFrame:
    """countries: per-country stats with pop_jmp, pop_prem, pop_h_off_<s>, pop_hw_off_<s> (and optionally the
    pop_walk_* population diagnostics); jmp: jmp.read() table indexed by country."""
    if missing := [f for f in ("pop_jmp", "pop_prem", "pop_h_off_main", "pop_hw_off_main") if f not in countries]:
        raise ValueError(f"not a walking-enabled result, fields missing: {missing}")
    c = countries.astype(float)
    den = c.pop_jmp.where(c.pop_jmp > 0)  # no JMP estimate: no Hybrid estimate
    out = pd.DataFrame({"name": [names.get(k, k) for k in c.index], "pop_jmp": c.pop_jmp}, index=c.index)
    out.index.name = "iso"
    out["prem_pct"] = 100 * c.pop_prem / den
    for s in SCENARIOS:
        if f"pop_hw_off_{s}" in c:
            out[f"hybrid_{s}_pct"] = 100 * (c.pop_prem + c[f"pop_h_off_{s}"]) / den
            out[f"adjusted_{s}_pct"] = 100 * (c.pop_prem + c[f"pop_hw_off_{s}"]) / den
            out[f"beyond_walk_{s}_pct"] = 100 * (c[f"pop_h_off_{s}"] - c[f"pop_hw_off_{s}"]) / den
    if "pop_walk_total" in c:  # whole-population walking access (HRSL), a diagnostic
        walk = c.pop_walk_total.where(c.pop_walk_total > 0)
        out["walk_within_pct"] = 100 * c.pop_walk_covered / walk
        out["walk_unknown_pct"] = 100 * c.pop_walk_unknown / walk
    out["jmp_year"] = jmp.year.reindex(out.index)
    out["jmp_basal_t"] = jmp.basal_t.reindex(out.index)
    out["jmp_lim_t"] = jmp.lim_t.reindex(out.index)
    out["adjusted_minus_jmp_basic_pp"] = out.adjusted_main_pct - out.jmp_basal_t
    out["beyond_walk_minus_jmp_limited_pp"] = out.beyond_walk_main_pct - out.jmp_lim_t
    return out


def plot(table: pd.DataFrame, dest: Path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    unknown = table.get("walk_unknown_pct", pd.Series(0.0, index=table.index)).fillna(0)
    with plt.rc_context({"svg.hashsalt": "map-fs2019-walking", "font.size": 9}):
        fig, axes = plt.subplots(1, 2, figsize=(12, 6), layout="constrained")
        panels = [("jmp_basal_t", "adjusted_main_pct", "JMP at least basic (%)", "Walking-adjusted Hybrid (%)"),
                  ("jmp_lim_t", "beyond_walk_main_pct", "JMP limited service, lim_t (%)",
                   "Hybrid mapped-point service beyond 30-min round trip (%)")]  # fmt: skip
        for ax, (x, y, xlabel, ylabel) in zip(axes, panels, strict=True):
            valid = table[[x, y]].dropna()
            ax.plot([0, 100], [0, 100], ":", color="0.7", lw=1)
            for iso, row in valid.iterrows():  # hollow: part of the country's population has unknown walking access
                ax.scatter(row[x], row[y], s=25, edgecolors="#0f766e",
                           facecolors="none" if unknown[iso] > 0 else "#0f766e")  # fmt: skip
                ax.annotate(iso, (row[x], row[y]), xytext=(3, 3), textcoords="offset points", fontsize=7)
            # the service beyond walking is a few percent: its axis fits the data (the 1:1 line shows the scale)
            top = 100 if y.startswith("adjusted") else max(5.0, 1.15 * (valid[y].max() if len(valid) else 0))
            ax.set(xlim=(0, 100), ylim=(0, top), xlabel=xlabel, ylabel=ylabel)
            ax.grid(alpha=0.15)
        fig.suptitle("Walking-adjusted Hybrid (MAP 2019 walking, estimated scenario) and JMP 2025 country estimates")
        fig.supxlabel("Different measures, not a validation target: JMP requires improved sources and includes "
                      "queueing.\nHollow markers: population with unknown walking access. Labels: ISO2. All "
                      "scenarios and counts: walking-jmp.csv.", fontsize=9)  # fmt: skip
        for ext in ("svg", "png"):
            with atomic(dest / f"walking-jmp.{ext}") as tmp:
                fig.savefig(tmp, dpi=180, format=ext, metadata={"Date": None} if ext == "svg" else None)
        plt.close(fig)


def write(countries: pd.DataFrame, jmp: pd.DataFrame, names: dict, dest: Path) -> pd.DataFrame:
    dest.mkdir(parents=True, exist_ok=True)
    table = comparison(countries, jmp, names)
    with atomic(dest / "walking-jmp.csv") as tmp:
        table.to_csv(tmp, float_format="%.8f")
    plot(table, dest)
    return table


def from_bundle(regions_json: Path, jmp_file: Path, dest: Path) -> pd.DataFrame:
    """The report from a published regions.json (country stats, people rounded) and the JMP workbook."""
    from . import jmp

    doc = json.loads(regions_json.read_text())
    countries = pd.DataFrame.from_dict(doc["countries"], orient="index")
    names = countries.name.to_dict()
    countries = countries.drop(columns=["name", "bbox", "area_km2"], errors="ignore")
    return write(countries, jmp.read(jmp_file), names, dest)


def main() -> None:
    from water_core.config import area

    from .paths import load

    p = argparse.ArgumentParser(description="Walking-adjusted Hybrid vs JMP from a completed walking-enabled bundle")
    p.add_argument("--area", default="africa", choices=["africa"])
    p.add_argument("--paths", help="YAML of the input and output paths; default: $UI_PATHS or ui_pipeline/paths.yaml")
    p.add_argument("--out", type=Path, help="folder for walking-jmp.*; default: the map's folder (outputs.map)")
    a = p.parse_args()
    where = load(area(a.area), a.paths)
    table = from_bundle(where.out / "regions.json", where.inputs["jmp"], a.out or where.out)
    print(f"walking-jmp.csv/png/svg: {table.adjusted_main_pct.notna().sum()} countries -> {a.out or where.out}")


if __name__ == "__main__":
    main()
