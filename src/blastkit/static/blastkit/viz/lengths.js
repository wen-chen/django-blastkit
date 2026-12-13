// Length distribution of one query's hits (spec v0.2 section 7.3): drawn when its
// section is opened, following the hit table's filters like the graphic summary.

import { Histogram } from "./histogram.js";
import { lengthHistogram } from "./stats.js";
import { exportBaseName } from "./svg.js";

export class LengthDistribution {
  constructor({ section, query, qIndex, data, report, tooltip }) {
    this.part = section.querySelector('details[data-bk-section="lengths"]');
    const box = this.part && this.part.querySelector("[data-bk-lengths]");
    if (!box) return;
    this.part.hidden = false;
    this.query = query;
    this.program = report.program;
    this.hits = query.hits;
    this.note = document.createElement("p");
    this.note.className = "small text-body-secondary mb-1";
    box.append(this.note);
    const chart = document.createElement("div");
    box.append(chart);
    this.chart = new Histogram(chart, {
      title: "",
      exportName: exportBaseName(data.job, qIndex, "lengths"),
      tooltip,
    });
    section.addEventListener("bk:hits", (event) => {
      this.hits = event.detail.hits;
      this.draw();
    });
    this.part.addEventListener("toggle", () => this.draw());
    this.draw();
  }

  draw() {
    if (!this.part.open) return;
    const total = this.query.hits.length;
    const shown = this.hits.length;
    this.note.textContent =
      shown === total ? `Lengths of ${total} hit${total === 1 ? "" : "s"}` : `Lengths of ${shown} of ${total} hits (table filters apply)`;
    if (!shown) {
      this.chart.graphic.replaceChildren();
      return;
    }
    const spec = lengthHistogram(this.hits, this.program, this.query.length);
    this.chart.update({
      ...spec,
      ariaLabel: `Length distribution of ${shown} hits for query ${this.query.id}`,
    });
  }
}
