// Scales, axis ticks and bins for the result page graphics. Pure functions, no DOM.

/** A step of 1, 2 or 5 × 10^n close to span / count. */
export function niceStep(span, count = 5) {
  if (!(span > 0) || !(count > 0)) return 1;
  const raw = span / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const fraction = raw / power;
  let nice;
  if (fraction < 1.5) nice = 1;
  else if (fraction < 3.5) nice = 2;
  else if (fraction < 7.5) nice = 5;
  else nice = 10;
  return nice * power;
}

/**
 * Tick values for an axis from *min* to *max* (both included as data limits).
 * With integer: true (sequence positions) steps are at least 1 and *min* itself is
 * always the first tick, so an axis starting at position 1 shows "1".
 */
export function ticks(min, max, count = 5, { integer = false } = {}) {
  if (max < min) [min, max] = [max, min];
  if (max === min) return [min];
  let step = niceStep(max - min, count);
  if (integer) step = Math.max(1, Math.round(step));
  const values = [];
  const first = Math.ceil(min / step) * step;
  // Round to the step's precision so 0.1 + 0.2 does not print as 0.30000000000000004.
  const digits = Math.max(0, -Math.floor(Math.log10(step)));
  for (let v = first; v <= max + step * 1e-9; v += step) {
    values.push(Number(v.toFixed(digits)));
  }
  if (integer && values[0] !== min) {
    // Keep the first position (usually 1) unless a tick is very close to it.
    if (values.length && values[0] - min < step / 2) values.shift();
    values.unshift(min);
  }
  return values;
}

/** Linear scale mapping [d0, d1] onto [r0, r1]. */
export function linearScale([d0, d1], [r0, r1]) {
  const span = d1 - d0;
  const scale = (value) => (span === 0 ? (r0 + r1) / 2 : r0 + ((value - d0) / span) * (r1 - r0));
  scale.invert = (pos) => (r1 === r0 ? d0 : d0 + ((pos - r0) / (r1 - r0)) * span);
  scale.domain = [d0, d1];
  scale.range = [r0, r1];
  return scale;
}

/** Base-10 logarithmic scale. Values at or below 0 are clamped to *floor*. */
export function logScale([d0, d1], [r0, r1], floor = 1e-300) {
  const log = (v) => Math.log10(Math.max(v, floor));
  const inner = linearScale([log(d0), log(d1)], [r0, r1]);
  const scale = (value) => inner(log(value));
  scale.invert = (pos) => 10 ** inner.invert(pos);
  scale.domain = [d0, d1];
  scale.range = [r0, r1];
  return scale;
}

/**
 * Split *values* into about *count* bins of a nice width.
 * Returns [{start, end, count}], start inclusive, end exclusive (the last bin includes its end).
 */
export function bins(values, count = 10) {
  const finite = values.filter(Number.isFinite);
  if (!finite.length) return [];
  const max = Math.max(...finite);
  let min = Math.min(...finite);
  if (min === max) return [{ start: min, end: max, count: finite.length }];
  const step = niceStep(max - min, count);
  min = Math.floor(min / step) * step;
  const total = Math.max(1, Math.ceil((max - min) / step - 1e-9));
  const result = Array.from({ length: total }, (_, i) => ({
    start: min + i * step,
    end: min + (i + 1) * step,
    count: 0,
  }));
  for (const v of finite) {
    result[Math.min(total - 1, Math.floor((v - min) / step + 1e-9))].count += 1;
  }
  return result;
}

/** A position or length for axis labels: 1200 -> "1,200"; 1500000 -> "1.5 M". */
export function formatPosition(value) {
  if (Math.abs(value) >= 1e6) return `${Number((value / 1e6).toFixed(1))} M`;
  return Math.round(value).toLocaleString("en-US");
}

/** An e-value as the server shows it (templatetag bk_evalue): 0.0, 3.2e-45, 0.012, 4.1. */
export function formatEvalue(value) {
  if (value === 0) return "0.0";
  if (value < 1e-3) {
    const [mantissa, exponent] = value.toExponential(1).split("e");
    return `${mantissa.replace(/\.?0+$/, "")}e${Number(exponent)}`;
  }
  if (value < 1) return String(Number(value.toPrecision(2)));
  return value.toFixed(1);
}
