// SVG helpers: element creation, tooltip, SVG/PNG export (spec v0.2 section 7).
// The functions marked "pure" do not touch the DOM and are tested in Node.js.

export const SVG_NS = "http://www.w3.org/2000/svg";

/** Presentation properties copied into exported files, so they look as on the page. */
export const EXPORT_STYLES = [
  "fill",
  "fill-opacity",
  "stroke",
  "stroke-width",
  "stroke-opacity",
  "stroke-dasharray",
  "opacity",
  "font-family",
  "font-size",
  "font-weight",
  "text-anchor",
  "dominant-baseline",
  "visibility",
];

/** Pure. "blast-1a2b3c4d-q1-overview"; *query* is 0-based, null for report-wide graphics. */
export function exportBaseName(jobId, query, kind) {
  const job = String(jobId).replace(/[^0-9a-f]/gi, "").slice(0, 8);
  const part = query === null || query === undefined ? "" : `-q${query + 1}`;
  const name = String(kind).replace(/[^a-z0-9-]/gi, "-");
  return `blast-${job}${part}-${name}`;
}

/** Pure. "blast-1a2b3c4d-q1-overview.svg" */
export function exportFileName(jobId, query, kind, ext) {
  return `${exportBaseName(jobId, query, kind)}.${ext}`;
}

/**
 * Pure. Where to put a tooltip of *size* {width, height} for a pointer at {x, y}
 * inside a viewport {width, height}: below right of the pointer, flipped to the other
 * side when it would leave the viewport. The tooltip never covers the pointer.
 */
export function tooltipPosition(pointer, size, viewport, gap = 12) {
  let x = pointer.x + gap;
  let y = pointer.y + gap;
  if (x + size.width > viewport.width) x = pointer.x - gap - size.width;
  if (y + size.height > viewport.height) y = pointer.y - gap - size.height;
  return { x: Math.max(0, x), y: Math.max(0, y) };
}

/** Pure. "key: value; ..." for the properties in *styles* that have a value. */
export function styleText(styles) {
  return Object.entries(styles)
    .filter(([, value]) => value !== "" && value !== null && value !== undefined)
    .map(([key, value]) => `${key}: ${value}`)
    .join("; ");
}

// -- DOM ---------------------------------------------------------------------------

/** Create an SVG element: el("rect", {x: 1, class: "a"}, child, "text"). */
export function el(name, attrs = {}, ...children) {
  const node = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attrs)) {
    if (value !== null && value !== undefined && value !== false) node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(typeof child === "string" || typeof child === "number" ? String(child) : child);
  }
  return node;
}

/** One shared tooltip element per page. */
export class Tooltip {
  constructor(root = document.body) {
    this.node = document.createElement("div");
    this.node.className = "bk-tooltip";
    this.node.setAttribute("role", "tooltip");
    this.node.hidden = true;
    root.append(this.node);
  }

  /** Show *lines* (strings) near the pointer position {x, y} (viewport coordinates). */
  show(lines, pointer) {
    this.node.replaceChildren(
      ...lines.map((line) => {
        const div = document.createElement("div");
        div.textContent = line;
        return div;
      })
    );
    this.node.hidden = false;
    const rect = this.node.getBoundingClientRect();
    const pos = tooltipPosition(
      pointer,
      { width: rect.width, height: rect.height },
      { width: window.innerWidth, height: window.innerHeight }
    );
    this.node.style.left = `${pos.x}px`;
    this.node.style.top = `${pos.y}px`;
  }

  hide() {
    this.node.hidden = true;
  }
}

/** A standalone copy of *svg* with the computed styles written into each element. */
export function standaloneSvg(svg) {
  const copy = svg.cloneNode(true);
  const originals = [svg, ...svg.querySelectorAll("*")];
  const copies = [copy, ...copy.querySelectorAll("*")];
  originals.forEach((original, i) => {
    const computed = getComputedStyle(original);
    const styles = {};
    for (const name of EXPORT_STYLES) styles[name] = computed.getPropertyValue(name);
    copies[i].setAttribute("style", styleText(styles));
    copies[i].removeAttribute("class");
  });
  const box = svg.getBoundingClientRect();
  copy.setAttribute("xmlns", SVG_NS);
  copy.setAttribute("width", Math.round(box.width));
  copy.setAttribute("height", Math.round(box.height));
  // A background, so the file is readable in viewers with a different theme.
  const rect = el("rect", { width: "100%", height: "100%", fill: backgroundOf(svg) });
  copy.insertBefore(rect, copy.firstChild);
  return copy;
}

/** Pure. True for CSS colours that are fully transparent. */
export function isTransparent(color) {
  return !color || color === "transparent" || /^rgba\(.*,\s*0(\.0+)?\)$/.test(color);
}

/** The first non-transparent background behind *node* (white if none). */
function backgroundOf(node) {
  for (let n = node; n && n.nodeType === 1; n = n.parentElement) {
    const color = getComputedStyle(n).backgroundColor;
    if (!isTransparent(color)) return color;
  }
  return "#ffffff";
}

function save(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function svgBlob(svg) {
  const text = new XMLSerializer().serializeToString(standaloneSvg(svg));
  return new Blob([`<?xml version="1.0" encoding="UTF-8"?>\n${text}`], {
    type: "image/svg+xml",
  });
}

export function downloadSvg(svg, filename) {
  save(svgBlob(svg), filename);
}

/** PNG at *scale* times the on-screen size. */
export function downloadPng(svg, filename, scale = 2) {
  const box = svg.getBoundingClientRect();
  const url = URL.createObjectURL(svgBlob(svg));
  const image = new Image();
  return new Promise((resolve, reject) => {
    image.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(box.width * scale);
      canvas.height = Math.round(box.height * scale);
      const context = canvas.getContext("2d");
      context.scale(scale, scale);
      context.drawImage(image, 0, 0, box.width, box.height);
      URL.revokeObjectURL(url);
      canvas.toBlob((blob) => {
        if (blob) {
          save(blob, filename);
          resolve();
        } else reject(new Error("PNG export failed"));
      }, "image/png");
    };
    image.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("PNG export failed"));
    };
    image.src = url;
  });
}

/**
 * Add "SVG" and "PNG" buttons to *toolbar* for the graphic returned by getSvg()
 * (a function, because graphics are redrawn on resize). *name* is the file name without
 * extension, see exportFileName().
 */
export function exportButtons(toolbar, getSvg, name) {
  for (const ext of ["svg", "png"]) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-sm btn-outline-secondary";
    button.textContent = ext.toUpperCase();
    button.setAttribute("aria-label", `Download as ${ext.toUpperCase()}`);
    button.addEventListener("click", () => {
      const svg = getSvg();
      if (!svg) return;
      if (ext === "svg") downloadSvg(svg, `${name}.svg`);
      else downloadPng(svg, `${name}.png`).catch(() => {});
    });
    toolbar.append(button);
  }
}
