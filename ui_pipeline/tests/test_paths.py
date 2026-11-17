"""paths.yaml: the default file reproduces the $WATER_DATA layout; overrides, fallbacks and mistakes."""

import pytest

from ui_pipeline import paths
from water_core.config import REPO, Data, area

AFRICA = area("africa")


def test_default_layout(tmp_path, monkeypatch):
    monkeypatch.setenv("WATER_DATA", str(tmp_path))
    data, p = Data.from_env(), paths.load(AFRICA)
    assert p.root == data.root
    assert p.inputs["water"] == data.features("merged", "africa", "drinking_water")  # neither exists: the first
    assert p.inputs["jmp"] == data.root / "jmp" / "JMP_WASH_HH_2025_by_country.xlsx"
    assert p.inputs["vlm"] == data.root / "vlm_results.csv"
    assert (p.out, p.cache) == (data.derived("ui") / "africa", data.derived("ui") / "cache" / "africa")
    (data.regions("world")).parent.mkdir(parents=True)
    data.regions("world").touch()  # only the world's regions: the fallback
    assert paths.load(AFRICA).inputs["regions"] == data.regions("world")
    monkeypatch.delenv("WATER_DATA")
    assert paths.load(AFRICA).root == (REPO / "data").resolve()


def test_custom_file(tmp_path, monkeypatch):
    f = tmp_path / "p.yaml"
    f.write_text("""root: data
inputs:
  water: w_{area}.parquet
  regions: /abs/r.parquet
  hrsl: h
  smod: s
  ghs_pop: g
  jmp: ${JMP_FILE}
  vlm:
outputs:
  map: ~/out/{area}
  cache: c
""")
    monkeypatch.setenv("JMP_FILE", "/x/jmp.xlsx")
    monkeypatch.setenv("HOME", str(tmp_path))
    p = paths.load(AFRICA, f)
    assert p.root == tmp_path / "data"  # relative to the file
    assert p.inputs["water"] == tmp_path / "data" / "w_africa.parquet"
    assert str(p.inputs["regions"]) == "/abs/r.parquet" and str(p.inputs["jmp"]) == "/x/jmp.xlsx"
    assert "vlm" not in p.inputs and "names" not in p.inputs  # optional, off
    assert p.out == tmp_path / "out" / "africa"
    monkeypatch.setenv("UI_PATHS", str(f))
    assert paths.load(AFRICA).file == f


@pytest.mark.parametrize("text, message", [
    ("inputs: {}\noutputs: {}", "inputs.water missing"),
    ("inputs: {wter: x}\noutputs: {}", "unknown inputs.wter"),
    ("root: ${NOPE_UNSET}\ninputs: {water: a, regions: a, hrsl: a, smod: a, ghs_pop: a, jmp: a}\n"
     "outputs: {map: a, cache: a}", "NOPE_UNSET is not set"),
    ("inputs: {water: {area}.parquet}", "not valid YAML"),
])  # fmt: skip
def test_mistakes(tmp_path, text, message):
    f = tmp_path / "p.yaml"
    f.write_text(text)
    with pytest.raises(SystemExit, match=message):
        paths.load(AFRICA, f)
    with pytest.raises(SystemExit, match="not found"):
        paths.load(AFRICA, tmp_path / "missing.yaml")
