// All screens of the sportpred Android app.
import { html, useEffect, useMemo, useState } from "./vendor/preact-htm.js";
import { api, session, slip, subscribe } from "./api.js";
import {
  BarChart, ClassBadge, Empty, LineChart, Loader, Notice, ProbBar, ResultBadge, RiskBadge, StatusBadge,
  SuggestionCard, bookName, deviceTz, num, odds, pct, setUserTz, toast, useApi, when,
} from "./components.js";

export function useSlip() {
  const [, force] = useState(0);
  useEffect(() => subscribe(() => force((x) => x + 1)), []);
  return slip.legs;
}
const go = (hash) => { location.hash = hash; };
const addToSlip = (s, source = "best_suggestions") => {
  if (slip.add({ ...s, source })) toast("Added to your test slip");
};

// =============================================================== HOME
export function Home() {
  const st = useApi("/home");
  useSlip();
  return html`<${Loader} state=${st}>${(d) => html`
    <${Notice} kind="info">${d.disclaimer}<//>
    <div class="kpis">
      <div class="kpi"><div class="label">Upcoming fixtures</div><div class="value">${d.upcoming_fixtures}</div></div>
      <div class="kpi"><div class="label">Value selections</div><div class="value">${(d.counts.higher_confidence || 0) + (d.counts.potential_value || 0)}</div></div>
      <div class="kpi"><div class="label">Higher risk</div><div class="value">${d.counts.higher_risk || 0}</div></div>
      ${session.token && html`<div class="kpi"><div class="label">My open picks</div><div class="value">${d.open_picks ?? 0}</div></div>`}
    </div>
    <div class="faint">Data updated ${d.data_last_updated ? when(d.data_last_updated) : "never"} · live model: ${d.active_model === "market" ? "market consensus" : d.active_model}</div>
    <div class="section-title">Best suggestions right now</div>
    ${d.top_suggestions.length ? d.top_suggestions.map((s, i) => html`<${SuggestionCard} key=${s.prediction_id} s=${s} rank=${i + 1}
        inSlip=${slip.has(s.prediction_id)} onAdd=${addToSlip} />`)
      : html`<div class="card"><${Empty} icon="◎"><b>${d.message}</b><div class="faint" style="margin-top:6px">The app never forces a pick. Most days most matches are correctly classified as “no bet”.</div><//></div>`}
    <a class="btn block" href="#/suggestions">See all suggestions →</a>
    <div class="section-title">Explore</div>
    <div class="tiles">
      <a class="tile" href="#/sports"><span class="ico">⚽</span><span class="t">Sports</span><span class="faint">Competitions, fixtures, match analysis</span></a>
      <a class="tile" href="#/strategies"><span class="ico">♟</span><span class="t">Strategies</span><span class="faint">Approaches & risk</span></a>
      <a class="tile" href="#/report"><span class="ico">☰</span><span class="t">Daily intelligence</span><span class="faint">Today's report</span></a>
      <a class="tile" href="#/performance"><span class="ico">📈</span><span class="t">Performance</span><span class="faint">Model & your picks</span></a>
    </div>
    ${d.model_status && html`<div class="section-title">Model status</div>
      <div class="card small">Out-of-sample test since ${d.model_status.test_from}: ${d.model_status.test_matches.toLocaleString()} matches.
        Model log loss ${num(d.model_status.log_loss, 4)} vs closing market ${num(d.model_status.closing_log_loss, 4)} (lower is better — the closing market remains the benchmark to beat).</div>`}
  `}<//>`;
}

// =============================================================== SPORTS
export function Sports() {
  const sports = useApi("/sports");
  return html`<${Loader} state=${sports}>${(list) => html`
    ${list.map((s) => html`<div class=${`card ${s.status === "connected" ? "click" : ""}`} onClick=${() => s.status === "connected" && go("#/competitions")}>
      <div class="row between"><b>${s.name}</b>
        <span class=${`badge ${s.status === "connected" ? "st-historically_validated" : "st-untested"}`}>${s.status === "connected" ? "✔ Connected" : "Not connected"}</span></div>
      <div class="faint" style="margin-top:4px">${s.detail}</div></div>`)}
    <${Notice} kind="warn">Only sports with a real, connected data source are shown as available. Other sports need a data provider first — no data is invented.<//>
  `}<//>`;
}

export function Competitions() {
  const st = useApi("/competitions?sport=football");
  return html`<${Loader} state=${st}>${(list) => {
    const sorted = [...list].sort((a, b) => (b.enabled - a.enabled) || (b.upcoming - a.upcoming) || a.tier - b.tier);
    return html`${sorted.map((c) => html`<div class="card tight click" onClick=${() => go(`#/league/${c.code}`)}>
      <div class="row between"><div class="col"><b>${c.name}</b><span class="faint">${c.country}${c.enabled ? "" : " · not enabled in Model Settings"}</span></div>
      <span class="num muted">${c.upcoming} upcoming ›</span></div></div>`)}`;
  }}<//>`;
}

export function League({ code }) {
  const st = useApi(`/fixtures?league=${code}&days=30`);
  return html`<${Loader} state=${st}>${(list) => list.length ? html`${list.map((f) => html`<${FixtureRow} f=${f} />`)}`
    : html`<${Empty} icon="📅">No upcoming fixtures in the latest provider file for this competition. The provider updates fixtures around Tuesday and Friday.<//>`}<//>`;
}

function FixtureRow({ f }) {
  const p = f.probs_1x2 || {};
  return html`<div class="card tight click" onClick=${() => go(`#/event/${f.match_id}`)}>
    <div class="row between"><span class="faint">${when(f.start_utc)} · ${f.competition}</span>
      ${f.best_class && f.best_class !== "no_bet" && html`<${ClassBadge} cls=${f.best_class} label=${f.best_class === "higher_risk" ? "Higher risk" : "Value"} />`}</div>
    <div class="event-name" style="margin-top:4px">${f.home_team} v ${f.away_team}</div>
    ${f.has_prediction && html`<div class="faint num">Home ${pct(p.H, 0)} · Draw ${pct(p.D, 0)} · Away ${pct(p.A, 0)}</div>`}
  </div>`;
}

export function EventPage({ id }) {
  const st = useApi(`/events/${id}`);
  useSlip();
  return html`<${Loader} state=${st}>${(e) => html`
    <div class="card">
      <div class="faint">⚽ ${e.competition} · ${when(e.start_utc)}</div>
      <div class="event-name" style="font-size:20px;margin-top:4px">${e.home_team} v ${e.away_team}</div>
      ${e.score && html`<div class="big">${e.score}</div>`}
      <div class="faint">Source: ${e.data_source}</div>
    </div>
    <div class="section-title">Markets</div>
    ${e.selections.length ? e.selections.map((s) => html`<${SuggestionCard} key=${s.prediction_id} s=${s}
      inSlip=${slip.has(s.prediction_id)} onAdd=${(x) => addToSlip(x, "custom")} />`)
      : html`<${Empty}>No current prediction for this match.<//>`}
    ${e.explanation && html`<div class="section-title">Model context (second opinion)</div>
      <div class="card small">
        <div>Expected goals (Dixon-Coles): <b>${num(e.explanation.expected_goals?.home)} – ${num(e.explanation.expected_goals?.away)}</b></div>
        <div>Attack vs league average: ${e.home_team} ${num(e.explanation.attack_vs_avg_pct?.home, 0, true)}% · ${e.away_team} ${num(e.explanation.attack_vs_avg_pct?.away, 0, true)}%</div>
        <div>Goals conceded vs average: ${e.home_team} ${num(e.explanation.defence_vs_avg_pct?.home, 0, true)}% · ${e.away_team} ${num(e.explanation.defence_vs_avg_pct?.away, 0, true)}% (negative = better defence)</div>
        <div>Elo: ${e.explanation.elo?.home} v ${e.explanation.elo?.away} · Rest days: ${e.explanation.rest_days?.home ?? "—"} v ${e.explanation.rest_days?.away ?? "—"}</div>
      </div>`}
    ${(e.missing_info || []).length > 0 && html`<${Notice} kind="warn"><b>Missing information</b><ul class="reasons">${e.missing_info.map((m) => html`<li>${m}</li>`)}</ul><//>`}
    <div class="section-title">Recent form (league games)</div>
    ${["home", "away"].map((side) => html`<div class="card scroll-x"><b>${side === "home" ? e.home_team : e.away_team}</b>
      <table class="table"><thead><tr><th>Date</th><th>H/A</th><th>Opponent</th><th>Score</th><th>Res</th></tr></thead>
      <tbody>${(e.form[side] || []).map((r) => html`<tr><td>${r.date}</td><td>${r.venue}</td><td>${r.opponent}</td><td>${r.gf}-${r.ga}</td><td>${r.result}</td></tr>`)}</tbody></table></div>`)}
    ${e.table.length > 0 && html`<div class="section-title">League table</div><div class="card scroll-x"><table class="table">
      <thead><tr><th>#</th><th>Team</th><th>P</th><th>GD</th><th>Pts</th></tr></thead>
      <tbody>${e.table.map((r) => html`<tr class=${r.team === e.home_team || r.team === e.away_team ? "hl" : ""}><td>${r.pos}</td><td>${r.team}</td><td>${r.played}</td><td>${r.gd}</td><td>${r.points}</td></tr>`)}</tbody></table></div>`}
  `}<//>`;
}

// =============================================================== BEST SUGGESTIONS
const CLASSES = [["higher_confidence", "Higher confidence"], ["potential_value", "Potential value"], ["higher_risk", "Higher risk"], ["no_bet", "No bet"]];
export function Suggestions() {
  const [classes, setClasses] = useState(["higher_confidence", "potential_value", "higher_risk"]);
  const [sort, setSort] = useState("score");
  const [showFilters, setShowFilters] = useState(false);
  const [f, setF] = useState({ market: "", league: "", min_odds: "", min_ev: "", confidence: "", risk: "" });
  useSlip();
  const qs = new URLSearchParams({ classes: classes.join(","), sort, limit: "200" });
  Object.entries(f).forEach(([k, v]) => { if (v !== "") qs.set(k, k === "min_ev" ? String(parseFloat(v) / 100) : v); });
  const st = useApi(`/suggestions?${qs}`, []);
  const toggle = (c) => setClasses((cs) => cs.includes(c) ? cs.filter((x) => x !== c) : [...cs, c]);
  return html`
    <div class="chips" role="group" aria-label="Classification filter">
      ${CLASSES.map(([c, l]) => html`<button class=${`chip ${classes.includes(c) ? "on" : ""}`} aria-pressed=${classes.includes(c)} onClick=${() => toggle(c)}>${l}</button>`)}
    </div>
    <div class="row" style="margin:10px 0">
      <select aria-label="Sort by" value=${sort} onChange=${(e) => setSort(e.target.value)}>
        <option value="score">Rank (strongest first)</option><option value="ev">Highest expected value</option>
        <option value="confidence">Highest confidence</option><option value="probability">Highest probability</option>
        <option value="odds">Best odds</option><option value="uncertainty">Lowest uncertainty</option>
      </select>
      <button class="btn" onClick=${() => setShowFilters(!showFilters)} aria-expanded=${showFilters}>Filters</button>
    </div>
    ${showFilters && html`<div class="card">
      <label class="field">Sport<select disabled><option>Football</option></select></label>
      <label class="field">Market<select value=${f.market} onChange=${(e) => setF({ ...f, market: e.target.value })}><option value="">All</option><option value="1X2">Match result</option><option value="OU25">Over/under 2.5</option></select></label>
      <label class="field">Competition code (e.g. E1)<input value=${f.league} onInput=${(e) => setF({ ...f, league: e.target.value.toUpperCase() })} /></label>
      <div class="row"><label class="field grow">Min odds<input inputmode="decimal" value=${f.min_odds} onInput=${(e) => setF({ ...f, min_odds: e.target.value })} /></label>
        <label class="field grow">Min EV %<input inputmode="decimal" value=${f.min_ev} onInput=${(e) => setF({ ...f, min_ev: e.target.value })} /></label></div>
      <div class="row"><label class="field grow">Min confidence<select value=${f.confidence} onChange=${(e) => setF({ ...f, confidence: e.target.value })}><option value="">Any</option><option value="medium">Medium</option><option value="high">High</option></select></label>
        <label class="field grow">Risk<select value=${f.risk} onChange=${(e) => setF({ ...f, risk: e.target.value })}><option value="">Any</option><option value="low">Lower variance</option><option value="medium">Medium</option><option value="high">High variance</option></select></label></div>
    </div>`}
    <${Loader} state=${st}>${(d) => html`
      ${d.message && html`<${Notice} kind="info"><b>${d.message}</b> Tick “No bet” above to browse every prediction anyway and test it on your slip.<//>`}
      ${d.items.length === 0 && !d.message && html`<${Empty}>No selections match these filters.<//>`}
      ${d.items.map((s, i) => html`<${SuggestionCard} key=${s.prediction_id} s=${s} rank=${i + 1} inSlip=${slip.has(s.prediction_id)} onAdd=${addToSlip} />`)}
    `}<//>`;
}

// =============================================================== STRATEGIES
export function Strategies() {
  const st = useApi("/strategies");
  useSlip();
  return html`<${Loader} state=${st}>${(list) => html`
    <${Notice} kind="info">Strategies are judged on out-of-sample history and forward paper trading. No strategy guarantees profit; probability of winning and expected profit are shown separately.<//>
    ${list.map((s) => html`<${StrategyCard} s=${s} />`)}
  `}<//>`;
}

function StrategyCard({ s }) {
  const h = s.historical;
  return html`<div class="card" data-testid="strategy">
    <div class="row between wrap"><b style="font-size:16px">${s.name}</b>
      <div class="row" style="gap:6px">${s.status && html`<${StatusBadge} status=${s.status} label=${s.status_label} />`}
        ${["bankroll", "by_league"].includes(s.key) ? null : html`<span class=${`badge ${s.recommended ? "cls-potential_value" : "cls-no_bet"}`}>${s.recommended ? "Has picks today" : "Not recommended now"}</span>`}</div></div>
    <div class="muted small" style="margin-top:6px">${s.why}</div>
    ${s.summary && html`<div class="stats">
      <div class="stat"><div class="l">Picks</div><div class="v">${s.summary.count}</div></div>
      <div class="stat"><div class="l">Avg win chance</div><div class="v">${pct(s.summary.avg_prob, 0)}</div></div>
      <div class="stat"><div class="l">Avg EV</div><div class="v">${pct(s.summary.avg_ev, 1, true)}</div></div>
      <div class="stat"><div class="l">Stake total</div><div class="v">${num(s.summary.total_stake)}</div></div>
      <div class="stat"><div class="l">Max loss</div><div class="v neg">${num(-s.summary.max_loss)}</div></div>
      <div class="stat"><div class="l">All lose chance</div><div class="v">${pct(s.summary.chance_all_lose, 0)}</div></div></div>`}
    ${(s.qualifying || []).length > 0 && html`<div class="section-title" style="margin-top:12px">Qualifying picks</div>
      ${s.qualifying.map((q) => html`<div class="row between small" style="padding:6px 0;border-bottom:1px solid var(--border)">
        <span class="grow ellipsis">${q.event} · ${q.selection}</span><span class="num">${odds(q.odds)} · ${pct(q.prob, 0)} · EV ${pct(q.ev, 1, true)}</span></div>`)}`}
    ${(s.combinations || []).length > 0 && html`<div class="section-title" style="margin-top:12px">Possible doubles</div>
      ${s.combinations.map((c) => html`<div class="card tight">
        <div class="small">${c.legs.map((l) => l.event).join(" + ")}</div>
        <div class="row between small num"><span>Odds ${odds(c.combined_odds)} · win chance ${pct(c.combined_prob, 1)}</span><span>EV ${pct(c.expected_value, 1, true)}</span></div>
        <div class="faint">Stake ${num(c.stake)} → return ${num(c.potential_return)} or lose ${num(c.potential_loss)}</div></div>`)}`}
    ${s.options && html`<ul class="reasons">${s.options.map((o) => html`<li><b>${o.method}:</b> ${o.detail}</li>`)}</ul>
      <div class="faint" style="margin-top:6px">Limits: ${s.limits.per_pick_pct}% per pick · ${s.limits.per_event_pct}% per event · ${s.limits.per_day_pct}% per day · ${s.limits.per_competition_pct}% per competition per day</div>
      <div class="faint">${s.evidence}</div>`}
    ${s.leagues && html`<div class="scroll-x"><table class="table"><thead><tr><th>League</th><th>Bets</th><th>Avg CLV</th><th>Margin</th></tr></thead>
      <tbody>${s.leagues.map((l) => html`<tr><td>${l.name}</td><td>${l.bets}</td><td class=${l.clv_ci_low > 0 ? "pos" : ""}>${pct(l.avg_clv, 1, true)}</td><td>${pct(l.margin, 1)}</td></tr>`)}</tbody></table></div>`}
    ${h && html`<details><summary>Historical validation</summary><div class="small">${h.note}. ${h.bets} out-of-sample bets, hit rate ${pct(h.hit_rate, 0)}, avg odds ${odds(h.avg_odds)},
      yield ${pct(h.flat_yield, 1, true)} (95% CI ${pct(h.yield_ci_low, 1, true)} to ${pct(h.yield_ci_high, 1, true)}), closing line value ${pct(h.avg_clv, 1, true)} (95% CI ${pct(h.clv_ci_low, 1, true)} to ${pct(h.clv_ci_high, 1, true)}).</div></details>`}
    ${s.paper_trading && html`<div class="faint" style="margin-top:6px">Forward paper trading: ${s.paper_trading.settled} settled bets${s.paper_trading.status_label ? ` · ${s.paper_trading.status_label}` : ""}</div>`}
    ${(s.risks || []).length > 0 && html`<details><summary>Risks & assumptions</summary><ul class="reasons">${s.risks.map((r) => html`<li>${r}</li>`)}${(s.assumptions || []).map((r) => html`<li>${r}</li>`)}</ul></details>`}
  </div>`;
}

// =============================================================== TEST MY PICKS (slip)
export function SlipPage() {
  const legs = useSlip();
  const [mode, setMode] = useState("singles");
  const [stake, setStake] = useState(String(session.user?.settings?.default_stake ?? 10));
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const multiple = mode === "multiple" && legs.length > 1;
  const ids = legs.map((l) => l.prediction_id);
  useEffect(() => {
    setPreview(null);
    const s = parseFloat(stake);
    if (!multiple || !(s > 0)) return;
    api("/slips/preview", { method: "POST", body: { prediction_ids: ids, stake: s } }).then(setPreview).catch(() => setPreview(null));
  }, [ids.join(","), stake, mode]);
  const save = async () => {
    setErr(null);
    const s = parseFloat(stake);
    if (!(s > 0)) { setErr("Enter a positive virtual stake."); return; }
    if (!session.token) { go("#/login?next=slip"); return; }
    setBusy(true);
    try {
      if (multiple) {
        await api("/slips", { method: "POST", body: { prediction_ids: ids, stake: s, source: legs[0].source || "custom" } });
      } else {
        for (const l of legs) await api("/slips", { method: "POST", body: { prediction_ids: [l.prediction_id], stake: s, source: l.source || "custom" } });
      }
      slip.clear();
      toast("Saved to My Picks — it will be tracked until the result is verified.");
      go("#/picks");
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  if (!legs.length) return html`<${Empty} icon="🧾"><b>Your test slip is empty.</b><div class="faint" style="margin:6px 0 14px">Add selections from Best Suggestions, Strategies or any match. Nothing here is a real bet.</div>
    <a class="btn primary" href="#/suggestions">Browse suggestions</a><//>`;
  const sumStake = (parseFloat(stake) || 0) * (multiple ? 1 : legs.length);
  return html`
    <${Notice} kind="info">Simulated slip — no real money, no bookmaker. Odds and probabilities are frozen when you save.<//>
    ${legs.map((l) => html`<div class="card tight" data-testid="slip-leg"><div class="row between">
      <div class="grow"><div class="ellipsis"><b>${l.event}</b></div><div class="faint">${l.competition} · ${when(l.start_utc)}</div>
        <div class="small">${l.market_label}: <b>${l.selection_label}</b> @ <b class="num">${odds(l.best_odds)}</b> <span class="faint">${bookName(l.bookmaker)}</span></div>
        <div class="faint">Model ${pct(l.model_prob)} · EV ${pct(l.expected_value, 1, true)} · <${ClassBadge} cls=${l.class} label=${l.class_label} /></div></div>
      <button class="iconbtn" aria-label=${`Remove ${l.event}`} onClick=${() => slip.remove(l.prediction_id)}>✕</button></div></div>`)}
    <div class="seg" role="tablist">
      <button class=${mode === "singles" ? "on" : ""} onClick=${() => setMode("singles")}>${legs.length > 1 ? `${legs.length} singles` : "Single"}</button>
      <button class=${mode === "multiple" ? "on" : ""} disabled=${legs.length < 2} onClick=${() => setMode("multiple")}>Multiple</button>
    </div>
    <label class="field">Virtual stake ${multiple ? "" : "per selection"}<input inputmode="decimal" value=${stake} onInput=${(e) => setStake(e.target.value)} data-testid="stake" /></label>
    <div class="card">
      ${multiple ? (preview ? html`
        ${preview.same_match_conflict && html`<${Notice} kind="error">Two selections are from the same match. Their outcomes are correlated, so they cannot be combined.<//>`}
        <div class="stats">
          <div class="stat"><div class="l">Combined odds</div><div class="v">${odds(preview.combined_odds)}</div></div>
          <div class="stat"><div class="l">Win chance</div><div class="v">${pct(preview.combined_prob)}</div></div>
          <div class="stat"><div class="l">Expected value</div><div class=${`v ${preview.expected_value > 0 ? "pos" : "neg"}`}>${pct(preview.expected_value, 1, true)}</div></div>
          <div class="stat"><div class="l">Potential return</div><div class="v">${num(preview.potential_return)}</div></div>
          <div class="stat"><div class="l">Potential profit</div><div class="v">${num(preview.potential_profit)}</div></div>
          <div class="stat"><div class="l">Potential loss</div><div class="v neg">${num(-parseFloat(stake))}</div></div></div>
        <div class="faint" style="margin-top:8px">${preview.independence_note}</div>` : html`<div class="faint">Calculating…</div>`)
      : html`<div class="stats">
          <div class="stat"><div class="l">Total stake</div><div class="v">${num(sumStake)}</div></div>
          <div class="stat"><div class="l">Max return</div><div class="v">${num(legs.reduce((a, l) => a + l.best_odds * (parseFloat(stake) || 0), 0))}</div></div>
          <div class="stat"><div class="l">Expected profit</div><div class="v">${num(legs.reduce((a, l) => a + (l.expected_value || 0) * (parseFloat(stake) || 0), 0), 2, true)}</div></div></div>
        <div class="faint" style="margin-top:8px">Win probability and expected profit are different things: a pick can be likely to win and still be poor value.</div>`}
    </div>
    ${err && html`<${Notice} kind="error">${err}<//>`}
    <button class="btn primary block" disabled=${busy || (multiple && preview?.same_match_conflict)} onClick=${save} data-testid="save-slip">
      ${session.token ? (busy ? "Saving…" : "Save to My Picks") : "Log in to save"}</button>
    <button class="btn block" style="margin-top:8px" onClick=${() => slip.clear()}>Clear slip</button>`;
}

// =============================================================== MY PICKS
const GROUPS = [["upcoming", "Upcoming"], ["live", "Live"], ["awaiting", "Awaiting result"], ["won", "Won"], ["lost", "Lost"], ["void", "Void"], ["cancelled", "Cancelled"]];
export function Picks() {
  const st = useApi(session.token ? "/slips" : null);
  const [group, setGroup] = useState("upcoming");
  if (!session.token) return html`<${LoginPrompt} what="see and track your picks" />`;
  return html`<${Loader} state=${st}>${(list) => {
    const counts = Object.fromEntries(GROUPS.map(([g]) => [g, list.filter((s) => s.group === g).length]));
    const shown = list.filter((s) => s.group === group);
    return html`<div class="chips" role="tablist">${GROUPS.map(([g, l]) => html`<button role="tab" aria-selected=${group === g}
        class=${`chip ${group === g ? "on" : ""}`} onClick=${() => setGroup(g)}>${l} ${counts[g] ? `(${counts[g]})` : ""}</button>`)}</div>
      <div style="height:10px"></div>
      ${shown.length ? shown.map((s) => html`<${SlipRow} s=${s} />`) : html`<${Empty} icon="🗂">No picks in “${GROUPS.find((x) => x[0] === group)[1]}”.<//>`}`;
  }}<//>`;
}

function SlipRow({ s }) {
  const first = s.legs[0] || {};
  return html`<div class="card click" onClick=${() => go(`#/picks/${s.id}`)} data-testid="pick-row">
    <div class="row between"><span class="faint">${s.kind === "multiple" ? `${s.legs.length}-fold multiple` : `⚽ ${first.competition}`}</span>
      <${ResultBadge} result=${s.status === "open" ? (s.group === "awaiting" ? "pending" : "open") : s.status} /></div>
    <div class="event-name" style="margin-top:4px">${s.kind === "multiple" ? s.legs.map((l) => l.event).join(" · ") : first.event}</div>
    <div class="small">${s.legs.map((l) => `${l.selection_label} @ ${odds(l.odds_taken)}`).join(" + ")}</div>
    <div class="row between small num" style="margin-top:6px"><span>Stake ${num(s.stake)} · odds ${odds(s.combined_odds)}</span>
      <span>${s.pnl === null || s.pnl === undefined ? `Return ${num(s.potential_return)}` : html`<b class=${s.pnl >= 0 ? "pos" : "neg"}>${num(s.pnl, 2, true)}</b>`}</span></div>
    <div class="faint">${s.settled_at ? `Settled ${when(s.settled_at)}` : `Kick-off ${when(s.first_event_start)}`}</div>
  </div>`;
}

export function PickDetail({ id }) {
  const st = useApi(`/slips/${id}`);
  const cancel = async () => {
    try { await api(`/slips/${id}/cancel`, { method: "POST" }); toast("Pick cancelled"); st.reload(); } catch (e) { toast(e.message); }
  };
  return html`<${Loader} state=${st}>${(s) => html`
    <div class="card">
      <div class="row between"><b>${s.kind === "multiple" ? `${s.legs.length}-fold multiple` : "Single"}</b><${ResultBadge} result=${s.status} /></div>
      <div class="stats">
        <div class="stat"><div class="l">Stake</div><div class="v">${num(s.stake)}</div></div>
        <div class="stat"><div class="l">Odds</div><div class="v">${odds(s.combined_odds)}</div></div>
        <div class="stat"><div class="l">${s.pnl === null ? "Potential return" : "Profit/loss"}</div>
          <div class=${`v ${s.pnl > 0 ? "pos" : s.pnl < 0 ? "neg" : ""}`}>${s.pnl === null ? num(s.potential_return) : num(s.pnl, 2, true)}</div></div>
        <div class="stat"><div class="l">Win chance at save</div><div class="v">${pct(s.combined_prob)}</div></div>
        <div class="stat"><div class="l">EV at save</div><div class="v">${pct(s.expected_value, 1, true)}</div></div>
        <div class="stat"><div class="l">Source</div><div class="v small">${s.source}</div></div></div>
      ${s.note && html`<div class="faint" style="margin-top:8px">${s.note}</div>`}
    </div>
    <div class="section-title">Selections (frozen when saved)</div>
    ${s.legs.map((l) => html`<div class="card">
      <div class="row between"><span class="faint">⚽ ${l.competition} · ${when(l.event_start)}</span><${ResultBadge} result=${l.result} /></div>
      <div class="event-name">${l.event}</div>
      <div class="small">${l.market}: <b>${l.selection_label}</b> @ <b>${odds(l.odds_taken)}</b> (${bookName(l.bookmaker)})</div>
      <${ProbBar} model=${l.model_prob} market=${l.fair_prob} implied=${l.implied_prob} />
      <div class="faint">EV at save ${pct(l.expected_value, 1, true)} · confidence ${l.confidence} · verdict ${l.verdict} · model ${l.model}</div>
      ${l.final_score && html`<div class="small" style="margin-top:6px">Final score <b>${l.final_score}</b></div>`}
      ${l.settlement_note && html`<div class="faint">${l.settlement_note}</div>`}
      ${l.snapshot && (l.snapshot.reasons || []).length > 0 && html`<details><summary>Reasons at the time of selection</summary><ul class="reasons">${l.snapshot.reasons.map((r) => html`<li>${r}</li>`)}</ul></details>`}
    </div>`)}
    <div class="section-title">History</div>
    <div class="card"><div class="timeline">${(s.history || []).map((h) => html`<div class="ev"><div class="small"><b>${h.event}</b></div><div class="faint">${when(h.at)}${h.detail ? ` · ${h.detail}` : ""}</div></div>`)}</div></div>
    ${s.status === "open" && new Date(s.first_event_start + "Z") > new Date() && html`<button class="btn danger block" onClick=${cancel}>Cancel this pick</button>`}
  `}<//>`;
}

// =============================================================== PERFORMANCE
export function Performance() {
  const [tab, setTab] = useState(session.token ? "me" : "model");
  return html`<div class="seg" role="tablist">
      ${[["me", "My picks"], ["paper", "Paper trading"], ["model", "Model"], ["backtest", "Backtest"]].map(([k, l]) =>
        html`<button role="tab" aria-selected=${tab === k} class=${tab === k ? "on" : ""} onClick=${() => setTab(k)}>${l}</button>`)}
    </div>
    ${tab === "me" ? html`<${MyPerformance} />` : html`<${ModelPerformance} tab=${tab} />`}`;
}

function MyPerformance() {
  const st = useApi(session.token ? "/performance/me" : null);
  if (!session.token) return html`<${LoginPrompt} what="see your performance" />`;
  return html`<${Loader} state=${st}>${(p) => !p.settled ? html`<${Empty} icon="📈">${p.message} ${p.open} open pick(s) are being tracked.<//>` : html`
    <div class="kpis">
      <div class="kpi"><div class="label">Settled picks</div><div class="value">${p.settled}</div></div>
      <div class="kpi"><div class="label">Won / lost</div><div class="value">${p.won} / ${p.lost}</div></div>
      <div class="kpi"><div class="label">Win rate</div><div class="value">${pct(p.win_rate, 0)}</div></div>
      <div class="kpi"><div class="label">Net profit/loss</div><div class=${`value ${p.net_pnl >= 0 ? "pos" : "neg"}`}>${num(p.net_pnl, 2, true)}</div></div>
      <div class="kpi"><div class="label">Yield</div><div class="value">${pct(p.yield, 1, true)}</div></div>
      <div class="kpi"><div class="label">ROI on bankroll</div><div class="value">${pct(p.roi_on_bankroll, 1, true)}</div></div>
      <div class="kpi"><div class="label">Total stakes</div><div class="value">${num(p.total_stake)}</div></div>
      <div class="kpi"><div class="label">Average odds</div><div class="value">${odds(p.average_odds)}</div></div>
    </div>
    <div class="card"><b>Cumulative virtual profit/loss</b><${LineChart} yLabel="Cumulative profit" points=${p.curve.map((c) => ({ x: c.at + "Z", y: c.cumulative_pnl }))} /></div>
    <div class="card"><b>Profit/loss by month</b><${BarChart} bars=${p.breakdown.month.map((m) => ({ label: m.key, short: m.key.slice(5), value: m.pnl }))} /></div>
    ${[["sport", "By sport"], ["league", "By competition"], ["market", "By market"], ["strategy", "By strategy / source"]].map(([k, t]) => html`
      <div class="card scroll-x"><b>${t}</b><table class="table"><thead><tr><th></th><th>Picks</th><th>Win</th><th>P/L</th><th>Yield</th></tr></thead>
      <tbody>${p.breakdown[k].map((r) => html`<tr><td>${r.key}</td><td>${r.bets}</td><td>${pct(r.win_rate, 0)}</td><td class=${r.pnl >= 0 ? "pos" : "neg"}>${num(r.pnl, 2, true)}</td><td>${pct(r.yield, 1, true)}</td></tr>`)}</tbody></table></div>`)}
    <div class="faint">${p.note} Small samples are noisy: judge after hundreds of picks, not dozens.</div>
  `}<//>`;
}

function ModelPerformance({ tab }) {
  const st = useApi("/performance/model");
  return html`<${Loader} state=${st}>${(d) => {
    if (tab === "paper") {
      const p = d.paper_trading;
      return html`<${Notice} kind="info">${p.description}. This forward test cannot be affected by hindsight.<//>
        <div class="kpis"><div class="kpi"><div class="label">Settled</div><div class="value">${p.settled}</div></div>
        <div class="kpi"><div class="label">Open</div><div class="value">${p.open}</div></div>
        <div class="kpi"><div class="label">Profit (units)</div><div class="value">${num(p.profit_units, 2, true)}</div></div>
        <div class="kpi"><div class="label">Avg closing line value</div><div class="value">${pct(p.avg_clv, 1, true)}</div></div></div>
        ${p.settled < 100 && html`<div class="faint">Under evaluation: at least 100 settled paper bets are needed before drawing any conclusion.</div>`}`;
    }
    if (tab === "backtest") {
      return html`<${Notice} kind="info">${d.backtest.description}. Separate from live predictions, paper trading and your picks.<//>
        ${d.backtest.strategies.map((s) => html`<div class="card"><div class="row between"><b>${s.strategy.replace(/_/g, " ")}</b><${StatusBadge} status=${s.status} label=${s.status.replace(/_/g, " ")} /></div>
          <div class="faint">${s.note}</div>
          <div class="stats"><div class="stat"><div class="l">Bets</div><div class="v">${s.bets}</div></div>
          <div class="stat"><div class="l">Yield</div><div class="v">${pct(s.flat_yield, 1, true)}</div></div>
          <div class="stat"><div class="l">CLV</div><div class="v">${pct(s.avg_clv, 1, true)}</div></div></div>
          <div class="faint">Yield 95% CI ${pct(s.yield_ci_low, 1, true)} to ${pct(s.yield_ci_high, 1, true)} · ${s.period}</div></div>`)}`;
    }
    const overall = d.backtest.overall || {};
    return html`<${Notice} kind="info">Probability quality on identical out-of-sample matches since ${d.backtest.test_from}. Lower log loss is better; the closing market is the benchmark.<//>
      <div class="card scroll-x"><table class="table"><thead><tr><th>Model</th><th>Market</th><th>Matches</th><th>Log loss</th><th>vs closing</th><th>Accuracy</th></tr></thead>
      <tbody>${Object.entries(overall).flatMap(([m, r]) => Object.entries(r).map(([mk, x]) => html`<tr>
        <td>${m.replace(/_/g, " ")}</td><td>${mk}</td><td>${x.model.n.toLocaleString()}</td><td>${num(x.model.log_loss, 4)}</td>
        <td>${num(x.vs_closing.mean_diff, 4, true)}</td><td>${pct(x.model.accuracy, 1)}</td></tr>`))}</tbody></table></div>`;
  }}<//>`;
}

// =============================================================== DAILY INTELLIGENCE
export function Report() {
  const [kind, setKind] = useState("");
  const st = useApi(`/reports/latest${kind ? `?kind=${kind}` : ""}`);
  return html`<div class="seg">${[["", "Latest"], ["morning", "Morning"], ["update", "Update"], ["evening", "Evening"]].map(([k, l]) =>
      html`<button class=${kind === k ? "on" : ""} onClick=${() => setKind(k)}>${l}</button>`)}</div>
    <${Loader} state=${st}>${(r) => html`
      <div class="card"><div class="faint">${r.kind} report · ${when(r.generated_at)} · data updated ${r.data_last_updated ? when(r.data_last_updated) : "—"}</div>
        <div style="margin-top:6px"><b>${r.summary}</b></div></div>
      ${(r.best || []).length > 0 && html`<div class="section-title">Strongest value opportunities</div>${r.best.map((s, i) => html`<${SuggestionCard} s=${s} rank=${i + 1} inSlip=${slip.has(s.prediction_id)} onAdd=${addToSlip} />`)}`}
      ${(r.combinations || []).length > 0 && html`<div class="section-title">Possible combination</div>${r.combinations.map((c) => html`<div class="card small">${c.events.join(" + ")}<br/>Odds ${odds(c.combined_odds)} · win chance ${pct(c.combined_prob)} · EV ${pct(c.expected_value, 1, true)}<div class="faint">${c.warning}</div></div>`)}`}
      ${(r.higher_risk || []).length > 0 && html`<div class="section-title">Higher risk (evidence too weak)</div>${r.higher_risk.map((s) => html`<div class="card tight small">${s.event} · ${s.selection_label} @ ${odds(s.best_odds)} · EV ${pct(s.expected_value, 1, true)}</div>`)}`}
      ${(r.changed_predictions || []).length > 0 && html`<div class="section-title">Changed since the previous run</div><div class="card small">${r.changed_predictions.map((c) => html`<div>${c.event}: ${c.from} → <b>${c.to}</b></div>`)}</div>`}
      ${(r.market_movements || []).length > 0 && html`<div class="section-title">Market movements</div><div class="card small">${r.market_movements.map((m) => html`<div>${m.event}: fair ${pct(m.fair_prob_before)} → <b>${pct(m.fair_prob_now)}</b></div>`)}</div>`}
      ${(r.by_league || []).length > 0 && html`<div class="section-title">By competition</div><div class="card scroll-x"><table class="table"><thead><tr><th>Competition</th><th>Matches</th><th>Value picks</th></tr></thead>
        <tbody>${r.by_league.map((l) => html`<tr><td>${l.name}</td><td>${l.matches}</td><td>${l.value_selections}</td></tr>`)}</tbody></table></div>`}
      ${(r.important_fixtures || []).length > 0 && html`<div class="section-title">Important fixtures</div><div class="card small">${r.important_fixtures.map((f) => html`<div>${when(f.start_utc)} · ${f.event} <span class="faint">${f.league}</span></div>`)}</div>`}
      <div class="section-title">Warnings</div><${Notice} kind="warn"><ul class="reasons">${[...(r.warnings || []), r.injury_lineup_info].filter(Boolean).map((w) => html`<li>${w}</li>`)}</ul><//>
      ${r.no_bet && html`<div class="card small"><b>No-bet matches: ${r.no_bet.matches}</b><div class="faint">${r.no_bet.message}</div></div>`}
      ${r.all_time && html`<div class="card small">Paper trading all-time: ${r.all_time.settled} settled · ${num(r.all_time.profit_units, 2, true)} units</div>`}
    `}<//>`;
}

// =============================================================== NOTIFICATIONS
export function Notifications() {
  const st = useApi(session.token ? "/notifications" : null);
  useEffect(() => { if (session.token) api("/notifications/read", { method: "POST", body: {} }).catch(() => {}); }, []);
  if (!session.token) return html`<${LoginPrompt} what="receive notifications" />`;
  return html`<${Loader} state=${st}>${(list) => list.length ? list.map((n) => html`<div class="card click" onClick=${() => n.url && go(n.url)} data-testid="notification">
      <div class="row between"><b>${n.title}</b>${!n.read && html`<span class="badge cls-potential_value">New</span>`}</div>
      <div class="small muted">${n.body}</div><div class="faint">${when(n.created_at)}</div></div>`)
    : html`<${Empty} icon="🔔">No notifications yet.<//>`}<//>`;
}

// =============================================================== MORE
export function More() {
  return html`<div class="tiles">
    <a class="tile" href="#/sports"><span class="ico">⚽</span><span class="t">Sports</span></a>
    <a class="tile" href="#/strategies"><span class="ico">♟</span><span class="t">Strategies</span></a>
    <a class="tile" href="#/performance"><span class="ico">📈</span><span class="t">Performance</span></a>
    <a class="tile" href="#/report"><span class="ico">☰</span><span class="t">Daily intelligence</span></a>
    <a class="tile" href="#/notifications"><span class="ico">🔔</span><span class="t">Notifications</span></a>
    <a class="tile" href="#/settings"><span class="ico">⚙</span><span class="t">Settings</span></a>
  </div>
  <div class="section-title">Responsible use</div>
  <${Responsible} />`;
}

function Responsible() {
  const st = useApi("/responsible-gambling");
  return html`<${Loader} state=${st}>${(r) => html`<div class="card small">${r.message}
    <ul class="reasons">${r.tips.map((t) => html`<li>${t}</li>`)}</ul>
    <div style="margin-top:8px"><b>Help is available:</b></div>
    <ul class="reasons">${r.help.map((h) => html`<li><a href=${h.url} target="_blank" rel="noopener">${h.name}</a></li>`)}</ul></div>`}<//>`;
}

// =============================================================== SETTINGS
const urlB64 = (b64) => {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from([...raw].map((c) => c.charCodeAt(0)));
};

export function Settings() {
  const st = useApi(session.token ? "/me" : null);
  const [draft, setDraft] = useState(null);
  const [msg, setMsg] = useState(null);
  const [pushState, setPushState] = useState("unknown");
  useEffect(() => { if (st.data) { setDraft(JSON.parse(JSON.stringify(st.data))); setUserTz(st.data.timezone); session.setUser(st.data); } }, [st.data]);
  useEffect(() => {
    if (!("serviceWorker" in navigator) || !("PushManager" in window)) { setPushState("unsupported"); return; }
    navigator.serviceWorker.ready.then((r) => r.pushManager.getSubscription()).then((s) => setPushState(s ? "on" : "off")).catch(() => setPushState("off"));
  }, []);
  if (!session.token) return html`<${LoginPrompt} what="change settings" /><div class="section-title">Responsible use</div><${Responsible} />`;
  if (!draft) return html`<${Loader} state=${st}>${() => null}<//>`;
  const n = draft.settings.notifications, lim = draft.settings.limits;
  const setN = (k, v) => setDraft({ ...draft, settings: { ...draft.settings, notifications: { ...n, [k]: v } } });
  const setL = (k, v) => setDraft({ ...draft, settings: { ...draft.settings, limits: { ...lim, [k]: v === "" ? null : parseFloat(v) } } });
  const save = async () => {
    setMsg(null);
    try {
      const out = await api("/me", { method: "PATCH", body: { timezone: draft.timezone, settings: draft.settings } });
      setUserTz(out.timezone); session.setUser({ ...out, created_at: draft.created_at }); toast("Settings saved");
    } catch (e) { setMsg(e.message); }
  };
  const enablePush = async () => {
    try {
      if (!window.isSecureContext) throw new Error("Push needs a secure (https) connection to the server.");
      const perm = await Notification.requestPermission();
      if (perm !== "granted") throw new Error("Notification permission was not granted.");
      const reg = await navigator.serviceWorker.ready;
      const { public_key } = await api("/push/public-key");
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlB64(public_key) });
      await api("/push/subscribe", { method: "POST", body: sub.toJSON() });
      setPushState("on"); toast("Push notifications enabled on this device");
    } catch (e) { setMsg(e.message); }
  };
  const disablePush = async () => {
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription();
    if (sub) { await api("/push/unsubscribe", { method: "POST", body: sub.toJSON() }).catch(() => {}); await sub.unsubscribe(); }
    setPushState("off");
  };
  const toggles = [["reminders", "Reminder before a tracked event"], ["kickoff", "Scheduled kick-off"], ["results", "Result of each leg of a multiple"],
    ["settled", "Pick settled (won / lost / void)"], ["daily_summary", "Evening daily summary"], ["data_changes", "Postponed / rescheduled events"]];
  return html`
    <div class="section-title">Account</div>
    <div class="card"><div class="row between"><span>Logged in as <b>${draft.username}</b></span>
      <button class="btn sm" onClick=${async () => { await api("/auth/logout", { method: "POST" }).catch(() => {}); session.logout(); go("#/"); }}>Log out</button></div>
      <label class="field" style="margin-top:12px">Time zone<input value=${draft.timezone} onInput=${(e) => setDraft({ ...draft, timezone: e.target.value })} list="tzs" />
        <datalist id="tzs">${[deviceTz(), "Europe/London", "Europe/Berlin", "Europe/Zagreb", "Europe/Madrid", "America/New_York", "Asia/Dubai"].map((t) => html`<option value=${t} />`)}</datalist></label>
      <button class="btn sm" onClick=${() => setDraft({ ...draft, timezone: deviceTz() })}>Use this device's time zone (${deviceTz()})</button></div>
    <div class="section-title">Virtual bankroll</div>
    <div class="card"><div class="row">
      <label class="field grow">Bankroll<input inputmode="decimal" value=${draft.settings.bankroll} onInput=${(e) => setDraft({ ...draft, settings: { ...draft.settings, bankroll: parseFloat(e.target.value) || 0 } })} /></label>
      <label class="field grow">Default stake<input inputmode="decimal" value=${draft.settings.default_stake} onInput=${(e) => setDraft({ ...draft, settings: { ...draft.settings, default_stake: parseFloat(e.target.value) || 0 } })} /></label></div>
      <div class="faint">Used for suggested stake ranges and ROI. Virtual money only.</div></div>
    <div class="section-title">Notifications</div>
    <div class="card">
      <div class="switch-row"><span>Push on this device<div class="faint">${pushState === "unsupported" ? "Not supported in this browser" : pushState === "on" ? "Enabled" : "Off — the in-app inbox still works"}</div></span>
        ${pushState === "on" ? html`<button class="btn sm" onClick=${disablePush}>Turn off</button>` : html`<button class="btn sm primary" disabled=${pushState === "unsupported"} onClick=${enablePush}>Enable</button>`}</div>
      ${toggles.map(([k, l]) => html`<label class="switch-row"><span>${l}</span><input type="checkbox" checked=${!!n[k]} onChange=${(e) => setN(k, e.target.checked)} /></label>`)}
      <label class="field" style="margin-top:10px">Remind me this many minutes before kick-off<input inputmode="numeric" value=${n.reminder_minutes} onInput=${(e) => setN("reminder_minutes", parseInt(e.target.value || "0", 10))} /></label>
      <button class="btn sm" onClick=${async () => { try { const r = await api("/push/test", { method: "POST" }); toast(r.sent ? "Test sent" : "Saved to your inbox (no push device connected)"); } catch (e) { toast(e.message); } }}>Send test notification</button>
      <div class="faint" style="margin-top:6px">“Event started” uses the scheduled kick-off: no live-score provider is connected. Injury and line-up alerts are not available yet.</div>
    </div>
    <div class="section-title">Limits (responsible use)</div>
    <div class="card">
      <label class="field">Daily virtual stake limit<input inputmode="decimal" placeholder="no limit" value=${lim.daily_stake ?? ""} onInput=${(e) => setL("daily_stake", e.target.value)} /></label>
      <label class="field">Monthly virtual stake limit<input inputmode="decimal" placeholder="no limit" value=${lim.monthly_stake ?? ""} onInput=${(e) => setL("monthly_stake", e.target.value)} /></label>
      <label class="field">Maximum open picks<input inputmode="numeric" placeholder="no limit" value=${lim.max_open_slips ?? ""} onInput=${(e) => setL("max_open_slips", e.target.value)} /></label>
    </div>
    ${msg && html`<${Notice} kind="error">${msg}<//>`}
    <button class="btn primary block" onClick=${save} data-testid="save-settings">Save settings</button>
    <div class="section-title">Your data</div>
    <div class="card small">
      <div class="row wrap"><button class="btn sm" onClick=${async () => {
          const data = await api("/me/export");
          const a = document.createElement("a");
          a.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
          a.download = "sportpred-my-data.json"; a.click();
        }}>Download my data</button>
        <button class="btn sm danger" onClick=${async () => {
          const pw = prompt("Delete your account and all your picks permanently? Enter your password to confirm.");
          if (!pw) return;
          try { await api("/me", { method: "DELETE", body: { password: pw } }); session.logout(); slip.clear(); go("#/"); toast("Account deleted"); }
          catch (e) { toast(e.message); }
        }}>Delete my account</button></div>
      <div class="faint" style="margin-top:6px">Stored about you: username, password hash, settings, simulated picks, notifications and push-device addresses. No real-money or bookmaker data.</div>
    </div>
    <div class="section-title">Install on Android</div>
    <div class="card small">In Chrome open the ⋮ menu → <b>Install app</b> (or <b>Add to Home screen</b>). sportpred then opens full-screen like any app and can receive push notifications.</div>
    <div class="section-title">Responsible use</div><${Responsible} />`;
}

// =============================================================== LOGIN
function LoginPrompt({ what }) {
  return html`<div class="card"><${Empty} icon="🔐">Log in to ${what}.<//><a class="btn primary block" href="#/login">Log in or create account</a></div>`;
}

export function Login({ next }) {
  const [mode, setMode] = useState("login");
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault(); setErr(null); setBusy(true);
    try {
      const out = await api(`/auth/${mode}`, { method: "POST", body: { username: u, password: p, device: navigator.userAgent.slice(0, 100), timezone: deviceTz() } });
      session.login(out.token, { username: out.username });
      const me = await api("/me"); session.setUser(me); setUserTz(me.timezone);
      go(next ? `#/${next}` : "#/");
    } catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  };
  return html`<div class="login">
    <div class="brand"><img src="icons/icon-192.png" alt="" />sportpred</div>
    <div class="muted" style="margin-bottom:16px">Sports intelligence & simulated picks. No real bets.</div>
    <div class="seg"><button class=${mode === "login" ? "on" : ""} onClick=${() => setMode("login")}>Log in</button><button class=${mode === "register" ? "on" : ""} onClick=${() => setMode("register")}>Create account</button></div>
    <form onSubmit=${submit} class="card">
      <label class="field">Username<input autocomplete="username" value=${u} onInput=${(e) => setU(e.target.value)} data-testid="username" required /></label>
      <label class="field">Password${mode === "register" ? " (at least 8 characters)" : ""}<input type="password" autocomplete=${mode === "register" ? "new-password" : "current-password"} value=${p} onInput=${(e) => setP(e.target.value)} data-testid="password" required /></label>
      ${err && html`<${Notice} kind="error">${err}<//>`}
      <button class="btn primary block" type="submit" disabled=${busy} data-testid="submit-login">${busy ? "Please wait…" : mode === "login" ? "Log in" : "Create account"}</button>
    </form>
    <div class="faint">By continuing you accept that predictions are estimates and that this app is for analysis and simulation only.</div>
  </div>`;
}
