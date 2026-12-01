"""Where the inputs and outputs are: read from a YAML file (default ui_pipeline/paths.yaml, else $UI_PATHS or
--paths), so another data layout needs no code change. The file's own comments describe its format."""

import os
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from water_core.config import Area

DEFAULT = Path(__file__).resolve().parents[2] / "paths.yaml"
REQUIRED = ("water", "regions", "hrsl", "smod", "ghs_pop", "jmp")
OPTIONAL = ("names", "vlm", "friction", "hazard")  # the pipeline runs without them
OUTPUTS = ("map", "cache")
_VAR = re.compile(r"\$\{(\w+)(?::-([^}]*))?\}")


@dataclass(frozen=True)
class Paths:
    file: Path  # the YAML they come from
    root: Path
    inputs: dict[str, Path]
    out: Path  # the map's files
    cache: Path

    def describe(self) -> dict[str, str]:
        return {k: str(v) for k, v in self.inputs.items()} | {"out": str(self.out), "cache": str(self.cache)}


def expand(s: str) -> str:
    """${VAR} and ${VAR:-default} (unset or empty: the default; no default: an error), then ~."""

    def var(m: re.Match) -> str:
        if value := os.environ.get(m[1]):
            return value
        if m[2] is None:
            raise ValueError(f"environment variable {m[1]} is not set (or write ${{{m[1]}:-default}})")
        return m[2]

    return os.path.expanduser(_VAR.sub(var, s))


def resolve(root: Path, entry, area: str) -> Path:
    """One entry: a path, or a list of candidates (the first that exists, else the first)."""
    candidates = [entry] if isinstance(entry, str) else entry
    if not candidates or not all(isinstance(c, str) for c in candidates):
        raise ValueError(f"expected a path or a list of paths, got {entry!r}")
    paths = [root / expand(c).format(area=area) for c in candidates]  # an absolute path replaces root
    return next((p for p in paths if p.exists()), paths[0])


def load(area: Area, file: str | Path | None = None) -> Paths:
    file = Path(file or os.environ.get("UI_PATHS") or DEFAULT).expanduser().resolve()
    if not file.is_file():
        raise SystemExit(f"paths file {file} not found (--paths FILE or $UI_PATHS)")
    try:
        doc = yaml.safe_load(file.read_text()) or {}
    except yaml.YAMLError as e:
        raise SystemExit(f"{file} is not valid YAML: {e}") from None
    inputs, outputs = doc.get("inputs") or {}, doc.get("outputs") or {}
    problems = [f"inputs.{k} missing" for k in REQUIRED if inputs.get(k) is None]
    problems += [f"outputs.{k} missing" for k in OUTPUTS if outputs.get(k) is None]
    problems += [f"unknown inputs.{k}" for k in inputs if k not in REQUIRED + OPTIONAL]
    problems += [f"unknown outputs.{k}" for k in outputs if k not in OUTPUTS]
    problems += [f"unknown key {k}" for k in doc if k not in ("root", "inputs", "outputs")]
    if problems:
        raise SystemExit(f"{file}: {'; '.join(problems)}")
    try:
        root = (file.parent / expand(str(doc.get("root") or "${WATER_DATA:-../data}"))).resolve()
        resolved = {k: resolve(root, v, area.name) for k, v in inputs.items() if v is not None}
        out, cache = (resolve(root, outputs[k], area.name) for k in OUTPUTS)
    except (ValueError, KeyError, IndexError) as e:
        raise SystemExit(f"{file}: {e}") from None
    return Paths(file, root, resolved, out, cache)
