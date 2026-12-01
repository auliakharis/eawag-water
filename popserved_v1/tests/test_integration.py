"""Integration checks against downloaded public data; skipped when data/raw is not populated."""

import pytest

from popserved import paths

WORLD = paths.RAW / "jmp" / "JMP_2025_WLD_household.xlsx"
KEN = paths.RAW / "jmp" / "country" / "JMP_2025_KEN_household.xlsx"
COL = paths.RAW / "jmp" / "country" / "JMP_2025_COL_household.xlsx"
WPP = paths.RAW / "wpp" / "WPP2024_TotalPopulationBySex.csv.gz"
MODEL = paths.PROCESSED / "KEN" / "model_water_2024" / "meta.json"

needs_world = pytest.mark.skipif(not WORLD.exists(), reason="run `popserved download` first")


@needs_world
def test_country_table_ladders_and_headlines():
    from popserved import served
    from popserved.ingest import jmp
    world = jmp.read_estimates(WORLD)
    ps = served.population_served(world)
    assert served.check_ladders(ps).empty
    sw = ps[(ps.year == 2024) & (ps.area == "total") & (ps.indicator == "surface_water") & (ps.service == "water")]
    assert 0.09e9 < sw.population.sum() < 0.11e9      # JMP headline: 106 million


@needs_world
@pytest.mark.skipif(not KEN.exists(), reason="Kenya country file not downloaded")
def test_rules_reproduce_kenya():
    from popserved import validation
    from popserved.ingest import jmp
    res = validation.validate_rules([KEN], jmp.read_estimates(WORLD), variables=["wat_basal", "wat_ns", "san_basal"])
    assert (res.only_published == 0).all()
    assert res.max_abs_err.max() < 0.6


@pytest.mark.skipif(not MODEL.exists(), reason="run scripts/kenya_case_study.py first")
def test_query_nairobi_circle():
    from popserved import query
    q = query.served_within(query.load_model("KEN", 2024), lon=36.822, lat=-1.286, radius_km=10).set_index("rung")
    assert 2.5e6 < q.loc["total", "population"] < 4e6
    assert q.loc["at_least_basic", "pct"] > 90


@pytest.mark.skipif(not KEN.exists(), reason="Kenya country file not downloaded")
def test_survey_sheet_reads_hygiene_labels():
    from popserved.ingest import jmp
    rows = jmp.read_survey_sheet(KEN, "Hygiene Data")
    hit = rows[(rows.survey == "KEN_2014_DHS") & (rows.label == "Observed handwashing facility")]
    assert hit.set_index("area")["value"].to_dict() == pytest.approx({"u": 42.42514, "r": 25.74982, "t": 31.49712})
    assert hit["group"].eq("Handwashing facility").all()


@pytest.mark.skipif(not COL.exists(), reason="Colombia country file not downloaded")
def test_spanish_workbook_reads_in_english():
    from popserved.ingest import jmp
    labels = jmp.read_label_crosswalk(COL, sheet="Water Data")
    assert "Tap water" in set(labels["jmp_level1"]) and "pila publica" in set(labels["label"])  # survey wording kept
    assert jmp.read_country_population(COL)["year"].min() == 1990
    assert "Data used for estimates" in set(jmp.read_survey_sheet(COL, "Water Data")["section"])


@pytest.mark.skipif(not WPP.exists(), reason="WPP file not downloaded")
def test_wpp_countries_sum_to_world():
    from popserved.ingest import un
    wpp = un.read_wpp_population(WPP)
    countries = wpp[wpp["iso3"].notna()].groupby("year")["population"].sum()
    world = wpp[wpp["iso3"].isna()].set_index("year")["population"]
    assert (countries - world).abs().max() < 1e4 and wpp["iso3"].nunique() == 237
