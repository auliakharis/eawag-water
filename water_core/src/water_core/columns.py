"""How a table is declared, SQLAlchemy style: a class of `Column`s; tables combine by inheritance (the tables:
`schema`). Columns are ordered by group, then by definition; `Table.conform` validates a frame before every write.
"""

import re
from collections.abc import Iterable
from enum import StrEnum, auto

import pandas as pd

GROUPS = ("identity", "attributes", "location", "status", "source", "geometry")


class Marker(StrEnum):
    """Values every attribute column takes besides its vocabulary."""

    undetermined = auto()  # not stated
    conflicting = auto()  # contradicting statements
    not_applicable = auto()


class Column:
    def __init__(
        self,
        dtype: str,
        description: str,
        *,
        values: Iterable[StrEnum] | None = None,  # closed set: an enum or its members (None: free text)
        markers: bool = False,  # also takes the `Marker` values
        multi: bool = False,  # several values per cell, `;`-separated, `/` between alternatives
        pattern: str | None = None,  # regex every value matches
        nullable: bool = True,
        unique: bool = False,
    ):
        self.dtype, self.description, self.multi, self.pattern = dtype, description, multi, pattern
        self.values = None if values is None else tuple(map(str, [*values, *(Marker if markers else ())]))
        self.nullable, self.unique, self.group = nullable, unique, None  # group: set by the declaring table

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name

    def problems(self, s: pd.Series) -> list[str]:
        out = []
        if not self.nullable and s.isna().any():
            out.append(f"{self.name}: {s.isna().sum()} missing values")
        if self.unique and s.duplicated().any():
            out.append(f"{self.name}: not unique, e.g. {s[s.duplicated()].iloc[0]!r}")
        if self.values is not None:
            allowed = set(self.values)
            split = (lambda v: v.replace("/", ";").split(";")) if self.multi else (lambda v: [v])
            if bad := [v for v in s.dropna().unique() if not set(split(v)) <= allowed]:
                out.append(f"{self.name}: values outside {self.values}: {bad[:5]}")
        if self.pattern is not None:
            values = s.dropna().unique()
            if bad := [v for v in values if not re.fullmatch(self.pattern, str(v))]:
                out.append(f"{self.name}: values not matching {self.pattern}: {bad[:5]}")
        return out


class Table:
    """Columns declared in a table belong to its group: `class Location(Table, group="location")`."""

    def __init_subclass__(cls, group: str = "attributes", **kwargs):
        super().__init_subclass__(**kwargs)
        assert group in GROUPS, group
        for c in vars(cls).values():
            if isinstance(c, Column):
                c.group = group

    @classmethod
    def columns(cls, group: str | None = None) -> list[Column]:
        cols: dict[str, Column] = {}
        for klass in reversed(cls.__mro__):  # base first; a subclass may redefine a column
            cols |= {c.name: c for c in vars(klass).values() if isinstance(c, Column)}
        ordered = sorted(cols.values(), key=lambda c: GROUPS.index(c.group))  # stable: definition order in a group
        return [c for c in ordered if group in (None, c.group)]

    @classmethod
    def invariants(cls, df: pd.DataFrame) -> list[str]:
        """Constraints across columns; a table extends its bases' (`super().invariants(df) + [...]`)."""
        return []

    @classmethod
    def conform(cls, df: pd.DataFrame) -> pd.DataFrame:
        """Order columns, apply dtypes, drop the index; raises on a missing column or a broken constraint."""
        cols = cls.columns()
        if missing := [c.name for c in cols if c.name not in df]:
            raise ValueError(f"{cls.__name__}: missing columns {missing}")
        if problems := [p for c in cols for p in c.problems(df[c.name])] or cls.invariants(df):
            raise ValueError(f"{cls.__name__}: " + "; ".join(problems))
        dtypes = {c.name: c.dtype for c in cols if c.dtype != "geometry"}
        return df[[c.name for c in cols]].astype(dtypes).reset_index(drop=True)

    @classmethod
    def describe(cls) -> pd.DataFrame:
        """The table as rows of group, column, dtype, description (closed sets list their values)."""
        rows = [
            (c.group, c.name, c.dtype, c.description + (f" [{', '.join(c.values)}]" if c.values else ""))
            for c in cls.columns()
        ]
        return pd.DataFrame(rows, columns=["group", "column", "dtype", "description"])
