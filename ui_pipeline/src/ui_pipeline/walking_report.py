"""Reproducible country comparisons; no national estimates assigned to admin regions.

Run again without routing: python -m ui_pipeline.walking_report DATA/derived/ui/africa
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from water_core.utils import atomic


def comparison(countries: pd.DataFrame, jmp: pd.DataFrame, names: dict) -> pd.DataFrame:
    out = countries[["pop_walk_total", "pop_walk_covered", "pop_walk_uncovered", "pop_walk_unknown"]].copy()
    out.index.name = "iso"
    out.insert(0, "name", [names.get(c, c) for c in out.index])
    den = out.pop_walk_total.replace(0, np.nan)
    out["within_pct"] = 100 * out.pop_walk_covered / den
    out["beyond_or_no_route_pct"] = 100 * (out.pop_walk_uncovered - out.pop_walk_unknown) / den
    out["unknown_pct"] = 100 * out.pop_walk_unknown / den
    out["jmp_year"] = jmp.year.reindex(out.index)
    out["jmp_basal_t"] = jmp.basal_t.reindex(out.index)
    out["jmp_lim_t"] = jmp.lim_t.reindex(out.index)
    out["within_minus_jmp_basic_pp"] = out.within_pct - out.jmp_basal_t
    out["beyond_minus_jmp_limited_pp"] = out.beyond_or_no_route_pct - out.jmp_lim_t
    return out


def plot(table: pd.DataFrame, dest: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    with plt.rc_context({"svg.hashsalt": "map-fs2019-walking", "font.size": 9}):
        fig, axes = plt.subplots(1, 2, figsize=(12, 6), layout="constrained")
        comparisons = [("jmp_basal_t", "within_pct", "JMP at least basic (%)", "Modelled within 30-min round trip (%)"),
                       ("jmp_lim_t", "beyond_or_no_route_pct", "JMP limited service, lim_t (%)", "Modelled beyond 30 min / no route (%)")]
        for ax, (x, y, xlabel, ylabel) in zip(axes, comparisons, strict=True):
            valid = table[[x, y, "unknown_pct"]].dropna()
            ax.plot([0, 100], [0, 100], ":", color="0.7", lw=1)
            # Hollow circles flag incomplete friction classification; CSV provides every exact count.
            for iso, row in valid.iterrows():
                ax.scatter(row[x], row[y], s=25, edgecolors="#0f766e",
                           facecolors="none" if row.unknown_pct > 0 else "#0f766e")
                ax.annotate(iso, (row[x], row[y]), xytext=(3, 3), textcoords="offset points", fontsize=7)
            ax.set(xlim=(0, 100), ylim=(0, 100), xlabel=xlabel, ylabel=ylabel)
            ax.grid(alpha=0.15)
        fig.suptitle("MAP 2019 walking accessibility and JMP 2025 country estimates")
        fig.supxlabel("Different measures, not a validation target: JMP requires improved sources and includes queueing.\n"
                      "Hollow markers: unclassified raster population. Country labels: ISO2. Counts and outliers: walking-jmp.csv.", fontsize=9)
        for ext in ("svg", "png"):
            with atomic(dest / f"walking-jmp.{ext}") as tmp:
                fig.savefig(tmp, dpi=180, metadata={"Date": None} if ext == "svg" else None)
        plt.close(fig)


def write(countries, jmp, names, dest: Path):
    dest.mkdir(parents=True, exist_ok=True)
    table = comparison(countries, jmp, names)
    with atomic(dest / "walking-jmp.csv") as tmp:
        table.to_csv(tmp, float_format="%.8f")
    plot(table, dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    # Replot the precise CSV, not rounded browser statistics.
    table = pd.read_csv(args.output / "walking-jmp.csv", index_col="iso", keep_default_na=False,
                        na_values=[""])
    plot(table, args.output)
