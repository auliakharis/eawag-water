"""The merge's own table: pairs of kept records of different sources not flagged (too far apart, or extras refused),
listed for review."""

from water_core.columns import Column, Table
from water_core.drinking_water import FeatureType

SOURCE = r"[a-z][a-z0-9_]*"


class Candidate(Table, group="identity"):
    """a: the record of the better-ranked source (`config.SOURCES`)."""

    feature_id_a = Column("str", "feature_id of record a", nullable=False)
    feature_id_b = Column("str", "feature_id of record b", nullable=False)
    source_a = Column("str", "source of record a", nullable=False, pattern=SOURCE)
    source_b = Column("str", "source of record b", nullable=False, pattern=SOURCE)
    feature_type_a = Column("str", "feature_type of record a", values=FeatureType, nullable=False)
    feature_type_b = Column("str", "feature_type of record b", values=FeatureType, nullable=False)
    distance_m = Column("float64", "geodesic distance between the representative points", nullable=False)
