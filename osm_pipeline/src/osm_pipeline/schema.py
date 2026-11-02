"""The OSM output tables: the shared tables of `water_core.schema` plus the OSM source columns."""

from water_core.columns import Column, Table
from water_core.schema import DrinkingWater


class OsmColumns(Table, group="source"):
    matched = Column("str", "selector that pulled the object in, e.g. amenity=fountain", nullable=False)


class OsmDrinkingWater(OsmColumns, DrinkingWater):
    pass
