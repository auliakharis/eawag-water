"""Sub-national and gridded downscaling of population served.

Goal: population using each service-level rung for any geography (admin units, utility service
areas, grid cells) such that

  (1) national urban and rural totals equal the JMP estimates (the official control totals),
  (2) people are located where WorldPop puts them (100 m grid),
  (3) the relative sub-national pattern follows the best available survey (e.g. DHS/MICS regions).

Model (log-linear, fitted by iterative proportional fitting over zone z x area a x rung k):

    x[z, a, k] = N[z, a] * p[z, a, k],     log x = lambda_za + lambda_ak + lambda_zk

  * lambda_za : population by zone and urban/rural, tabulated from the WorldPop grid after classifying
                ~1 km blocks as urban by density so the urban share matches the JMP/UN WUP share
  * lambda_ak : JMP national urban/rural shares for the target year
  * lambda_zk : zone effect from the survey, *net of urban composition*:
                r[z, k] = q[z, k] / e[z, k] with q the survey share in zone z and
                e[z, k] = sum_a N[z, a] s_a^{survey year}[k] / N[z] the share expected from urban/rural
                composition alone. Without survey data r = 1 and every zone gets the national
                urban/rural shares (the "urban/rural only" baseline).

Within a zone x area cell shares are uniform, so pixel population served = WorldPop count x p[z, a, k];
any polygon's population served is a zonal sum. Everything is in persons after rescaling WorldPop to
the JMP (UN WPP) national total.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

WATER_RUNGS_SM = ["safely_managed", "basic", "limited", "unimproved", "surface_water"]
WATER_RUNGS_BASIC = ["at_least_basic", "limited", "unimproved", "surface_water"]


def ipf(seed: np.ndarray, margin_za: np.ndarray, margin_ak: np.ndarray, tol: float = 1e-9,
        max_iter: int = 1000) -> np.ndarray:
    """Fit a z x a x k table to the (z, a) and (a, k) margins starting from `seed` (>= 0)."""
    x = np.where(margin_za[:, :, None] > 0, np.maximum(seed, 1e-12), 0.0)
    for _ in range(max_iter):
        s = x.sum(axis=2, keepdims=True)
        x *= np.divide(margin_za[:, :, None], s, out=np.zeros_like(s), where=s > 0)
        s = x.sum(axis=0, keepdims=True)
        x *= np.divide(margin_ak[None, :, :], s, out=np.zeros_like(s), where=s > 0)
        err = np.abs(x.sum(axis=2) - margin_za).max()
        if err < tol * max(margin_za.max(), 1):
            break
    return x


@dataclass
class DownscaleResult:
    rungs: list[str]
    zones: list[str]
    shares: pd.DataFrame              # zone, urban, rung -> pct (p[z, a, k] * 100)
    counts: pd.DataFrame              # zone_counts table (persons, rescaled) used for the fit
    scale: float                      # JMP total / WorldPop total
    diagnostics: dict = field(default_factory=dict)

    def served(self, by: list[str]) -> pd.DataFrame:
        """Population served by rung aggregated to columns `by` of the counts table (e.g. ['adm2'])."""
        c = self.counts.merge(self.shares, on=["zone", "urban"], how="left")
        c["population"] = c["pop"] * c["pct"] / 100
        out = c.groupby(by + ["rung"], dropna=False)["population"].sum().unstack("rung")[self.rungs]
        out["total"] = self.counts.groupby(by, dropna=False)["pop"].sum()
        for r in self.rungs:
            out[f"pct_{r}"] = 100 * out[r] / out["total"]
        return out.reset_index()


def fit(counts: pd.DataFrame, national: dict[str, dict[str, float]], national_total: float,
        zone_survey: pd.DataFrame | None = None, survey_national: dict[str, dict[str, float]] | None = None,
        rungs: list[str] | None = None) -> DownscaleResult:
    """Fit zone x urban/rural shares.

    counts        : output of PopulationGrid.zone_counts with a 'zone' column (the survey geography)
                    and 'urban'; other columns (adm1, adm2, service areas) are carried for reporting.
    national      : {'urban': {rung: pct}, 'rural': {rung: pct}} for the target year (JMP)
    national_total: JMP population (persons) for the target year, used to rescale WorldPop
    zone_survey   : DataFrame index=zone, columns=rungs, values pct (survey regional estimates)
    survey_national: national urban/rural shares in the survey year, to net out urban composition
    """
    rungs = rungs or list(national["urban"])
    counts = counts.copy()
    scale = national_total / counts["pop"].sum()
    counts["pop"] *= scale
    counts["zone"] = counts["zone"].fillna("(outside zones)")
    zones = sorted(counts["zone"].unique())
    nza = (counts.groupby(["zone", "urban"])["pop"].sum().unstack("urban")
           .reindex(index=zones, columns=[True, False]).fillna(0).to_numpy())
    s_ak = np.array([[national["urban"][r] for r in rungs], [national["rural"][r] for r in rungs]]) / 100
    s_ak = s_ak / s_ak.sum(axis=1, keepdims=True)
    margin_ak = s_ak * nza.sum(axis=0)[:, None]

    ratio = np.ones((len(zones), len(rungs)))
    if zone_survey is not None:
        sn = survey_national or national
        s0 = np.array([[sn["urban"][r] for r in rungs], [sn["rural"][r] for r in rungs]]) / 100
        s0 = s0 / s0.sum(axis=1, keepdims=True)
        expected = (nza @ s0) / np.maximum(nza.sum(axis=1, keepdims=True), 1e-12)
        q = zone_survey.reindex(index=zones, columns=rungs).to_numpy() / 100
        q = q / np.nansum(q, axis=1, keepdims=True)
        with np.errstate(invalid="ignore", divide="ignore"):
            r = q / expected
        # zones without survey data keep r = 1; zero survey cells get a small floor (not "no adjustment")
        ratio = np.where(np.isfinite(r), np.clip(r, 0.02, 50), 1.0)
    seed = ratio[:, None, :] * s_ak[None, :, :]
    x = ipf(seed, nza, margin_ak)
    p = np.divide(x, nza[:, :, None], out=np.zeros_like(x), where=nza[:, :, None] > 0)

    rows = [(z, a, rk, 100 * p[i, j, kk]) for i, z in enumerate(zones) for j, a in enumerate([True, False])
            for kk, rk in enumerate(rungs)]
    shares = pd.DataFrame(rows, columns=["zone", "urban", "rung", "pct"])
    n_a = nza.sum(axis=0)[:, None]
    fitted_ak = np.divide(x.sum(axis=0), n_a, out=s_ak.copy(), where=n_a > 0) * 100  # empty area: no error
    diag = {"max_margin_err_pp": float(np.abs(fitted_ak - s_ak * 100).max()),
            "urban_pop": float(nza[:, 0].sum()), "rural_pop": float(nza[:, 1].sum())}
    return DownscaleResult(rungs, zones, shares, counts, scale, diag)


def national_rungs(estimates: pd.DataFrame, iso3: str, year: int, service: str = "water") -> tuple[dict, list[str]]:
    """JMP urban/rural rung shares for one country-year from the wide world-file table."""
    row = estimates[(estimates["iso3"] == iso3) & (estimates["year"] == year)].iloc[0]
    out = {}
    if service == "water":
        has_sm = pd.notna(row["wat_sm_u"]) and pd.notna(row["wat_sm_r"])
        rungs = WATER_RUNGS_SM if has_sm else WATER_RUNGS_BASIC
        for area, a in (("urban", "u"), ("rural", "r")):
            v = {"limited": row[f"wat_lim_{a}"], "unimproved": row[f"wat_unimp_{a}"],
                 "surface_water": np.nan_to_num(row[f"wat_ns_{a}"])}
            if has_sm:
                v["safely_managed"] = row[f"wat_sm_{a}"]
                v["basic"] = row[f"wat_basal_{a}"] - row[f"wat_sm_{a}"]
            else:
                v["at_least_basic"] = row[f"wat_basal_{a}"]
            out[area] = {r: float(v[r]) for r in rungs}
        return out, rungs
    if service == "sanitation":
        rungs = ["at_least_basic", "limited", "unimproved", "open_defecation"]
        for area, a in (("urban", "u"), ("rural", "r")):
            out[area] = {"at_least_basic": row[f"san_basal_{a}"], "limited": row[f"san_lim_{a}"],
                         "unimproved": row[f"san_unimp_{a}"], "open_defecation": row[f"san_ns_{a}"]}
        return out, rungs
    raise ValueError(service)


def run_country(iso3: str, year: int, world: pd.DataFrame, grid, layers: dict[str, list],
                zone_layer: str, pattern: pd.DataFrame | None = None, pattern_year: int | None = None,
                service: str = "water", zone_map: dict | None = None) -> tuple[DownscaleResult, dict]:
    """Downscale one country-year.

    grid      : spatial.PopulationGrid for `year`
    layers    : {"adm1": [(name, geom)], "adm2": [...]} reporting layers (also any service areas)
    zone_layer: layer whose units carry the survey pattern (or a derived column via `zone_map`)
    pattern   : survey shares (index = zone names, columns = rungs) or None for urban/rural only
    Returns (result, artefacts) with artefacts = {"urban_blocks", "block_transform", "threshold", "blocks"}.
    """
    from . import spatial

    row = world[(world["iso3"] == iso3) & (world["year"] == year)].iloc[0]
    blocks, btr = grid.block_sums(10)
    urban, thr = spatial.classify_urban_blocks(blocks, btr, row["prop_u"] / 100)
    counts = grid.zone_counts(layers, urban_blocks=urban)
    counts["zone"] = counts[zone_layer].map(zone_map) if zone_map else counts[zone_layer]
    national, rungs = national_rungs(world, iso3, year, service)
    if pattern is not None:
        rungs = [r for r in rungs if r in pattern.columns] or rungs
    survey_national = national_rungs(world, iso3, pattern_year, service)[0] if pattern_year else None
    res = fit(counts, national, row["pop_t"] * 1000, zone_survey=pattern, survey_national=survey_national,
              rungs=rungs)
    res.diagnostics.update({"urban_density_threshold_per_km2": thr, "worldpop_total": float(counts["pop"].sum() / res.scale)})
    return res, {"urban_blocks": urban, "block_transform": btr, "threshold": thr, "blocks": blocks}


def block_raster(res: DownscaleResult, artefacts: dict, zone_features: list, zone_map: dict | None = None) -> np.ndarray:
    """~1 km raster stack [total, rung_1, ...] in persons, using the block-majority zone (for maps)."""
    from rasterio import features

    blocks, btr, urban = artefacts["blocks"], artefacts["block_transform"], artefacts["urban_blocks"]
    names = [n for n, _ in zone_features]
    zid = features.rasterize(((g, i + 1) for i, (_, g) in enumerate(zone_features)), out_shape=blocks.shape,
                             transform=btr, fill=0, dtype="int32")
    zone_of = np.array([None] + [zone_map.get(n, n) if zone_map else n for n in names], dtype=object)[zid]
    sh = res.shares.pivot_table(index=["zone", "urban"], columns="rung", values="pct")
    out = np.zeros((1 + len(res.rungs),) + blocks.shape, dtype="float32")
    out[0] = blocks * res.scale
    for (z, u), vals in sh.iterrows():
        m = (zone_of == z) & (urban == u)
        for k, r in enumerate(res.rungs):
            out[k + 1][m] = (blocks[m] * res.scale * vals[r] / 100).astype("float32")
    return out


def save_model(res: DownscaleResult, artefacts: dict, outdir, *, iso3: str, year: int, zone_layer,
               population_raster, pattern: str | None = None) -> None:
    """Persist what is needed to answer any spatial query later (see popserved.query):
    shares.csv (zone x urban x rung), urban_blocks.tif (~1 km mask) and meta.json."""
    import json
    from pathlib import Path

    import rasterio

    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    res.shares.to_csv(outdir / "shares.csv", index=False)
    u = artefacts["urban_blocks"].astype("uint8")
    with rasterio.open(outdir / "urban_blocks.tif", "w", driver="GTiff", height=u.shape[0], width=u.shape[1],
                       count=1, dtype="uint8", crs="EPSG:4326", transform=artefacts["block_transform"],
                       compress="deflate") as dst:
        dst.write(u, 1)
    meta = {"iso3": iso3, "year": year, "rungs": res.rungs, "scale": res.scale, "block_factor": 10,
            "zone_layer": str(zone_layer), "population_raster": str(population_raster), "pattern": pattern,
            "diagnostics": res.diagnostics}
    (outdir / "meta.json").write_text(json.dumps(meta, indent=2, default=float))
