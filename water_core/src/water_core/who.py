"""WHO drinking-water system template. A code is a `Who` member; `Who.D_4 | Who.D_5` means one of them. A component
letter or group (`Who.A`, `Who.T_5`) means the type within it is unknown. `columns` turns a record's codes into the
`who_*` column values: `;` between codes, `/` between alternatives (`A.2/A.4;A.11`).
"""

import re
from collections.abc import Iterable
from enum import StrEnum, auto

from .columns import Marker


class Who(StrEnum):
    @staticmethod
    def _generate_next_value_(name: str, start, count, last_values) -> str:
        return name.replace("_", ".")

    def __new__(cls, value: str, label: str):
        obj = str.__new__(cls, value)
        obj._value_, obj.label = value, label
        return obj

    def __or__(self, other: "Code") -> frozenset["Who"]:
        return frozenset({self}) | (other if isinstance(other, frozenset) else {other})

    @property
    def component(self) -> "Who":
        return Who(self.value[0])

    @property
    def key(self) -> tuple[int, ...]:
        return tuple(int(n) for n in re.findall(r"\d+", self.value))

    S = auto(), "Source, type unknown"
    S_1 = auto(), "Rainwater"
    S_2 = auto(), "Groundwater"
    S_3 = auto(), "Spring water"
    S_4 = auto(), "Rivers and streams"
    S_5 = auto(), "Ponds, lakes, and reservoirs"
    S_6 = auto(), "Brackish water, seawater"
    I = auto(), "Intake, type unknown"  # noqa: E741
    I_1 = auto(), "Roof water collection system"
    I_2 = auto(), "Rainwater catchment dam"
    I_3 = auto(), "Sand/subsurface storage dam"
    I_4 = auto(), "Protected spring intake"
    I_5 = auto(), "Protected dug well"
    I_6 = auto(), "Protected borehole"
    I_7 = auto(), "River and lake water intake"
    I_8 = auto(), "Riverbank filtration"
    I_9 = auto(), "Seawater intake"
    A = auto(), "Abstraction, type unknown"
    A_1 = auto(), "Hydraulic ram pump"
    A_2 = auto(), "Piston/plunger suction pump"
    A_3 = auto(), "Direct action pump"
    A_4 = auto(), "Piston pump; deep well pump"
    A_5 = auto(), "Progressive cavity pump; helical rotor pump"
    A_6 = auto(), "Diaphragm pump"
    A_7 = auto(), "Rope and washer pump"
    A_8 = auto(), "Radial flow pump"
    A_9 = auto(), "Axial flow pump"
    A_10 = auto(), "Gravity"
    A_11 = auto(), "Human powered"
    A_12 = auto(), "Wind"
    A_13 = auto(), "Solar"
    A_14 = auto(), "Electric"
    A_15 = auto(), "Internal combustion engine"
    T = auto(), "Treatment, type unknown"
    T_1 = auto(), "Clarification"
    T_1_1 = auto(), "Roughing filtration"
    T_1_2 = auto(), "Rapid sand filtration"
    T_1_3 = auto(), "Microfiltration"
    T_1_4 = auto(), "Coagulation/flocculation/sedimentation"
    T_1_5 = auto(), "Coagulation/flocculation/filtration"
    T_2 = auto(), "Removal/inactivation of microorganisms"
    T_2_1 = auto(), "Chlorination"
    T_2_2 = auto(), "On-site electrochlorination"
    T_2_3 = auto(), "Ultraviolet (UV) light disinfection"
    T_2_4 = auto(), "Slow sand filtration"
    T_2_5 = auto(), "Ultrafiltration"
    T_2_6 = auto(), "Pasteurization"
    T_3 = auto(), "Treatments for geogenic contaminants"
    T_3_1 = auto(), "Fluoride removal methods"
    T_3_2 = auto(), "Arsenic removal methods"
    T_4 = auto(), "Treatments for organic/inorganic contaminants"
    T_4_1 = auto(), "Activated carbon"
    T_4_2 = auto(), "Ozonation"
    T_4_3 = auto(), "Nanofiltration"
    T_5 = auto(), "Desalination"
    T_5_1 = auto(), "Membrane distillation"
    T_5_2 = auto(), "Reverse osmosis"
    D = auto(), "Distribution, type unknown"
    D_1 = auto(), "Jerry cans"
    D_2 = auto(), "Water vendors"
    D_3 = auto(), "Water kiosk"
    D_4 = auto(), "Small public and community distribution system"
    D_5 = auto(), "Centralized distribution systems"
    D_6 = auto(), "Storage tanks or reservoirs"
    H = auto(), "Household treatment and storage, type unknown"
    H_1 = auto(), "Storage tanks or reservoirs"
    H_2 = auto(), "Ceramic filtration"
    H_3 = auto(), "Ultrafiltration"
    H_4 = auto(), "Chemical disinfection"
    H_5 = auto(), "Boiling"
    H_6 = auto(), "Pasteurization"
    H_7 = auto(), "Biosand filtration"
    H_8 = auto(), "Ultraviolet light disinfection"
    H_9 = auto(), "Solar water disinfection"
    H_10 = auto(), "Fluoride removal filters"
    H_11 = auto(), "Arsenic removal filters"


Code = Who | frozenset[Who]  # a frozenset: one of these
COMPONENTS = {Who.S: "source", Who.I: "intake", Who.A: "abstraction", Who.T: "treatment", Who.D: "distribution",
              Who.H: "household"}  # fmt: skip


def _members(code: Code) -> frozenset[Who]:
    return code if isinstance(code, frozenset) else frozenset({code})


def _within(code: Who, group: Who) -> bool:
    return code.value.startswith(group.value + ".")


def _vague(code: Code, codes: set[Code]) -> bool:
    """A group with a more specific code present (`A` + `A.2/A.4` -> `A.2/A.4`), or alternatives one of which (or a
    code within it) is present (`S.4/S.5` + `S.4` -> `S.4`)."""
    singles = {c for c in codes if not isinstance(c, frozenset)}
    if isinstance(code, frozenset):
        return any(s == m or _within(s, m) for m in code for s in singles)
    return any(_within(m, code) for c in codes for m in _members(c))


def columns(codes: Iterable[Code]) -> dict[str, str]:
    """{component name: column value} of a record's codes; `undetermined` where it has none."""
    codes = set(codes)
    kept = sorted((c for c in codes if not _vague(c, codes)), key=lambda c: min(m.key for m in _members(c)))
    text = {c: "/".join(sorted(_members(c), key=lambda m: m.key)) for c in kept}
    return {
        name: ";".join(t for c, t in text.items() if t[0] == component) or Marker.undetermined
        for component, name in COMPONENTS.items()
    }
