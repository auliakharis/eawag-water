// Values of the point attributes (water_core.drinking_water) and their colours.
export type Palette = Record<string, string>;

const GREY = "#9ca3af";
const PURPLE = "#8e44ad";

export const COLORS: Record<string, Palette> = {
  availability: {
    functional: "#1a9850",
    seasonal: "#f39c12",
    non_functional: "#d73027",
    undetermined: GREY,
    conflicting: PURPLE,
  },
  jmp_class: {
    improved: "#2563eb",
    unimproved: "#f59e0b",
    surface_water: "#8b5a2b",
    undetermined: GREY,
    conflicting: PURPLE,
    not_applicable: "#d1d5db",
  },
  feature_type: {
    water_well: "#2563eb",
    water_point: "#0891b2",
    water_tap: "#16a34a",
    drinking_water_point: "#65a30d",
    spring: "#14b8a6",
    fountain: "#a3a3a3",
    other_with_drinking_water: "#ca8a04",
    water_works: "#7c3aed",
    water_tower: "#c026d3",
    reservoir_covered: "#db2777",
    spring_box: "#0d9488",
    storage_tank: "#ea580c",
    reservoir: "#78716c",
  },
  source: { osm: "#7c3aed", wpdx: "#0891b2", mwater: "#ea580c" },
  // photo checks of mWater records (merge_pipeline.photos), on the point they show; no_photo: the tiles have none
  photo_check: { verified: "#16a34a", flagged: "#dc2626", no_photo: "#d1d5db" },
};
export const MISSING: Record<string, string> = { photo_check: "no_photo" }; // value of a point without the property

export const INFRASTRUCTURE = new Set(["water_works", "water_tower", "reservoir_covered", "spring_box", "storage_tank", "reservoir"]);

export const label = (v: string) => v.replaceAll("_", " ");

export const colorOf = (attr: string, v: string) => COLORS[attr]?.[v] ?? GREY;

// count fields of the stats (ui_pipeline.config)
export const AVAILABILITY = ["functional", "seasonal", "non_functional", "undetermined", "conflicting"];
export const JMP = ["improved", "unimproved", "surface_water", "undetermined", "conflicting"];
