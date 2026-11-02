"""Alias candidates (typos, wrong keys, odd spellings) for review; accepted rows go into tags.py by hand.

Counts come from the full source, not the prefilter, which would have dropped the misspellings.
"""

import difflib
from pathlib import Path

import pandas as pd

from water_core.utils import digest, fingerprint, stem, timed

from . import pbf
from .config import Context
from .rules import Category
from .tags import KEY_ALIASES, LIFECYCLE_PREFIXES, TAG_ALIASES, VALUE_ALIASES


def _squash(s: str) -> str:
    return s.lower().replace(" ", "").replace("-", "").replace("_", "")


def _close(word: str, pool: dict[str, int], cutoff: float) -> list[tuple[str, float]]:
    hits = difflib.get_close_matches(word, pool, n=20, cutoff=cutoff)
    hits += [p for p in pool if _squash(p) == _squash(word) and p not in hits]
    return [(h, difflib.SequenceMatcher(None, word, h).ratio()) for h in hits if h != word]


def discover(ctx: Context, category: Category, cutoff: float = 0.8) -> Path:
    sels = {s for ft in category.feature_types for s in ft.selectors}
    canon_keys = sorted({s.key for s in sels} | set(category.keys))
    canon_values: dict[str, set[str]] = {}
    for s in sels:
        if s.values:
            canon_values.setdefault(s.key, set()).update(s.values)
    exprs = ["*", *(f"{k}=*" for k in sorted(canon_values))]
    inventory = ctx.cache / f"{stem(ctx.pbf)}_tags_{digest(fingerprint(ctx.pbf), *exprs)}.tsv"
    with timed(f"tag counts of {ctx.pbf.name}"):
        counts = pbf.tags_count(ctx.pbf, inventory, exprs)
    keys, values = counts[counts.value.isna()], counts[counts.value.notna()]
    known_values = {(k, v) for k, vs in VALUE_ALIASES.items() for v in vs} | set(TAG_ALIASES)

    key_n = dict(zip(keys.key, keys.n, strict=True))
    rows = [
        {"kind": "key", "raw": h, "suggest": k, "n": key_n[h], "similarity": r, "known": h in KEY_ALIASES}
        for k in canon_keys
        for h, r in _close(k, key_n, cutoff)
        if h not in canon_keys and h.split(":")[0] not in LIFECYCLE_PREFIXES and ":" not in h.removeprefix(k)
    ]
    for k, canon in canon_values.items():
        v = values[values.key == k]
        pool = dict(zip(v.value, v.n, strict=True))
        rows += [
            {"kind": f"value of {k}", "raw": h, "suggest": c, "n": pool[h], "similarity": r, "known": (k, h) in known_values}
            for c in sorted(canon)
            for h, r in _close(c, pool, cutoff)
            if h not in canon
        ]  # fmt: skip
    out = ctx.outputs(category.name) / "alias_candidates.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    table = pd.DataFrame(rows, columns=["kind", "raw", "suggest", "n", "similarity", "known"])
    table.drop_duplicates(["kind", "raw"]).sort_values(["known", "n"], ascending=[True, False]).to_csv(out, index=False)
    return out
