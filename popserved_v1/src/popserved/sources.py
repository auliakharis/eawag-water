"""Registry of the public data sources used by the package, plus a small download helper.

Every input is public and re-downloadable; nothing under data/raw is committed.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import requests

from . import paths


@dataclass(frozen=True)
class Source:
    key: str
    title: str
    publisher: str
    url: str
    licence: str
    notes: str = ""


JMP_RELEASE = "2025"  # JMP household estimates 2000-2024, released August 2025
JMP_DOWNLOAD = "https://washdata.org/data/country/{code}/household/download"  # code: ISO3 | WLD | REG

WORLDPOP_API = "https://hub.worldpop.org/rest/data/pop/{dataset}?iso3={iso3}"
WORLDPOP_DATASET = "G2_CN_POP_R25A_100m"  # Global2 R2025A, constrained, 100 m, 2015-2030
WORLDPOP_1KM_ROOT = "https://data.worldpop.org/GIS/Population/Global_2015_2030/R2025A"

WPP_TOTAL_POP_URL = ("https://population.un.org/wpp/assets/Excel%20Files/1_Indicator%20(Standard)/CSV_FILES/"
                     "WPP2024_TotalPopulationBySex.csv.gz")
UN_HH_SIZE_URL = "https://population.un.org/Household/assets/UNDESA_PD_2026_hh-size-composition.xlsx"
M49_URL = "https://unstats.un.org/unsd/methodology/m49/overview/"
WPDX_PLUS_URL = "https://data.waterpointdata.org/resource/eqje-vguj.json"
WB_INDICATOR_URL = "https://api.worldbank.org/v2/country/all/indicator/{indicator}?format=json&per_page=20000&date={start}:{end}"

CATALOGUE = {
    s.key: s
    for s in [
        Source(
            "jmp_core_questions",
            "Core questions on drinking water, sanitation and hygiene for household surveys: 2018 update",
            "WHO/UNICEF JMP",
            "https://washdata.org/sites/default/files/documents/reports/2019-03/JMP-2018-core-questions-for-household-surveys.pdf",
            "UNICEF/WHO, all rights reserved (definitions cited, not redistributed)",
            "Source of W1-W6 / S1-S5 / H1-H3 response categories and monitoring definitions.",
        ),
        Source(
            "jmp_methodology",
            "JMP Methodology: 2017 update & SDG baselines",
            "WHO/UNICEF JMP",
            "https://washdata.org/sites/default/files/documents/reports/2018-04/JMP-2017-update-methodology.pdf",
            "UNICEF/WHO",
            "Interpolation/extrapolation/extension rules, ratios, aggregation thresholds.",
        ),
        Source(
            "jmp_world",
            "JMP WASH household estimates 2000-2024, world file",
            "WHO/UNICEF JMP",
            JMP_DOWNLOAD.format(code="WLD"),
            "UNICEF/WHO, free to use with attribution",
            "Country estimates (%), population (thousands) and % urban (UN WPP 2024 / WUP 2018).",
        ),
        Source(
            "jmp_regions",
            "JMP WASH household estimates 2000-2024, regions file",
            "WHO/UNICEF JMP",
            JMP_DOWNLOAD.format(code="REG"),
            "UNICEF/WHO, free to use with attribution",
            "Used to validate regional/global aggregation.",
        ),
        Source(
            "jmp_country",
            "JMP country files (data points, survey classifications, regressions)",
            "WHO/UNICEF JMP",
            JMP_DOWNLOAD.format(code="{ISO3}"),
            "UNICEF/WHO, free to use with attribution",
            "Data Summary tab drives re-estimation; Water/Sanitation Data tabs hold survey label crosswalks.",
        ),
        Source(
            "who_compendium",
            "Compendium of drinking-water systems and technologies from source to consumer (2025)",
            "WHO",
            "https://iris.who.int/server/api/core/bitstreams/250bda93-485f-475b-8535-ef47be0edc3d/content",
            "CC BY-NC-SA 3.0 IGO",
            "System templates, technology sheets, management typologies, typical capacities.",
        ),
        Source(
            "un_wpp",
            "World Population Prospects 2024, total population by sex",
            "UN DESA Population Division",
            WPP_TOTAL_POP_URL,
            "UN terms (CC BY 3.0 IGO)",
            "Complete country series 2000-2024; fills the country-years missing from the JMP world file.",
        ),
        Source(
            "un_household_size",
            "Database on Household Size and Composition 2026",
            "UN DESA Population Division",
            UN_HH_SIZE_URL,
            "CC BY 3.0 IGO",
            "Average household size by country and survey; used to convert connections to people.",
        ),
        Source(
            "un_m49",
            "Standard country or area codes for statistical use (M49)",
            "UN Statistics Division",
            M49_URL,
            "UN",
            "Sub-regions used as JMP 'master regions' for imputation.",
        ),
        Source(
            "worldpop",
            "WorldPop Global2 R2025A constrained population counts, 100 m, 2015-2030",
            "WorldPop, University of Southampton",
            WORLDPOP_API.format(dataset=WORLDPOP_DATASET, iso3="{ISO3}"),
            "CC BY 4.0",
            "Gridded population for service-area and water-point catchment estimates.",
        ),
        Source(
            "wpdx_plus",
            "Water Point Data Exchange Plus (WPdx+)",
            "WPdx",
            WPDX_PLUS_URL,
            "CC BY 4.0 (per WPdx terms)",
            "Water-point inventory with WPdx's own served-population estimates (benchmark).",
        ),
        Source(
            "world_bank_population",
            "World Development Indicators: SP.POP.TOTL, SP.URB.TOTL.IN.ZS",
            "World Bank",
            WB_INDICATOR_URL.format(indicator="SP.POP.TOTL", start=2000, end=2024),
            "CC BY 4.0",
            "Alternative population denominators (WPP-based).",
        ),
        Source(
            "sphere_2018",
            "The Sphere Handbook 2018, Water supply standard 2.1",
            "Sphere Association",
            "https://spherestandards.org/handbook/",
            "Sphere",
            "Maximum users per tap / handpump / open well.",
        ),
    ]
}


def fetch(url: str, dest: Path, *, overwrite: bool = False, retries: int = 3, timeout: int = 300) -> Path:
    """Stream `url` to `dest` (atomic rename). Skips the download if `dest` exists."""
    dest = Path(dest)
    if dest.exists() and not overwrite:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            with requests.get(url, stream=True, timeout=timeout, headers={"User-Agent": "popserved/0.1"}) as r:
                r.raise_for_status()
                with open(tmp, "wb") as fh:
                    for chunk in r.iter_content(chunk_size=1 << 20):
                        fh.write(chunk)
            tmp.replace(dest)
            return dest
        except requests.RequestException as err:  # pragma: no cover - network
            last_err = err
            time.sleep(2**attempt)
    raise RuntimeError(f"failed to download {url}: {last_err}")


def jmp_file(code: str) -> Path:
    """Local path of a JMP household file (WLD, REG or an ISO3 country code), downloading if needed."""
    code = code.upper()
    sub = "" if code in ("WLD", "REG") else "country"
    dest = paths.RAW / "jmp" / sub / f"JMP_{JMP_RELEASE}_{code}_household.xlsx"
    return fetch(JMP_DOWNLOAD.format(code=code), dest)


def worldpop_file(iso3: str, year: int, dataset: str = WORLDPOP_DATASET, resolution: str = "100m") -> Path:
    """Local path of a WorldPop country raster for `year`, resolved through the WorldPop REST API.

    resolution "1km" gives the R2025A 1 km UN-adjusted constrained raster (~100x smaller), used for
    quick global runs; totals are rescaled to the JMP (UN WPP) population either way.
    """
    iso3 = iso3.upper()
    if resolution == "1km":
        name = f"{iso3.lower()}_pop_{year}_CN_1km_R2025A_UA_v1.tif"
        return fetch(f"{WORLDPOP_1KM_ROOT}/{year}/{iso3}/v1/1km_ua/constrained/{name}",
                     paths.RAW / "worldpop" / "1km" / name)
    cached = sorted((paths.RAW / "worldpop").glob(f"{iso3.lower()}_pop_{year}_CN_100m_*.tif"))
    if cached:
        return cached[0]
    meta = requests.get(WORLDPOP_API.format(dataset=dataset, iso3=iso3), timeout=120).json()
    for rec in meta.get("data", []):
        if str(rec.get("popyear")) == str(year):
            url = rec["files"][0]
            return fetch(url, paths.RAW / "worldpop" / url.rsplit("/", 1)[-1])
    raise LookupError(f"no WorldPop {dataset} raster for {iso3} {year}")
