"""Files for review in outputs/merged/<area>/drinking_water/: kept counts before and after per source and country,
matches by source and type pair, distances of matches and candidates."""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from water_core.dedup import haversine_m

from .match import CROSS

MATCH, CANDIDATE, INK = "#2a78d6", "#eb6834", "#3d3d3a"


def kept(merged: pd.DataFrame) -> pd.DataFrame:
    """Per source and country (and ALL): rows, kept before and after the merge, cross-source duplicates."""
    cross = merged.dup_rule.fillna("").str.startswith(CROSS).to_numpy()
    t = pd.DataFrame({
        "source": merged.source.to_numpy(), "country": merged.country.fillna("none").to_numpy(), "rows": 1,
        "kept_before": merged.kept.to_numpy() | cross, "kept_after": merged.kept.to_numpy(), "cross_source_dups": cross,
    })  # fmt: skip
    totals = [t, t.assign(country="ALL"), t.assign(source="ALL"), t.assign(source="ALL", country="ALL")]
    return pd.concat(totals).groupby(["source", "country"]).sum().sort_values("kept_before", ascending=False)


def matches(merged: pd.DataFrame) -> pd.DataFrame:
    """One row per cross-source duplicate: its and its representative's source and type, distance between them."""
    d = merged[merged.dup_rule.fillna("").str.startswith(CROSS)]
    rep = merged.set_index("feature_id").loc[d.duplicate_of]
    return pd.DataFrame({
        "source": d.source.to_numpy(), "rep_source": rep.source.to_numpy(),
        "feature_type": d.feature_type.to_numpy(), "rep_feature_type": rep.feature_type.to_numpy(),
        "distance_m": haversine_m(d.lon.to_numpy(), d.lat.to_numpy(), rep.lon.to_numpy(), rep.lat.to_numpy()),
    })  # fmt: skip


def distances(m: pd.DataFrame, candidates: pd.DataFrame, max_m: float, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(6.5, 3), layout="constrained")
    bins = np.arange(0, max_m + 1)
    ax.hist([m.distance_m, candidates.distance_m], bins, stacked=True, color=[MATCH, CANDIDATE], edgecolor="white",
            linewidth=0.5, label=[f"duplicate → representative ({len(m):,})", f"candidate pair ({len(candidates):,})"])  # fmt: skip
    ax.set(xlabel="distance (m)", ylabel="records / pairs", title="Cross-source matches by distance", xlim=(0, max_m))
    ax.spines[["top", "right"]].set_visible(False)
    ax.tick_params(colors=INK)
    ax.grid(axis="y", alpha=0.25, lw=0.5)
    ax.legend(frameon=False)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def write(merged: pd.DataFrame, candidates: pd.DataFrame, max_m: float, out: Path) -> pd.DataFrame:
    out.mkdir(parents=True, exist_ok=True)
    k = kept(merged)
    k.to_csv(out / "kept.csv")
    m = matches(merged)
    pairs = ["source", "rep_source", "feature_type", "rep_feature_type"]
    by = m.groupby(pairs).distance_m.agg(matches="size", median_m="median").round(2)
    by.sort_values("matches", ascending=False).to_csv(out / "matches.csv")
    distances(m, candidates, max_m, out / "distances.png")
    return k
