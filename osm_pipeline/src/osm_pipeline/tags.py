"""Tag cleaning: case, typos, legacy spellings and lifecycle prefixes.

Every alias was reviewed by hand; `python -m osm_pipeline discover` proposes new candidates. Counts in comments.
"""

import functools
import re
from collections.abc import Iterator
from dataclasses import dataclass

from water_core.schema import DATE

Tags = dict[str, str]

# https://wiki.openstreetmap.org/wiki/Lifecycle_prefix, plus discouraged variants seen in the data
LIFECYCLE_PREFIXES = (
    "proposed", "planned", "construction",
    "disused", "abandoned", "ruins", "ruined",
    "demolished", "removed", "razed", "destroyed",
    "was", "former", "closed", "not",
)  # fmt: skip

# Keys stating when the object was last checked on the ground (wiki: Key:check_date, Key:survey:date)
OBSERVED = ("check_date", "survey:date")

# Values of these keys and their sub-keys are kept verbatim; all others are lower-cased
FREE_TEXT = {
    "name", "description", "note", "fixme", "inscription", "operator", "brand", "ref",
    "website", "url", "wikipedia", "wikidata", "wikimedia_commons", "image", "source",
    "addr", "contact", "opening_hours", "check_date",
}  # fmt: skip

# From `discover` on DACH (2026-10-04), Africa (2026-10-17) and South America (2026-10-20)
KEY_ALIASES: dict[str, str] = {
    "manmade": "man_made",  # 1
    "contents": "content",  # 18
    "man_mad": "man_made",  # 3 (South America)
}

VALUE_ALIASES: dict[str, dict[str, str]] = {
    "amenity": {"trinking water": "drinking_water", "waterpoint": "water_point"},
    "man_made": {
        "reservoir_coveredq": "reservoir_covered",
        "waterworks": "water_works",
        "drining_fountain": "drinking_fountain",
        "springbox": "spring_box",
        "well": "water_well",  # 12 (DACH), 25 (Africa)
        "water threadment": "water_works",  # 6
        "water_tank": "storage_tank",  # 556 (Africa), deprecated
    },
    "fountain": {"drinking_water": "drinking", "drinking_fountain": "drinking"},  # 17, 16
    "drinking_water": {
        "conditionel": "conditional",
        "unknow": "unknown",
        "yes;seasonal": "yes",
        "legal:yes": "yes",
    },
}

# Tags a deprecated value stood for, set if missing
IMPLIED_TAGS: dict[tuple[str, str], dict[str, str]] = {
    ("man_made", "water_tank"): {"content": "water"},
}

# Tags filed under the wrong key, applied if the target key is missing (same-key respellings: VALUE_ALIASES)
TAG_ALIASES: dict[tuple[str, str], tuple[str, str]] = {
    ("amenity", "water_tap"): ("man_made", "water_tap"),  # 14
    ("amenity", "well"): ("man_made", "water_well"),  # 10
    ("natural", "water_well"): ("man_made", "water_well"),  # 4
    ("man_made", "spring"): ("natural", "spring"),  # 14
    ("man_made", "fountain"): ("amenity", "fountain"),  # 4
    ("man_made", "water_fountain"): ("amenity", "fountain"),  # 5
}


def _free_text(key: str) -> bool:
    head = key.split(":", 1)[0]
    return head in FREE_TEXT or head.endswith("name")


@functools.cache
def _key(raw: str) -> tuple[str, bool, dict[str, str]]:
    """Canonical key, whether its values are free text, and its value aliases."""
    key = raw.strip()
    key = KEY_ALIASES.get(key.lower(), key)
    return key, _free_text(key), VALUE_ALIASES.get(key, {})


def normalise(raw: dict[str, str]) -> Tags:
    """Canonical tags: aliased keys, lower-cased and aliased values, legacy tags mapped; non-strings dropped."""
    tags: Tags = {}
    implied: list[dict[str, str]] = []
    for raw_key, value in raw.items():
        if not (isinstance(raw_key, str) and isinstance(value, str)):
            continue
        key, free_text, aliases = _key(raw_key)
        value = value.strip()
        if not free_text:
            value = value.lower()
            if value in aliases:
                if extra := IMPLIED_TAGS.get((key, value)):
                    implied.append(extra)
                value = aliases[value]
        tags.setdefault(key, value)  # a correctly spelled key wins over its alias
    for extra in implied:
        for k, v in extra.items():
            tags.setdefault(k, v)
    for (k, v), (k2, v2) in TAG_ALIASES.items():
        if tags.get(k) == v and k2 not in tags:
            tags[k2] = v2
    return tags


def observed(raw: dict[str, str]) -> str | None:
    """The latest ISO 8601 date the tags state the object was checked; other spellings are ignored."""
    tokens = [t.strip() for k in OBSERVED if isinstance(v := raw.get(k), str) for t in v.split(";")]
    return max((t for t in tokens if re.fullmatch(DATE, t)), default=None)


def lifecycle_views(tags: Tags) -> Iterator[tuple[str, Tags]]:
    """Yield (stage, tags as they were when active) for every lifecycle prefix present."""
    stages: dict[str, Tags] = {}
    for key, value in tags.items():
        prefix, _, base = key.partition(":")
        if prefix in LIFECYCLE_PREFIXES and base:
            stages.setdefault(prefix, {})[base] = value
    for stage, old in stages.items():
        yield stage, {**tags, **old}


def reverse_aliases(key: str, value: str | None) -> list[tuple[str, str | None]]:
    """Raw spellings that normalise to key(=value), so extraction also finds them."""
    out = [(k, value) for k, k2 in KEY_ALIASES.items() if k2 == key]
    out += [(key, v) for v, v2 in VALUE_ALIASES.get(key, {}).items() if value is not None and v2 == value]
    out += [(k, v) for (k, v), (k2, v2) in TAG_ALIASES.items() if k2 == key and value in (None, v2)]
    return out


@dataclass(frozen=True)
class Sel:
    """key=value selector; values=None matches any value. Multi-values (a;b) match token-wise. `types`: the object
    types (n, w, r) a prefilter keeps."""

    key: str
    values: frozenset[str] | None = None
    types: str = "nwr"

    def __call__(self, tags: Tags) -> bool:
        v = tags.get(self.key)
        if v is None or self.values is None:
            return v is not None
        return v in self.values or (";" in v and any(t.strip() in self.values for t in v.split(";")))

    def __str__(self) -> str:
        return self.key if self.values is None else f"{self.key}={','.join(sorted(self.values))}"


def sel(key: str, *values: str) -> Sel:
    return Sel(key, frozenset(values) or None)
