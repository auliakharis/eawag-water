// Walking-adjusted Hybrid uses the same on-premises counts and a restricted mapped-point component.
import type { Layer, Metric } from "./catalog";
export const accessibilityMetric: Metric = {
  id: "covered", label: "Walking-adjusted Hybrid coverage", levels: ["hex", "adm1", "countries"],
  num: ["pop_prem", "pop_hw_off_{s}"], den: ["pop_jmp"], scale: 100, unit: "%",
  stops: [0, 20, 40, 60, 80, 100], ramp: "seq", max: 100,
};
// Also supports existing bundles that advertised walking as a model.
export const selectableLayers = (layers: Layer[]) => layers;
