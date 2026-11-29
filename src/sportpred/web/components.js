// Shared UI components, formatting helpers and SVG charts.
import { html, useEffect, useState, useCallback, useRef } from "./vendor/preact-htm.js";
import { api } from "./api.js";

// ---------------------------------------------------------------- formatting
const isNum = (x) => typeof x === "number" && isFinite(x);
export const pct = (x, d = 1, signed = false) => !isNum(x) ? "—" : `${signed && x > 0 ? "+" : ""}${(x * 100).toFixed(d)}%`;
export const odds = (x) => !isNum(x) ? "—" : x.toFixed(2);
export const num = (x, d = 2, signed = false) => !isNum(x) ? "—" : `${signed && x > 0 ? "+" : ""}${x.toFixed(d)}`;
export const deviceTz = () => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || "Europe/London"; } catch { return "Europe/London"; } };
let userTz = null;
export function setUserTz(tz) { userTz = tz; }
export function when(isoUtc, opts = {}) {
  if (!isoUtc) return "—";
  const d = new Date(isoUtc.endsWith("Z") || isoUtc.includes("+") ? isoUtc : isoUtc + "Z");
  try {
    return new Intl.DateTimeFormat(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit",
      minute: "2-digit", timeZone: userTz || deviceTz(), ...opts }).format(d);
  } catch { return d.toISOString().slice(0, 16).replace("T", " "); }
}
export const bookName = (b) => !b ? "—" : b.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

// ---------------------------------------------------------------- data hook
export function useApi(path, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const latest = useRef(0);
  const load = useCallback(() => {
    const id = ++latest.current; // responses from older requests (e.g. before a filter change) are ignored
    if (!path) { setState({ data: null, error: null, loading: false }); return; }
    setState((s) => ({ ...s, loading: true, error: null }));
    api(path).then((data) => { if (id === latest.current) setState({ data, error: null, loading: false }); })
      .catch((error) => { if (id === latest.current) setState({ data: null, error, loading: false }); });
  }, [path]);
  useEffect(load, [path, ...deps]);
  return { ...state, reload: load };
}

// ---------------------------------------------------------------- small pieces
const CLASS_ICON = { higher_confidence: "✔", potential_value: "◆", higher_risk: "⚠", no_bet: "—" };
export const ClassBadge = ({ cls, label }) => html`<span class="badge cls-${cls}" title="Classification"><span aria-hidden="true">${CLASS_ICON[cls]}</span>${label}</span>`;
const RISK_LABEL = { low: "Lower variance", medium: "Medium variance", high: "High variance" };
export const RiskBadge = ({ risk }) => html`<span class="badge risk-${risk}" title="Variance of the outcome">${RISK_LABEL[risk] || risk}</span>`;
const STATUS_ICON = { historically_validated: "✔", under_evaluation: "…", underperforming: "✖", untested: "?", paper_performing: "✔", paper_underperforming: "✖" };
export const StatusBadge = ({ status, label }) => !status ? null : html`<span class="badge st-${status}"><span aria-hidden="true">${STATUS_ICON[status] || ""}</span>${label || status}</span>`;
const RESULT_LABEL = { won: "Won", lost: "Lost", void: "Void", half_won: "Half won", half_lost: "Half lost", pending: "Pending", cancelled: "Cancelled", open: "Open" };
export const ResultBadge = ({ result }) => html`<span class="badge res-${result}">${RESULT_LABEL[result] || result}</span>`;
export const Spinner = () => html`<div class="spinner" role="status" aria-label="Loading"></div>`;
export const Notice = ({ kind = "info", children }) => html`<div class="notice ${kind}" role=${kind === "error" ? "alert" : "status"}>${children}</div>`;
export const Empty = ({ icon = "○", children }) => html`<div class="empty"><span class="ico" aria-hidden="true">${icon}</span>${children}</div>`;
export function Loader({ state, children }) {
  if (state.loading && !state.data) return html`<${Spinner} />`;
  if (state.error) return html`<${Notice} kind="error">${state.error.message} <button class="btn sm" onClick=${state.reload}>Retry</button><//>`;
  return children(state.data);
}

// ---------------------------------------------------------------- probability indicator
export function ProbBar({ model, low, high, market, implied, showLegend = true }) {
  const pos = (x) => `${Math.max(0, Math.min(1, x)) * 100}%`;
  return html`<div>
    <div class="probbar" role="img" aria-label=${`Model ${pct(model)}${isNum(market) ? `, market ${pct(market)}` : ""}${isNum(implied) ? `, implied by odds ${pct(implied)}` : ""}`}>
      ${isNum(model) && html`<div class="fill" style=${{ width: pos(model) }}></div>`}
      ${isNum(low) && isNum(high) && html`<div class="range" style=${{ left: pos(low), width: `${Math.max(high - low, 0.004) * 100}%` }}></div>`}
      ${isNum(market) && html`<div class="mk market" style=${{ left: pos(market) }}></div>`}
      ${isNum(implied) && html`<div class="mk implied" style=${{ left: pos(implied) }}></div>`}
    </div>
    ${showLegend && html`<div class="legend">
      <span><i style="background:var(--series-1)"></i>Model ${pct(model)}${isNum(low) ? ` (${pct(low, 0)}–${pct(high, 0)})` : ""}</span>
      ${isNum(market) && html`<span><i style="background:var(--series-2)"></i>Fair market ${pct(market)}</span>`}
      ${isNum(implied) && html`<span><i style="background:var(--series-3)"></i>Implied by odds ${pct(implied)}</span>`}
    </div>`}
  </div>`;
}

// ---------------------------------------------------------------- suggestion card
// green only for selections that pass every value rule; a small positive EV on a "no bet" stays neutral
const evClass = (s) => (s.class === "higher_confidence" || s.class === "potential_value") ? "pos" : (s.expected_value < 0 ? "neg" : "");
export function SuggestionCard({ s, rank, inSlip, onAdd, onOpen }) {
  const [open, setOpen] = useState(false);
  const ev = s.evidence;
  return html`<div class="card" data-testid="suggestion">
    <div class="row between wrap">
      <div class="row wrap" style="gap:6px">
        ${rank && html`<span class="faint">#${rank}</span>`}
        <${ClassBadge} cls=${s.class} label=${s.class_label} />
        <${RiskBadge} risk=${s.risk} />
      </div>
      <span class="faint">${when(s.start_utc)}</span>
    </div>
    <div class="event-name" style="margin-top:8px"><a href=${`#/event/${s.match_id}`} onClick=${onOpen}>${s.event}</a></div>
    <div class="faint">⚽ ${s.competition} · ${s.market_label}</div>
    <div class="row between" style="margin-top:8px">
      <div><span class="muted small">Pick </span><b>${s.selection_label}</b></div>
      <div class="num"><b style="font-size:18px">${odds(s.best_odds)}</b> <span class="faint">${bookName(s.bookmaker)}</span></div>
    </div>
    <${ProbBar} model=${s.model_prob} low=${s.prob_low} high=${s.prob_high} market=${s.fair_prob} implied=${s.implied_prob} />
    <div class="stats">
      <div class="stat"><div class="l">Expected value</div><div class=${`v ${evClass(s)}`}>${pct(s.expected_value, 1, true)}</div></div>
      <div class="stat"><div class="l">Edge</div><div class="v">${pct(s.edge, 1, true)}</div></div>
      <div class="stat"><div class="l">Confidence</div><div class="v">${s.confidence || "—"}</div></div>
    </div>
    ${s.stake_range && html`<div class="faint" style="margin-top:8px">Suggested virtual stake ${num(s.stake_range.min)}–${num(s.stake_range.max)} (${s.stake_range.min_pct}–${s.stake_range.max_pct}% of bankroll)</div>`}
    <details open=${open} onToggle=${(e) => setOpen(e.target.open)}>
      <summary>Why · uncertainties · track record</summary>
      <div class="small" style="margin-top:4px"><b>Main reasons</b></div>
      <ul class="reasons">${(s.reasons || []).map((r) => html`<li>${r}</li>`)}</ul>
      <div class="small" style="margin-top:8px"><b>Important uncertainties</b></div>
      <ul class="reasons">${(s.uncertainties || []).map((r) => html`<li>${r}</li>`)}</ul>
      ${ev && html`<div class="small" style="margin-top:8px"><b>Historical record of this approach</b> <${StatusBadge} status=${ev.status} label=${ev.status_label} /></div>
        <div class="faint">${ev.bets} out-of-sample bets ${ev.period ? `(${ev.period})` : ""}: yield ${pct(ev.flat_yield, 1, true)} (95% CI ${pct(ev.yield_ci_low, 1, true)} to ${pct(ev.yield_ci_high, 1, true)}), beat the closing price by ${pct(ev.avg_clv, 1, true)} on average. Past results do not guarantee future results.</div>`}
      <div class="faint" style="margin-top:8px">Odds snapshot ${isNum(s.odds_age_hours) ? `${Math.round(s.odds_age_hours)} h old` : "age unknown"} · model ${s.model}</div>
    </details>
    ${onAdd && html`<button class=${`btn block ${inSlip ? "added" : ""}`} style="margin-top:8px" disabled=${inSlip || !s.best_odds}
      onClick=${() => onAdd(s)} data-testid="add-to-slip">${inSlip ? "✓ On your test slip" : "+ Add to test slip"}</button>`}
  </div>`;
}

// ---------------------------------------------------------------- charts (SVG, single axis, hover/touch tooltip)
export function LineChart({ points, height = 180, yLabel = "", format = (v) => num(v, 2, true) }) {
  const ref = useRef(null);
  const [hover, setHover] = useState(null);
  if (!points || points.length < 2) return html`<div class="faint">Not enough data for a chart yet.</div>`;
  const W = 640, H = height, L = 46, R = 10, T = 10, B = 24;
  const xs = points.map((p) => +new Date(p.x));
  const ys = points.map((p) => p.y);
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  const ymin = Math.min(0, ...ys), ymax = Math.max(0, ...ys);
  const pad = (ymax - ymin) * 0.08 || 1;
  const sx = (x) => L + ((x - x0) / Math.max(x1 - x0, 1)) * (W - L - R);
  const sy = (y) => T + (1 - (y - (ymin - pad)) / (ymax + pad - (ymin - pad))) * (H - T - B);
  const d = points.map((p, i) => `${i ? "L" : "M"}${sx(xs[i]).toFixed(1)},${sy(p.y).toFixed(1)}`).join(" ");
  const ticks = [ymin - pad, 0, ymax + pad].filter((v, i, a) => a.indexOf(v) === i);
  const onMove = (e) => {
    const r = ref.current.getBoundingClientRect();
    const cx = ((e.touches ? e.touches[0].clientX : e.clientX) - r.left) / r.width * W;
    let best = 0;
    xs.forEach((x, i) => { if (Math.abs(sx(x) - cx) < Math.abs(sx(xs[best]) - cx)) best = i; });
    setHover(best);
  };
  return html`<div>
    <svg ref=${ref} class="chart" viewBox=${`0 0 ${W} ${H}`} role="img" aria-label=${yLabel}
      onMouseMove=${onMove} onTouchMove=${onMove} onTouchStart=${onMove} onMouseLeave=${() => setHover(null)}>
      ${ticks.map((t) => html`<line class="grid" x1=${L} x2=${W - R} y1=${sy(t)} y2=${sy(t)} />
        <text x=${L - 6} y=${sy(t) + 4} text-anchor="end">${format(t)}</text>`)}
      <line x1=${L} x2=${W - R} y1=${sy(0)} y2=${sy(0)} stroke="rgba(154,166,180,.45)" />
      <path d=${d} fill="none" stroke="var(--series-1)" stroke-width="2" stroke-linejoin="round" />
      ${hover !== null && html`<line x1=${sx(xs[hover])} x2=${sx(xs[hover])} y1=${T} y2=${H - B} stroke="rgba(232,237,243,.35)" />
        <circle cx=${sx(xs[hover])} cy=${sy(ys[hover])} r="5" fill="var(--series-1)" stroke="var(--bg)" stroke-width="2" />`}
      <text x=${L} y=${H - 6}>${new Date(x0).toLocaleDateString()}</text>
      <text x=${W - R} y=${H - 6} text-anchor="end">${new Date(x1).toLocaleDateString()}</text>
    </svg>
    <div class="tooltip" aria-live="polite">${hover === null ? "Touch the chart for values" : `${new Date(xs[hover]).toLocaleDateString()} · ${format(ys[hover])}`}</div>
  </div>`;
}

export function BarChart({ bars, height = 170, format = (v) => num(v, 2, true) }) {
  const [hover, setHover] = useState(null);
  if (!bars || !bars.length) return html`<div class="faint">No data yet.</div>`;
  const W = 640, H = height, L = 46, R = 10, T = 10, B = 24;
  const vals = bars.map((b) => b.value);
  const vmin = Math.min(0, ...vals), vmax = Math.max(0, ...vals);
  const span = (vmax - vmin) || 1;
  const sy = (v) => T + (1 - (v - vmin) / span) * (H - T - B);
  const bw = (W - L - R) / bars.length;
  return html`<div>
    <svg class="chart" viewBox=${`0 0 ${W} ${H}`} role="img" aria-label="Bar chart" onMouseLeave=${() => setHover(null)}>
      <line class="grid" x1=${L} x2=${W - R} y1=${sy(vmax)} y2=${sy(vmax)} />
      <text x=${L - 6} y=${sy(vmax) + 4} text-anchor="end">${format(vmax)}</text>
      <text x=${L - 6} y=${sy(vmin) + 4} text-anchor="end">${format(vmin)}</text>
      <line x1=${L} x2=${W - R} y1=${sy(0)} y2=${sy(0)} stroke="rgba(154,166,180,.45)" />
      ${bars.map((b, i) => {
        const y = Math.min(sy(b.value), sy(0)), h = Math.max(Math.abs(sy(b.value) - sy(0)), 1);
        return html`<g onMouseEnter=${() => setHover(i)} onClick=${() => setHover(i)} onTouchStart=${() => setHover(i)}>
          <rect x=${L + i * bw} y=${T} width=${bw} height=${H - T - B} fill="transparent" />
          <rect x=${L + i * bw + 2} y=${y} width=${Math.max(bw - 4, 2)} height=${h} rx="3"
            fill=${b.value >= 0 ? "var(--series-1)" : "var(--series-8)"} opacity=${hover === null || hover === i ? 1 : 0.55} />
        </g>`;
      })}
      ${bars.length <= 12 && bars.map((b, i) => html`<text x=${L + i * bw + bw / 2} y=${H - 6} text-anchor="middle">${b.short || b.label}</text>`)}
    </svg>
    <div class="tooltip" aria-live="polite">${hover === null ? "Touch a bar for its value" : `${bars[hover].label}: ${format(bars[hover].value)}`}</div>
  </div>`;
}

// ---------------------------------------------------------------- toast
let toastSetter = null;
export function Toaster() {
  const [msg, setMsg] = useState(null);
  useEffect(() => { toastSetter = setMsg; return () => { toastSetter = null; }; }, []);
  useEffect(() => { if (!msg) return; const t = setTimeout(() => setMsg(null), 3200); return () => clearTimeout(t); }, [msg]);
  return msg ? html`<div class="toast" role="status">${msg}</div>` : null;
}
export const toast = (m) => toastSetter && toastSetter(m);
