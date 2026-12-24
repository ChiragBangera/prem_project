// Understat is down (or cannot be reached) and there is nothing stored for the season asked for. WhoScored can stand in: this says what that
// gives, starts it with one press, and shows how far it is. Without it a new install would meet the same dead end on every page.
import { html, useEffect, useState } from "../lib/html.js";
import { api, invalidate, useApi } from "../lib/api.js";
import { href } from "../lib/router.js";
import { standIn, standInLine } from "../lib/agenda.js";
import { Icon } from "../lib/icons.js";
import { Button, Notice } from "./common.js";

/** Whether a page failed because nothing of its season is stored and Understat does not answer: what WhoScored could fill. */
export const sourceIsDown = (error) => Boolean(error?.extra?.no_season) && error.status !== 404;

export function SourceDown({ error, onRetry, refresh = onRetry }) {
  const q = useApi("/api/data/auto", null, { pollMs: 5000, staleMs: 0 });
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(null);
  const auto = q.data, ev = auto?.events;
  const { league, league_name: name = "this league" } = error.extra;
  const state = standIn(auto, error.extra);
  const on = state === "reading" || state === "results";
  // the page asks again by itself while WhoScored is being read: it appears as soon as the fixtures are in
  useEffect(() => {
    if (!on || !refresh) return undefined;
    const timer = setInterval(refresh, 8000);
    return () => clearInterval(timer);
  }, [on, refresh]);
  const act = async (patch, resume) => {
    setBusy(true); setFailed(null);
    try {
      if (patch) await api.put("/api/data/auto", patch);
      if (resume) await api.post("/api/events/pause", { paused: false });
      await api.post("/api/data/auto/run");
      invalidate("/api/data"); q.reload();
    } catch (e) { setFailed(e); } finally { setBusy(false); }
  };
  // one press for whatever is in the way, and no more than that: it switches on this page's league, not the others
  const press = !auto?.auto ? null
    : state === "offer" ? { label: "Use WhoScored", title: `Read every match of ${name} from WhoScored`, run: () => act({ enabled: true, events: { choice: { [league]: "full" } } }) }
    : state === "stopped" ? { label: "Switch updates on", title: "Automatic updates are off, so nothing is read", run: () => act({ enabled: true }) }
    : state === "paused" ? { label: "Resume WhoScored", title: "You paused WhoScored, so nothing is read from it", run: () => act(auto.prefs.enabled ? null : { enabled: true }, true) } : null;
  return html`<div class="card"><div class="state source-down">
    <${Icon} name=${on ? "clock" : "database"} size="lg" class="muted" />
    <h2>${on ? `${name} comes from WhoScored` : "Understat cannot be read right now"}</h2>
    ${on
      ? html`<p>${standInLine(auto, error.extra)} ${state === "reading"
          ? "Then every match is read one by one (about 25 seconds each) and players, passing, defending and maps fill in."
          : "You chose results only for this league: players, passing and maps need “Every match” on the Data page."}</p>
          <p class="muted">Keep the app open. xG stays blank until Understat is back: it is never estimated.</p>`
      : html`<p>${error.message}</p>
          ${state === "older" ? html`<p>WhoScored could give this season too, but it is not set to read seasons this far back. Under <b>What you asked for</b> on the Data page you choose the leagues and how many seasons; a season takes about three hours to read.</p>`
          : state === "beyond" ? html`<p>WhoScored is read for this season and at most the three before it, so this one has to wait for Understat. Seasons stored on this computer open as usual.</p>`
          : state === "paused" ? html`<p>WhoScored is on for ${name}, but you paused it.</p>`
          : state === "stopped" ? html`<p>WhoScored is on for ${name}, but automatic updates are switched off.</p>`
          : html`<p>The season can come from <b>WhoScored</b> instead: fixtures, results and tables, line-ups, goals and assists, shots, passing, defending, duels and pitch maps. Only xG has to wait for Understat.</p>`}`}
    ${state === "unavailable" ? html`<${Notice} tone="warn" icon="alert">${ev.capability.reason} ${ev.capability.hint || ""}</${Notice}>` : null}
    ${failed ? html`<${Notice} tone="crit" icon="alert">${failed.message}</${Notice}>` : null}
    <div class="row wrap" style=${{ marginTop: "8px", justifyContent: "center" }}>
      ${press ? html`<${Button} kind="primary" icon=${state === "paused" ? "play" : "refresh"} disabled=${busy} onClick=${press.run} title=${press.title}>${press.label}</${Button}>` : null}
      ${onRetry ? html`<${Button} onClick=${onRetry}>Try again</${Button}>` : null}
      <a class="btn quiet" href=${href("/data")}>Open Data</a>
    </div>
    ${state === "offer" ? html`<p class="xsmall muted">WhoScored's public pages are read in a hidden browser, for your own use only, which that site's terms may not allow. This switches it on for ${name}; the Data page has the other leagues, and the switch to turn it off again.</p>` : null}
  </div></div>`;
}
