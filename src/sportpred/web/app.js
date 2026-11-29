// sportpred Android app (installable web app). Hash routing; no build step needed.
import { html, render, useEffect, useState } from "./vendor/preact-htm.js";
import { api, session, slip, subscribe } from "./api.js";
import { Toaster, setUserTz } from "./components.js";
import {
  Competitions, EventPage, Home, League, Login, More, Notifications, Performance, PickDetail, Picks, Report,
  Settings, SlipPage, Sports, Strategies, Suggestions,
} from "./pages.js";

const ROUTES = [
  [/^\/$/, () => ({ title: "Today", page: html`<${Home} />`, tab: "home" })],
  [/^\/suggestions$/, () => ({ title: "Best suggestions", page: html`<${Suggestions} />`, tab: "suggestions" })],
  [/^\/strategies$/, () => ({ title: "Betting strategies", page: html`<${Strategies} />`, tab: "more", back: true })],
  [/^\/slip$/, () => ({ title: "Test my picks", page: html`<${SlipPage} />`, tab: "slip" })],
  [/^\/picks$/, () => ({ title: "My picks", page: html`<${Picks} />`, tab: "picks" })],
  [/^\/picks\/([\w-]+)$/, (m) => ({ title: "Pick details", page: html`<${PickDetail} id=${m[1]} />`, tab: "picks", back: true })],
  [/^\/sports$/, () => ({ title: "Sports", page: html`<${Sports} />`, tab: "more", back: true })],
  [/^\/competitions$/, () => ({ title: "Football competitions", page: html`<${Competitions} />`, tab: "more", back: true })],
  [/^\/league\/(\w+)$/, (m) => ({ title: "Fixtures", page: html`<${League} code=${m[1]} />`, tab: "more", back: true })],
  [/^\/event\/(\d+)$/, (m) => ({ title: "Match analysis", page: html`<${EventPage} id=${m[1]} />`, tab: "more", back: true })],
  [/^\/performance$/, () => ({ title: "Performance", page: html`<${Performance} />`, tab: "more", back: true })],
  [/^\/report$/, () => ({ title: "Daily sports intelligence", page: html`<${Report} />`, tab: "more", back: true })],
  [/^\/notifications$/, () => ({ title: "Notifications", page: html`<${Notifications} />`, tab: "more", back: true })],
  [/^\/settings$/, () => ({ title: "Settings", page: html`<${Settings} />`, tab: "more", back: true })],
  [/^\/more$/, () => ({ title: "More", page: html`<${More} />`, tab: "more" })],
];

function currentRoute() {
  const raw = (location.hash || "#/").slice(1);
  const [path, query] = raw.split("?");
  if (path === "/login") return { title: "Log in", page: html`<${Login} next=${new URLSearchParams(query || "").get("next")} />`, bare: true };
  for (const [re, make] of ROUTES) { const m = path.match(re); if (m) return make(m); }
  return { title: "Not found", page: html`<div class="empty">Page not found. <a href="#/">Go home</a></div>`, tab: "home" };
}

function useRerenderOn(subscribeFn) { const [, f] = useState(0); useEffect(() => subscribeFn(() => f((x) => x + 1)), []); }

function App() {
  const [route, setRoute] = useState(currentRoute());
  const [unread, setUnread] = useState(0);
  useRerenderOn(subscribe);
  useEffect(() => {
    const on = () => { setRoute(currentRoute()); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  useEffect(() => {
    if (!session.token) { setUnread(0); return; }
    const poll = () => api("/notifications").then((l) => setUnread(l.filter((n) => !n.read).length)).catch(() => {});
    poll();
    const t = setInterval(poll, 60000);
    return () => clearInterval(t);
  }, [session.token, route.title]);
  if (route.bare) return html`<div class="app">${route.page}</div><${Toaster} />`;
  const nSlip = slip.legs.length;
  const tab = (key, href, ico, label, badge) => html`<a href=${href} class=${route.tab === key ? "active" : ""} aria-current=${route.tab === key ? "page" : undefined}>
    <span class="ico" aria-hidden="true">${ico}</span>${label}${badge ? html`<span class="badge-dot" aria-label=${`${badge} items`}>${badge}</span>` : null}</a>`;
  return html`
    <div class="app">
      <header class="topbar">
        ${route.back && html`<button class="back" aria-label="Back" onClick=${() => history.length > 1 ? history.back() : (location.hash = "#/")}>‹</button>`}
        <h1>${route.title}</h1>
        <a class="iconbtn" href="#/notifications" aria-label=${`Notifications${unread ? `, ${unread} unread` : ""}`}>🔔${unread ? html`<span class="badge-dot">${unread}</span>` : null}</a>
        <a class="iconbtn" href=${session.token ? "#/settings" : "#/login"} aria-label=${session.token ? "Settings" : "Log in"}>${session.token ? "⚙" : "👤"}</a>
      </header>
      <main>${route.page}</main>
    </div>
    <nav class="bottomnav" aria-label="Main"><div class="inner">
      ${tab("home", "#/", "⌂", "Home")}
      ${tab("suggestions", "#/suggestions", "★", "Suggestions")}
      ${tab("slip", "#/slip", "🧾", "Test picks", nSlip)}
      ${tab("picks", "#/picks", "✓", "My picks")}
      ${tab("more", "#/more", "☰", "More")}
    </div></nav>
    <${Toaster} />`;
}

if (session.user && session.user.timezone) setUserTz(session.user.timezone);
render(html`<${App} />`, document.getElementById("root"));

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("./sw.js", { scope: "./" }).catch(() => { /* offline shell unavailable */ });
}
