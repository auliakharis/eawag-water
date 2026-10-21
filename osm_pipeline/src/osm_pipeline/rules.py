"""Declarative classification: a Category is an ordered list of TypeRules plus ordered exclusions.

A feature gets the type of the first TypeRule that matches and the first exclusion reason that fires. Every candidate is
kept in the output with its verdict, so exclusions stay auditable. Category-specific attributes (e.g. JMP / WHO
classes) are derived per candidate by `Category.derive`; what the tags do not state is `undetermined`.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from water_core.columns import Table
from water_core.dedup import Strategy
from water_core.drinking_water import FeatureType, Layer

from .tags import LIFECYCLE_PREFIXES, Sel, Tags, lifecycle_views, normalise, reverse_aliases, sel


@dataclass(frozen=True)
class TypeRule:
    type: FeatureType
    selectors: tuple[Sel, ...]  # any of them matches ...
    when: Callable[[Tags], bool] = lambda tags: True  # ... if this holds too

    @property
    def name(self) -> str:
        return self.type.value

    @property
    def layer(self) -> Layer:
        return self.type.layer

    def match(self, tags: Tags) -> Sel | None:
        for s in self.selectors:
            if s(tags):
                return s if self.when(tags) else None
        return None


Exclusion = Callable[[Tags, TypeRule], str | None]  # reason, or None to keep
VERDICT = ["feature_type", "layer", "matched", "included", "reason", "name"]  # Category.classify keys before attributes


@dataclass
class Category:
    name: str
    table: type[Table]  # output columns, from water_core plus the OSM source columns
    feature_types: list[TypeRule]  # first match wins
    exclusions: list[Exclusion]  # first reason wins
    derive: Callable[[Tags, TypeRule, Sel], dict[str, str | None]] | None = None  # -> {attribute column: value}
    keys: list[str] = field(default_factory=list)  # OSM keys the rules read (discover looks for their typos)
    dedup: list[Strategy] = field(default_factory=list)  # strategies applied to included features

    def __post_init__(self):
        self._ft_keys = [frozenset(s.key for s in ft.selectors) for ft in self.feature_types]
        self._keys = frozenset().union(*self._ft_keys)

    @property
    def columns(self) -> list[str]:
        return VERDICT + [c.name for c in self.table.columns("attributes")]

    def _match(self, tags: Tags) -> tuple[TypeRule, Sel] | tuple[None, None]:
        present = self._keys.intersection(tags)
        for ft, keys in zip(self.feature_types, self._ft_keys, strict=True):
            if not keys.isdisjoint(present) and (hit := ft.match(tags)):
                return ft, hit
        return None, None

    def classify(self, raw: dict[str, str]) -> dict | None:
        """Verdict, name and attributes (keys: `columns`), or None if no feature type matches."""
        tags = normalise(raw)
        (ft, hit), stage, views = self._match(tags), None, lifecycle_views(tags)
        while ft is None and (view := next(views, None)):  # else as it was when active, e.g. disused:amenity=*
            stage, old = view
            ft, hit = self._match(old)
        if ft is None:
            return None
        reason = f"lifecycle:{stage}" if stage else next((r for ex in self.exclusions if (r := ex(tags, ft))), None)
        verdict = (ft.name, ft.layer, str(hit), reason is None, reason, tags.get("name"))
        return dict(zip(VERDICT, verdict, strict=True)) | (self.derive(tags, ft, hit) if self.derive else {})

    def selectors(self) -> list[Sel]:
        """Everything a backend must extract: selectors, their raw spellings and lifecycle variants."""
        base = {s for ft in self.feature_types for s in ft.selectors}
        out = set(base)
        for s in base:
            for v in s.values or [None]:
                out |= {sel(k, *([v2] if v2 else [])) for k, v2 in reverse_aliases(s.key, v)}
            out |= {Sel(f"{p}:{s.key}", s.values) for p in LIFECYCLE_PREFIXES}
        return sorted(out, key=str)
