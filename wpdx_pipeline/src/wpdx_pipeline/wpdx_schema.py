"""WPdx's extension of the production table; OSM's `matched` is not shared."""

from water_core.columns import Column, Table
from water_core.schema import DrinkingWater


class WpdxColumns(Table, group="source"):
    wpdx_record = Column(
        "str",
        "Complete original WPdx CSV record as JSON, including published derivations and export identifiers",
        nullable=False,
    )


class WpdxDrinkingWater(WpdxColumns, DrinkingWater):
    """The 28 shared columns plus WPdx's lossless record, in production group order."""


WPDX_NAMES = [column.name for column in WpdxDrinkingWater.columns()]
