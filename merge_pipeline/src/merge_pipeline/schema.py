"""The merge's own tables: the merged records with their photo checks (`Merged`), and pairs of kept records of
different sources not flagged (too far apart, or extras refused), listed for review (`Candidate`)."""

from water_core.columns import Column, Table
from water_core.drinking_water import FeatureType
from water_core.schema import DrinkingWater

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


class Photo(Table, group="attributes"):
    """Photo checks of mWater records by a vision-language model, on the kept record they show (`photos.py`)."""

    photo_check = Column("str", "verdict over the record's photos: verified (one shows a water point) or flagged; "
                         "empty: no photo", values=["verified", "flagged"])  # fmt: skip
    photo_id = Column("str", "feature_id of the mWater record whose photo is shown (the most confident usable one)")
    photo_shows = Column("str", "what that photo shows (the model's class, e.g. 'tap / standpipe (public)')")
    photo_conf = Column("float64", "probability of that class")
    photo_refined = Column("str", "columns the photo filled because the record left them open, ';'-separated, "
                           "e.g. feature_type;jmp_source;jmp_class")  # fmt: skip


class Merged(DrinkingWater, Photo):
    """The merged table: the shared columns and the photo checks."""
