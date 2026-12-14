// Colours of the result page graphics (spec v0.2 section 12). Pure functions, no DOM.
//
// The values here are the defaults of the --bk-* CSS variables in blastkit.css; a test
// keeps the two in sync. Graphics read the CSS variables, so host sites can override them.

/** Upper e-value bounds of classes 1-4; anything larger is class 5. Fixed, absolute. */
export const EVALUE_BOUNDS = [1e-100, 1e-50, 1e-10, 1e-3];

/** Short legend labels, one per class. */
export const EVALUE_LABELS = ["≤ 1e-100", "≤ 1e-50", "≤ 1e-10", "≤ 1e-3", "> 1e-3"];

/** Single-hue blue scale, strongest first. Each is at least 3:1 against its background. */
export const EVALUE_COLORS = {
  light: ["#00296f", "#00438f", "#005fb0", "#007bd0", "#0099f1"],
  dark: ["#aaf8ff", "#87d6ff", "#64b6ec", "#4198cd", "#0d7caf"],
};

/** Alignment cell backgrounds; residues keep the body text colour. */
export const ALIGNMENT_COLORS = {
  light: { identical: "#cee6f9", similar: "#d6eed8", mismatch: "#ffd5a8" },
  dark: { identical: "#1f4561", similar: "#314832", mismatch: "#5f391d" },
};

/** Chord diagram colours, one per query (Okabe–Ito hues, adjusted to >= 3:1). */
export const CHORD_COLORS = {
  light: ["#0072b2", "#c25400", "#00876a", "#b4579a", "#8c6d00", "#5e6fd6", "#a33b3b", "#3d7d1e"],
  dark: ["#56b4e9", "#e69f00", "#2ec4a0", "#e08ac6", "#d8c44a", "#9aa8ff", "#ff8a80", "#8fd16a"],
  query: { light: "#6c757d", dark: "#adb5bd" },
};

/** Bootstrap 5.3 body background and text colours. */
export const THEME = {
  light: { background: "#ffffff", text: "#212529" },
  dark: { background: "#212529", text: "#dee2e6" },
};

/** Okabe–Ito palette for categories (colour-blind safe). */
export const CATEGORICAL = [
  "#e69f00",
  "#56b4e9",
  "#009e73",
  "#f0e442",
  "#0072b2",
  "#d55e00",
  "#cc79a7",
  "#000000",
];

/** e-value class 1 (strongest) to 5 (weakest). 0 and negative values are class 1. */
export function evalueClass(evalue) {
  for (let i = 0; i < EVALUE_BOUNDS.length; i += 1) {
    if (evalue <= EVALUE_BOUNDS[i]) return i + 1;
  }
  return EVALUE_BOUNDS.length + 1;
}

/** The CSS variable holding the colour of e-value class *n*. */
export function evalueVar(n) {
  return `--bk-evalue-${n}`;
}

// -- colour arithmetic ------------------------------------------------------------

/** "#rrggbb" or "#rgb" -> [r, g, b] (0-255). */
export function parseHex(hex) {
  let h = hex.trim().replace(/^#/, "");
  if (h.length === 3) h = [...h].map((c) => c + c).join("");
  if (!/^[0-9a-f]{6}$/i.test(h)) throw new Error(`Not a hex colour: ${hex}`);
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
}

function linear(channel) {
  const c = channel / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

/** WCAG relative luminance. */
export function luminance(hex) {
  const [r, g, b] = parseHex(hex).map(linear);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** WCAG contrast ratio, 1 to 21. */
export function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** CIE L* (perceived lightness, 0-100). */
export function lightness(hex) {
  const y = luminance(hex);
  return y > 216 / 24389 ? 116 * Math.cbrt(y) - 16 : (24389 / 27) * y;
}
