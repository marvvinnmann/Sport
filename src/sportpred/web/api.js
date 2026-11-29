// API access, login token, and the on-device test slip.
const BASE = "/api/v1";

const safe = {
  get(k, fallback = null) { try { const v = localStorage.getItem(k); return v === null ? fallback : JSON.parse(v); } catch { return fallback; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage unavailable: keep in memory only */ } },
  del(k) { try { localStorage.removeItem(k); } catch { /* ignore */ } },
};

const listeners = new Set();
export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }
function emit() { listeners.forEach((fn) => fn()); }

let memToken = safe.get("sp_token");
let memSlip = safe.get("sp_slip", []);
let memUser = safe.get("sp_user");

export const session = {
  get token() { return memToken; },
  get user() { return memUser; },
  login(token, user) { memToken = token; memUser = user; safe.set("sp_token", token); safe.set("sp_user", user); emit(); },
  setUser(user) { memUser = user; safe.set("sp_user", user); emit(); },
  logout() { memToken = null; memUser = null; safe.del("sp_token"); safe.del("sp_user"); emit(); },
};

export const slip = {
  get legs() { return memSlip; },
  has(predictionId) { return memSlip.some((l) => l.prediction_id === predictionId); },
  add(s) {
    if (this.has(s.prediction_id)) return false;
    memSlip = [...memSlip, {
      prediction_id: s.prediction_id, match_id: s.match_id, event: s.event, competition: s.competition,
      start_utc: s.start_utc, market: s.market, market_label: s.market_label, selection_label: s.selection_label,
      best_odds: s.best_odds, bookmaker: s.bookmaker, model_prob: s.model_prob, expected_value: s.expected_value,
      class: s.class, class_label: s.class_label, source: s.source || "best_suggestions",
    }];
    safe.set("sp_slip", memSlip); emit(); return true;
  },
  remove(predictionId) { memSlip = memSlip.filter((l) => l.prediction_id !== predictionId); safe.set("sp_slip", memSlip); emit(); },
  clear() { memSlip = []; safe.set("sp_slip", memSlip); emit(); },
};

export class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

export async function api(path, { method = "GET", body } = {}) {
  const headers = { "Accept": "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (memToken) headers["Authorization"] = `Bearer ${memToken}`;
  let resp;
  try {
    resp = await fetch(BASE + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch (e) {
    throw new ApiError(0, "No connection to the sportpred server.");
  }
  let data = null;
  try { data = await resp.json(); } catch { data = null; }
  if (!resp.ok) {
    if (resp.status === 401 && memToken) session.logout();
    const msg = data && (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) || `Error ${resp.status}`;
    throw new ApiError(resp.status, msg);
  }
  return data;
}
