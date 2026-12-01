import numpy as np
import pandas as pd
import pytest

from popserved import jmp_rules

YEARS = list(range(2000, 2016))


def series(years, values):
    return pd.Series(jmp_rules.estimate_series(years, values, YEARS), index=YEARS)


def test_regression_when_span_at_least_five_years():
    # methodology Figure 2: points 2008-2014, OLS inside, +-2 extrapolation, 4-year extension
    s = series([2008, 2011, 2014], [40, 46, 52])
    assert s[2011] == pytest.approx(46)
    assert s[2015] == pytest.approx(54)            # extrapolated (slope 2/yr)
    assert s[2006] == pytest.approx(36)            # extrapolated back 2 years
    assert s[2002] == pytest.approx(36)            # extended 4 more years at the edge value
    assert np.isnan(s[2001])


def test_average_when_span_below_five_years():
    s = series([2004, 2005, 2007], [50, 52, 60])
    assert s[2004] == pytest.approx(54)
    assert s[2009] == pytest.approx(54)            # extrapolated as constant
    assert s[2013] == pytest.approx(54)            # extended
    assert np.isnan(s[2014])


def test_single_point_not_extrapolated_only_extended():
    # methodology Figure 6: 2007 point extended to 2003-2011
    s = series([2007], [30])
    assert s[2003] == pytest.approx(30) and s[2011] == pytest.approx(30)
    assert np.isnan(s[2002]) and np.isnan(s[2012])


def test_sticky_extension_near_bounds_and_clamping():
    s = series([2001, 2004, 2007], [99.0, 99.5, 100.4])
    assert s.max() <= 100
    assert s[2015] == pytest.approx(s[2009])       # >= 99.5 extended indefinitely
    low = series([2005, 2010], [1.0, 0.2])
    assert (low >= 0).all() or low.isna().any()


def _points(rows):
    return pd.DataFrame(rows, columns=["service", "var", "area", "year", "value"]).assign(used=True)


def test_estimate_country_water_ladder_consistency():
    pts = _points([
        ("w", "imp", "u", 2010, 90), ("w", "imp", "u", 2020, 95),
        ("w", "imp", "r", 2010, 50), ("w", "imp", "r", 2020, 60),
        ("w", "pip", "u", 2010, 70), ("w", "pip", "u", 2020, 75),
        ("w", "pip", "r", 2015, 10),
        ("w", "ns", "r", 2010, 20), ("w", "ns", "r", 2020, 15), ("w", "ns", "u", 2015, 1),
        ("w", "30min", "u", 2015, 95), ("w", "30min", "r", 2015, 80),
        ("w", "premises", "u", 2015, 80), ("w", "premises", "r", 2015, 30),
        ("w", "available", "u", 2015, 90), ("w", "quality", "u", 2015, 85),
    ])
    pop = pd.DataFrame({"year": range(2000, 2025), "pct_urban": 40.0})
    est = jmp_rules.estimate_country(pts, pop, services=("w",))
    u = est[est.area == "u"].set_index("year")
    t = est[est.area == "t"].set_index("year")
    # ladder sums to 100
    ladder = u["wat_basal"] + u["wat_lim"] + u["wat_unimp"] + u["wat_ns"]
    assert np.allclose(ladder.dropna(), 100)
    # piped never exceeds improved and is extended across all improved years
    both = u[["wat_pip", "wat_imp"]].dropna()
    assert (both["wat_pip"] <= both["wat_imp"] + 1e-9).all()
    assert u["wat_pip"].notna().sum() == u["wat_imp"].notna().sum()
    # safely managed = min of the three elements (urban has all three)
    sm = np.fmin(np.fmin(u["wat_imp_prem"], u["wat_imp_av"]), u["wat_imp_qual"])
    assert np.allclose(u["wat_sm"], sm, equal_nan=True)
    # rural has no quality data -> no safely managed estimate
    assert est[est.area == "r"]["wat_sm"].isna().all()
    # national = population-weighted urban/rural
    r = est[est.area == "r"].set_index("year")
    assert t.loc[2018, "wat_imp"] == pytest.approx(0.4 * u.loc[2018, "wat_imp"] + 0.6 * r.loc[2018, "wat_imp"])
