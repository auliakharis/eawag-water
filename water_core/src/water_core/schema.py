"""The output schema: every column of every dataset, as tables (`columns.Table`) built from the vocabularies.

A group is a table; `Record` combines the groups every dataset has, a category table adds its type and attributes
(`DrinkingWater`), and each source adds its own columns (e.g. OSM `matched`). All but the source's own columns are
shared, so the datasets of different sources concatenate into one table (`merge_pipeline`).
"""

import pandas as pd

from .columns import Column, Table
from .drinking_water import Availability, FeatureType, JmpClass, JmpSource, Layer, Potable
from .who import COMPONENTS, Who

DATE = r"\d{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?)?"  # ISO 8601, as precise as stated: 2024, 2024-05, 2024-05-17


class Identity(Table, group="identity"):
    source = Column("str", "dataset the record comes from, e.g. osm, wpdx", nullable=False, pattern=r"[a-z][a-z0-9_]*")
    feature_id = Column("str", "<source>:<id in the source>, unique across sources, e.g. osm:node/4988194799",
                        nullable=False, unique=True)  # fmt: skip
    name = Column("str", "name as recorded; empty if none")
    observed = Column("str", "date the record was last surveyed or checked, as stated (e.g. a report date, OSM "
                      "check_date); empty if not stated", pattern=DATE)  # fmt: skip


class Location(Table, group="location"):
    country = Column("str", "ISO 3166-1 alpha-2; empty outside the regions")
    region = Column("str", "ISO 3166-2; <cc>-r<relation> without ISO code; <cc> / <cc>-rest where admin_level 4 is "
                    "missing")  # fmt: skip
    lon = Column("float64", "representative point (inside the geometry), WGS84")
    lat = Column("float64", "representative point (inside the geometry), WGS84")


class Status(Table, group="status"):
    kept = Column("bool", "analysis set: included and not a duplicate", nullable=False)
    included = Column("bool", "passed every exclusion rule", nullable=False)
    reason = Column("str", "first exclusion rule that fired, e.g. drinking_water=no, lifecycle:disused")
    duplicate_of = Column("str", "feature_id of the representative if this is a duplicate (possibly of another source)")
    dup_rule = Column("str", "dedup strategy that linked it: contained, overlap_*, near_*m; across sources "
                      "cross_source_near_*m[_extra]")  # fmt: skip


class Raw(Table, group="source"):
    raw = Column("str", "the record as the source states it, a JSON object (OSM: its tags, without GDAL metadata "
                 "tags such as source, note, fixme, ele)", nullable=False)  # fmt: skip


class Geometry(Table, group="geometry"):
    geometry = Column("geometry", "WGS84 (EPSG:4326); Point, LineString, Polygon or MultiPolygon")


class Record(Identity, Location, Status, Raw, Geometry):
    """Columns every dataset has; a category table adds `feature_type` and `layer`."""

    @classmethod
    def invariants(cls, df: pd.DataFrame) -> list[str]:
        out = super().invariants(df)
        if (df.feature_id.str.partition(":")[0] != df.source).any():
            out.append("feature_id: not prefixed with its source")
        if (df.kept != (df.included & df.duplicate_of.isna())).any():
            out.append("kept: not included and not a duplicate")
        return out


class DrinkingWaterType(Table, group="identity"):
    feature_type = Column("str", "what the object is", values=FeatureType, nullable=False)
    layer = Column("str", "access point or supply infrastructure", values=Layer, nullable=False)


def _attribute(description: str, values, **kwargs) -> Column:
    """A closed attribute: its vocabulary or a `Marker`."""
    return Column("str", description, values=values, markers=True, nullable=False, **kwargs)


def _who(component: Who) -> Column:
    codes = [c for c in Who if c.component == component]
    return _attribute(f"WHO system-template codes: {COMPONENTS[component]}", codes, multi=True)


class DrinkingWater(DrinkingWaterType, Record):
    potable = _attribute("drinking water as stated (or by the definition of the record's type)", Potable)
    jmp_source = _attribute("JMP source category at the point of collection (access points)", JmpSource)
    jmp_class = _attribute("JMP ladder class of the source", JmpClass)
    who_source, who_intake, who_abstraction, who_treatment, who_distribution, who_household = map(_who, COMPONENTS)
    availability = _attribute("JMP 3b availability as stated", Availability)
    evidence = Column("str", "source fields behind each attribute, e.g. 'source: man_made=borehole; who: pump=manual'")

    @classmethod
    def invariants(cls, df: pd.DataFrame) -> list[str]:
        layer = df.feature_type.map({t.value: t.layer.value for t in FeatureType})
        return super().invariants(df) + (["layer: not the layer of feature_type"] if (layer != df.layer).any() else [])
