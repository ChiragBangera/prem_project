// Understat is down (or cannot be reached) and there is nothing stored for the season asked for. WhoScored can stand in: this says what that
// gives, starts it with one press, and shows how far it is. Without it a new install would meet the same dead end on every page.
import { html, useEffect, useState } from "../lib/html.js";
import { api, invalidate, useApi } from "../lib/api.js";
import { href } from "../lib/router.js";
import { Icon } from "../lib/icons.js";
import { Button, Notice } from "./common.js";

/** Whether a page failed because nothing of its season is stored and Understat does not answer: what WhoScored could fill. */
export const sourceIsDown = (error) => Boolean(error?.extra?.no_season) && error.status !== 404;

export function SourceDown({ error, onRetry }) {
  const q = useApi("/api/data/auto", null, { pollMs: 5000, staleMs: 0 });
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(null);
  const auto = q.data, ev = auto?.events;
  const on = Boolean(ev?.enabled);
  // the page asks again by itself while WhoScored is being read: it appears as soon as the fixtures are in
  useEffect(() => {
    if (!on || !onRetry) return undefined;
    const timer = setInterval(onRetry, 8000);
    return () => clearInterval(timer);
  }, [on, onRetry]);
  const start = async () => {
    setBusy(true); setFailed(null);
    try {
      await api.put("/api/data/auto", { enabled: true, events: { enabled: true } });
      await api.post("/api/data/auto/run");
      invalidate("/api/data"); q.reload();
    } catch (e) { setFailed(e); } finally { setBusy(false); }
  };
  const missing = ev && !ev.capability.available;
  return html`<div class="card"><div class="state source-down">
    <${Icon} name=${on && !missing ? "clock" : "database"} size="lg" class="muted" />
    <h2>${on && !missing ? "Reading the season from WhoScored" : "Understat cannot be read right now"}</h2>
    ${on && !missing
      ? html`<p>${ev.process ? html`Working on <b>${ev.process}</b>.` : "It starts within a minute."} Fixtures and results come first, usually in a few minutes, and this page opens by itself. Then every match is read one by one (about 25 seconds each) and players, passing, defending and maps fill in.</p>
          <p class="muted">Keep the app open. xG stays blank until Understat is back: it is never estimated.</p>`
      : html`<p>${error.message}</p>
          <p>The season can come from <b>WhoScored</b> instead: fixtures, results and tables, line-ups, goals and assists, shots, passing, defending, duels and pitch maps. Only xG has to wait for Understat.</p>`}
    ${missing ? html`<${Notice} tone="warn" icon="alert">${ev.capability.reason} ${ev.capability.hint || ""}</${Notice}>` : null}
    ${failed ? html`<${Notice} tone="crit" icon="alert">${failed.message}</${Notice}>` : null}
    <div class="row wrap" style=${{ marginTop: "8px", justifyContent: "center" }}>
      ${!on && !missing && auto?.auto ? html`<${Button} kind="primary" icon="refresh" disabled=${busy || !ev} onClick=${start}>Use WhoScored</${Button}>` : null}
      ${onRetry ? html`<${Button} onClick=${onRetry}>Try again</${Button}>` : null}
      <a class="btn quiet" href=${href("/data")}>Open Data</a>
    </div>
    ${!on && !missing ? html`<p class="xsmall muted">WhoScored's public pages are read in a hidden browser, for your own use only, which that site's terms may not allow. You can switch it off again on the Data page.</p>` : null}
  </div></div>`;
}
