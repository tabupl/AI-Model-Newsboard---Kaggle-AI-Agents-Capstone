/* Newsboard frontend: chat over SSE + A2UI surface rendering.
 *
 * The server only ever sends declarative A2UI JSON; every component rendered
 * here comes from the trusted catalog below (mirror of serve/catalog.py —
 * same catalog id, same five custom components). Charts follow the dataviz
 * reference palette (dark mode, validated slots).
 */
import { html, css, nothing } from "https://esm.sh/lit@3.2.1";
import { z } from "https://esm.sh/zod@3.25.76";
import { MessageProcessor } from "https://esm.sh/@a2ui/web_core@0.10.3/v0_9";
// esm.sh's flattened build drops Catalog and the Dynamic* schemas from the
// v0_9 barrel; Catalog comes from the deep module the barrel itself imports.
import { Catalog } from "https://esm.sh/@a2ui/web_core@0.10.3/es2022/src/v0_9/catalog/types.mjs";
import {
  A2uiLitElement,
  A2uiController,
  basicCatalog,
  Context,
} from "https://esm.sh/@a2ui/lit@0.10.1/v0_9";
import * as echarts from "https://esm.sh/echarts@5.6.0";

// The GenericBinder matches prop schemas STRUCTURALLY (zod _def.typeName,
// "to avoid dual-module instanceof issues"), so locally-defined equivalents
// of the a2ui Dynamic* schemas resolve bindings exactly like the originals.
const DataBindingSchema = z.object({ path: z.string() });
const DynamicStringSchema = z.union([z.string(), DataBindingSchema]);
const DynamicValueSchema = z.union([
  z.string(), z.number(), z.boolean(), z.array(z.any()), DataBindingSchema,
]);

const CATALOG_ID = "https://newsboard.example/catalogs/newsboard/v1/catalog.json";

/* --- palette (dataviz reference, dark) --- */
const SERIES = ["#3987e5", "#199e70", "#c98500", "#008300", "#9085e9"];
const INK = { primary: "#ffffff", secondary: "#c3c2b7", muted: "#8a897f", grid: "#2e2e2c" };

/* --- shared ECharts scaffolding --- */
const baseOption = {
  textStyle: { color: INK.secondary, fontSize: 12 },
  grid: { left: 8, right: 24, top: 28, bottom: 8, containLabel: true },
  tooltip: { backgroundColor: "#232322", borderColor: "#32322f", textStyle: { color: INK.primary } },
};
const axis = (name) => ({
  name,
  nameTextStyle: { color: INK.muted },
  axisLine: { lineStyle: { color: INK.grid } },
  axisLabel: { color: INK.secondary },
  splitLine: { lineStyle: { color: INK.grid } },
});

class ChartElement extends A2uiLitElement {
  static styles = css`:host { display: block; } .chart { width: 100%; height: 320px; }`;
  render() { return html`<div class="chart"></div>`; }
  updated() {
    const el = this.renderRoot.querySelector(".chart");
    if (!el) return;
    this._chart ??= echarts.init(el);
    const option = this.chartOption(this.controller?.props);
    if (option) this._chart.setOption(option, true);
    this._resize ??= new ResizeObserver(() => this._chart?.resize());
    this._resize.observe(el);
  }
  disconnectedCallback() { super.disconnectedCallback(); this._chart?.dispose(); this._resize?.disconnect(); }
}

/* --- ScatterChart: one point per model (single series, blue) --- */
const ScatterChartApi = {
  name: "ScatterChart",
  schema: z.object({
    points: DynamicValueSchema,
    xLabel: DynamicStringSchema.optional(),
    yLabel: DynamicStringSchema.optional(),
  }),
};
class ScatterChartElement extends ChartElement {
  createController() { return new A2uiController(this, ScatterChartApi); }
  chartOption(p) {
    const points = p?.points;
    if (!Array.isArray(points)) return null;
    const xs = points.map((d) => d.x).filter((v) => typeof v === "number");
    const [xMin, xMax] = [Math.min(...xs), Math.max(...xs)];
    // API prices span orders of magnitude ($0.10-$15/Mtok); on a linear axis
    // everything piles into the left edge. Log spreads the cloud out.
    const useLog = xs.length > 2 && xMin > 0 && xMax / xMin >= 20;
    // Right-edge points get their label flipped left so it isn't clipped.
    const upper = useLog
      ? Math.exp(Math.log(xMin) + 0.8 * (Math.log(xMax) - Math.log(xMin)))
      : xMin + 0.8 * (xMax - xMin);
    return {
      ...baseOption,
      // containLabel doesn't reserve room for rotated axis names — pad left
      grid: { ...baseOption.grid, left: 34, right: 56, bottom: 30 },
      xAxis: { type: useLog ? "log" : "value", ...axis(p.xLabel ?? ""),
               nameLocation: "middle", nameGap: 30,
               minorSplitLine: { show: false } },
      yAxis: { type: "value", ...axis(p.yLabel ?? ""), scale: true,
               nameLocation: "middle", nameGap: 42, nameRotate: 90 },
      tooltip: { ...baseOption.tooltip, formatter: (o) => {
        const v = o.data.value ?? o.data;  // object-form data items nest the tuple
        return `${v[2]}<br>${p.xLabel ?? "x"}: ${v[0]}<br>${p.yLabel ?? "y"}: ${v[1]}`;
      } },
      series: [{
        type: "scatter",
        data: points.map((d) => ({
          value: [d.x, d.y, d.label],
          label: { position: d.x >= upper ? "left" : "right" },
        })),
        symbolSize: 12,
        itemStyle: { color: SERIES[0], borderColor: "#1a1a19", borderWidth: 2 },
        label: { show: true, color: INK.secondary, fontSize: 11,
                 formatter: (o) => (o.data.value ?? o.data)[2] },
        labelLayout: { hideOverlap: true },
      }],
    };
  }
}

/* --- BarChart: single-metric ranking (horizontal, single hue, direct labels).
 * Bars encode length-from-zero, so when the data's spread is a sliver of its
 * magnitude (LMArena Elo: 1436-1465), zero-based bars all look identical and
 * a truncated bar would lie. Narrow ranges switch to a dot plot — position
 * encoding is honest on a non-zero axis. --- */
const BarChartApi = {
  name: "BarChart",
  schema: z.object({ bars: DynamicValueSchema, unit: DynamicStringSchema.optional() }),
};
const fmtNum = (v) => typeof v === "number" ? (+v.toFixed(1)).toLocaleString("en-US") : v;
class BarChartElement extends ChartElement {
  createController() { return new A2uiController(this, BarChartApi); }
  chartOption(p) {
    const bars = p?.bars;
    if (!Array.isArray(bars)) return null;
    const data = [...bars].reverse(); // top rank on top
    const values = data.map((b) => b.value).filter((v) => typeof v === "number");
    const [min, max] = [Math.min(...values), Math.max(...values)];
    const narrow = values.length > 1 && min > 0 && (max - min) / max < 0.25;
    const common = {
      ...baseOption,
      grid: { ...baseOption.grid, right: 64 },
      yAxis: { type: "category", data: data.map((b) => b.label),
               axisLine: { lineStyle: { color: INK.grid } }, axisLabel: { color: INK.secondary } },
    };
    const label = { show: true, position: "right", color: INK.secondary, fontSize: 11,
                    formatter: (o) => fmtNum(o.value) };
    if (narrow) {
      // pad ~12% each side, snapped to a clean step for round axis ticks
      const step = Math.pow(10, Math.floor(Math.log10(max - min || 1)));
      return {
        ...common,
        xAxis: { type: "value", ...axis(p.unit ?? ""), nameLocation: "middle", nameGap: 28,
                 min: Math.floor((min - (max - min) * 0.12) / step) * step,
                 max: Math.ceil((max + (max - min) * 0.12) / step) * step },
        series: [{
          type: "scatter",
          data: data.map((b) => b.value),
          symbolSize: 11,
          itemStyle: { color: SERIES[0], borderColor: "#1a1a19", borderWidth: 2 },
          label,
        }],
      };
    }
    return {
      ...common,
      xAxis: { type: "value", ...axis(p.unit ?? ""), nameLocation: "middle", nameGap: 28,
               splitLine: { lineStyle: { color: INK.grid } } },
      series: [{
        type: "bar",
        data: data.map((b) => b.value),
        barMaxWidth: 14,
        itemStyle: { color: SERIES[0], borderRadius: [0, 4, 4, 0] },
        label,
      }],
    };
  }
}

/* --- LineChart: series over time (categorical hues, legend, 2px lines) --- */
const LineChartApi = {
  name: "LineChart",
  schema: z.object({ series: DynamicValueSchema, yLabel: DynamicStringSchema.optional() }),
};
class LineChartElement extends ChartElement {
  createController() { return new A2uiController(this, LineChartApi); }
  chartOption(p) {
    const series = p?.series;
    if (!Array.isArray(series)) return null;
    return {
      ...baseOption,
      legend: series.length > 1
        ? { textStyle: { color: INK.secondary }, top: 0 }
        : undefined,
      tooltip: { ...baseOption.tooltip, trigger: "axis" },
      xAxis: { type: "category", boundaryGap: false, ...axis(""),
               data: [...new Set(series.flatMap((s) => s.points.map((pt) => pt.x)))].sort() },
      yAxis: { type: "value", ...axis(p.yLabel ?? ""), scale: true },
      series: series.slice(0, 5).map((s, i) => ({
        name: s.name, type: "line",
        data: s.points.map((pt) => [pt.x, pt.y]),
        lineStyle: { width: 2, color: SERIES[i] },
        itemStyle: { color: SERIES[i] },
        symbolSize: 7,
      })),
    };
  }
}

/* --- DataTable: models x metrics matrix --- */
const DataTableApi = {
  name: "DataTable",
  schema: z.object({ columns: DynamicValueSchema, rows: DynamicValueSchema }),
};
class DataTableElement extends A2uiLitElement {
  static styles = css`
    :host { display: block; overflow-x: auto; }
    table { border-collapse: collapse; width: 100%; font-size: 13.5px; }
    th, td { padding: 7px 12px; text-align: right; border-bottom: 1px solid #2e2e2c; white-space: nowrap; }
    th { color: #8a897f; font-weight: 600; }
    th:first-child, td:first-child { text-align: left; }
    td { color: #c3c2b7; }
    td.best { color: #ffffff; font-weight: 600; }
    small { color: #8a897f; }
  `;
  createController() { return new A2uiController(this, DataTableApi); }
  render() {
    const p = this.controller?.props;
    if (!Array.isArray(p?.columns) || !Array.isArray(p?.rows)) return nothing;
    const numericCols = p.columns.filter((c) =>
      p.rows.some((r) => typeof this._cell(r, c) === "number"));
    const best = Object.fromEntries(numericCols.map((c) => {
      const values = p.rows.map((r) => this._cell(r, c)).filter((v) => typeof v === "number");
      // "best" = max, except prices where cheaper is better
      const better = c.key.includes("usd") ? Math.min(...values) : Math.max(...values);
      return [c.key, better];
    }));
    return html`<table>
      <thead><tr>${p.columns.map((c) => html`<th>${c.label}${c.unit ? html` <small>(${c.unit})</small>` : nothing}</th>`)}</tr></thead>
      <tbody>${p.rows.map((r) => html`<tr>
        ${p.columns.map((c) => {
          const v = this._cell(r, c);
          const display = v == null ? "—" : typeof v === "number" ? +v.toFixed(2) : v;
          return html`<td class=${v != null && v === best[c.key] ? "best" : ""}>${display}</td>`;
        })}
      </tr>`)}</tbody>
    </table>`;
  }
  _cell(row, col) { return row[col.key] ?? row.scores?.[col.key] ?? null; }
}

/* --- StatTile --- */
const StatTileApi = {
  name: "StatTile",
  schema: z.object({
    label: DynamicStringSchema,
    value: DynamicStringSchema,
    hint: DynamicStringSchema.optional(),
  }),
};
class StatTileElement extends A2uiLitElement {
  static styles = css`
    :host { display: block; }
    .tile { background: #232322; border-radius: 10px; padding: 10px 14px; min-width: 110px; }
    .label { color: #8a897f; font-size: 11.5px; }
    .value { color: #ffffff; font-size: 20px; font-weight: 650; }
    .hint { color: #8a897f; font-size: 11px; }
  `;
  createController() { return new A2uiController(this, StatTileApi); }
  render() {
    const p = this.controller?.props;
    if (!p) return nothing;
    return html`<div class="tile">
      <div class="label">${p.label}</div>
      <div class="value">${p.value}</div>
      ${p.hint ? html`<div class="hint">${p.hint}</div>` : nothing}
    </div>`;
  }
}

/* --- register catalog --- */
customElements.define("nb-scatter-chart", ScatterChartElement);
customElements.define("nb-bar-chart", BarChartElement);
customElements.define("nb-line-chart", LineChartElement);
customElements.define("nb-data-table", DataTableElement);
customElements.define("nb-stat-tile", StatTileElement);

// The server-side catalog (serve/catalog.py) is basic + custom under ONE id,
// and a surface resolves components against exactly one catalog — so the
// client mirror must also carry the basic implementations alongside ours.
const newsboardCatalog = new Catalog(CATALOG_ID, [
  ...basicCatalog.components.values(),
  { ...ScatterChartApi, tagName: "nb-scatter-chart" },
  { ...BarChartApi, tagName: "nb-bar-chart" },
  { ...LineChartApi, tagName: "nb-line-chart" },
  { ...DataTableApi, tagName: "nb-data-table" },
  { ...StatTileApi, tagName: "nb-stat-tile" },
]);

const processor = new MessageProcessor([basicCatalog, newsboardCatalog]);
const surfacePane = document.getElementById("surface-pane");
processor.onSurfaceCreated((surface) => {
  surfacePane.querySelector(".placeholder")?.remove();
  const card = document.createElement("div");
  card.className = "surface-card";
  const el = document.createElement("a2ui-surface");
  el.surface = surface;
  card.appendChild(el);
  surfacePane.prepend(card);
});

/* --- demo-mode disclosure: show the cost-abuse guardrails up front so a
 * rate-limit hit reads as a designed defense, not a broken app. Limits come
 * from /healthz (the server's actual configuration, never hardcoded). --- */
fetch("/healthz").then((r) => r.json()).then(({ mode, limits }) => {
  if (mode !== "demo" || !limits) return;
  const note = document.getElementById("demo-note");
  note.innerHTML = `public demo · read-only · <b>${limits.rate_per_min}/min</b>, ` +
    `<b>${limits.daily_budget}/day</b>, <b>${limits.turn_cap} turns</b> per session`;
  note.title = "Cost-abuse guardrails (Denial-of-Wallet defense): per-IP rate " +
    "limit, global daily request budget, and a per-session turn cap. When a " +
    "limit is reached the demo refuses politely instead of spending money.";
  note.hidden = false;
}).catch(() => {});

/* --- chat --- */
const sessionId = crypto.randomUUID();
const messages = document.getElementById("messages");
const form = document.getElementById("chat-form");
const input = document.getElementById("chat-input");
const sendBtn = document.getElementById("send-btn");

const SUGGESTIONS = [
  "What's new this week?",
  "Compare the newest frontier models on Terminal-Bench 2 and price",
  "Chart price vs GPQA Diamond for recent models",
  "Rank open-weight models by LMArena Elo",
];
const chips = document.getElementById("chips");
for (const text of SUGGESTIONS) {
  const b = document.createElement("button");
  b.textContent = text;
  b.onclick = () => { input.value = text; form.requestSubmit(); };
  chips.appendChild(b);
}

/* Minimal markdown for bot replies (models emit it no matter what you ask).
 * HTML-escape FIRST, then rebuild a safe subset — bold, inline code, bullet
 * lists, headings-as-bold. Anything else stays literal text. */
function mdToHtml(text) {
  const esc = text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const inline = (s) => s
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
  let html = "", inList = false;
  for (const line of esc.split("\n")) {
    const li = line.match(/^\s*[*-]\s+(.*)/);
    const heading = line.match(/^#{1,5}\s+(.*)/);
    if (li) {
      if (!inList) { html += "<ul>"; inList = true; }
      html += `<li>${inline(li[1])}</li>`;
    } else {
      if (inList) { html += "</ul>"; inList = false; }
      if (heading) html += `<h3>${inline(heading[1])}</h3>`;
      else if (line.trim()) html += `<p>${inline(line)}</p>`;
    }
  }
  return html + (inList ? "</ul>" : "");
}

/* The a2ui Text component prepends "## " for heading variants and delegates
 * to a markdown renderer supplied via lit context; without one it dumps the
 * raw markdown as text (the "## Title" glitch). Answer the context-request
 * protocol for every surface with our escaped-subset renderer. The returned
 * HTML lands inside the component's shadow root, so it carries its own
 * scoped <style>. */
const SURFACE_MD_STYLE = `<style>
  h3 { margin: 2px 0 6px; font-size: 16.5px; font-weight: 650; color: #ffffff; }
  p { margin: 0; color: #c3c2b7; }
  ul { margin: 4px 0; padding-left: 20px; color: #c3c2b7; }
  strong { color: #ffffff; }
</style>`;
document.addEventListener("context-request", (e) => {
  if (e.context !== Context.markdown) return;
  e.stopPropagation();
  e.callback(async (md) => SURFACE_MD_STYLE + mdToHtml(md));
});

function bubble(cls, text, asMarkdown = false) {
  const div = document.createElement("div");
  div.className = `bubble ${cls}`;
  if (asMarkdown) { div.classList.add("md"); div.innerHTML = mdToHtml(text); }
  else div.textContent = text;
  messages.appendChild(div);
  messages.scrollTop = messages.scrollHeight;
  return div;
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const message = input.value.trim();
  if (!message || sendBtn.disabled) return;
  input.value = "";
  sendBtn.disabled = true;
  bubble("user", message);
  const pending = bubble("bot thinking", "thinking…");

  try {
    const resp = await fetch("/chat", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ message, session_id: sessionId }),
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      pending.remove();
      bubble("bot error", err.error || `Request failed (${resp.status})`);
      return;
    }
    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "", gotText = false;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split("\n\n");
      buffer = events.pop();
      for (const chunk of events) {
        if (!chunk.startsWith("data: ")) continue;
        const event = JSON.parse(chunk.slice(6));
        if (event.type === "a2ui") processor.processMessages([event.message]);
        else if (event.type === "text") { if (!gotText) { pending.remove(); gotText = true; } bubble("bot", event.text.trim(), true); }
        else if (event.type === "error") { if (!gotText) pending.remove(); bubble("bot error", event.error); gotText = true; }
      }
    }
    if (!gotText) { pending.remove(); }
  } catch (err) {
    pending.remove();
    bubble("bot error", `Connection error: ${err.message}`);
  } finally {
    sendBtn.disabled = false;
    input.focus();
  }
});
