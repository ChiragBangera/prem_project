// Running data (Sofascore): the switch, what is stored, the week's allowance and the reader's last run.
import { html, useState } from "../lib/html.js";
import { api, invalidate } from "../lib/api.js";
import { plural, relTime } from "../lib/format.js";
import { Badge, Button, Card, Notice, Switch } from "../ui/common.js";
import { Progress } from "./data-tools.js";

const nowSec = () => Date.now() / 1000;

/** "Sat 16:52", or "16:52" today. */
function at(ts) {
  const d = new Date(ts * 1000);
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? time : `${d.toLocaleDateString("en-GB", { weekday: "short" })} ${time}`;
}

/** What the reader is doing, or did last, in a sentence. */
function stateLine(r, capability) {
  if (!r.enabled) return { tone: "outline", word: "Off", text: "Nothing is read from Sofascore." };
  if (!capability.available) return { tone: "warn", word: "Cannot run", text: `${capability.reason} ${capability.hint || ""}` };
  if (r.process) return { tone: "accent", word: "Reading", text: "Reading the newest finished matches now, several seconds apart." };
  const last = r.last_run;
  const lastText = last?.finished ? ` Last run ${relTime(nowSec() - last.finished)}: ${plural(last.done || 0, "match", "matches")} read${last.failed ? `, ${last.failed} failed` : ""}${last.stopped ? ` (${last.stopped})` : ""}.` : "";
  const next = r.next_at ? ` Next: ${r.next_reason}, ${r.next_at - nowSec() < 60 ? "at the next check" : `at ${at(r.next_at)}`}.` : "";
  return { tone: r.failure ? "warn" : "good", word: r.failure ? "Waiting" : "On", text: `${next}${lastText}`.trim() };
}

export function RunningCard({ auto, reload }) {
  const r = auto.running_data;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  if (!r) return null;
  const act = async (fn) => {
    setBusy(true); setError(null);
    try { await fn(); invalidate("/api/data"); reload(); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  const state = stateLine(r, auto.events.capability);
  const stored = r.leagues.reduce((n, l) => n + l.stored, 0);
  const cooling = r.failure?.next_try > nowSec();
  const updating = auto.auto && auto.prefs.enabled;
  const readHint = !updating ? "Turn on automatic updates first" : cooling ? `Provider cooldown until ${at(r.failure.next_try)}`
    : r.left <= 0 ? "This week's match limit is reached" : `Read up to ${r.batch} matches now instead of waiting (the weekly limit still applies)`;
  return html`<${Card} title="Running data (Sofascore)" sub="Player tracking for finished Premier League and Serie A matches. Look for Running in Scout, Teams, player pages and match reports."
    actions=${html`<${Button} icon="refresh" disabled=${busy || !r.enabled || !updating || cooling || r.process || r.left <= 0 || !auto.events.capability.available}
      onClick=${() => act(() => api.post("/api/running/now"))} title=${readHint}>Read now</${Button}>`}>
    <div class="stack" style=${{ "--gap": "14px" }}>
      <div class="row between wrap" style=${{ gap: "12px" }}>
        <${Switch} checked=${Boolean(r.enabled)} onChange=${(v) => act(() => api.put("/api/data/auto", { running: { enabled: v } }))}>Read running data from Sofascore</${Switch}>
        <${Badge} tone=${state.tone}>${state.word}</${Badge}>
      </div>
      ${state.text ? html`<p class="small secondary">${state.text}</p>` : null}
      <div class="stack" style=${{ "--gap": "4px" }}>
        <div class="row between xsmall"><span>Match reads in the last 7 days</span><span class="num muted">${r.reads_week} of ${r.weekly_limit}</span></div>
        <${Progress} done=${r.reads_week} total=${r.weekly_limit} tone=${r.left <= 0 ? "warn" : undefined} />
        ${r.left <= 0 && r.next_free ? html`<span class="xsmall muted">The next match can be read at ${at(r.next_free)} (a rolling week).</span>` : null}
      </div>
      <div class="row wrap" style=${{ gap: "18px" }}>
        ${r.leagues.map((l) => html`<span key=${l.league} class="small"><b>${l.name} ${l.label}</b>: ${plural(l.stored, "match", "matches")} stored${l.stored && l.tracked < l.stored ? `, ${l.tracked} with tracking` : ""}</span>`)}
      </div>
      ${r.failure ? html`<${Notice} tone="warn" icon="alert"><b>Sofascore did not answer as expected.</b> ${r.failure.error} It asks again by itself ${r.failure.next_try > nowSec() ? `at ${at(r.failure.next_try)}` : "at the next check"}; nothing for you to do unless it keeps failing.</${Notice}>` : null}
      ${error ? html`<${Notice} tone="crit" icon="alert">${error.message}</${Notice}>` : null}
      <details><summary class="small">Fetch limits and permissions</summary>
        <p class="xsmall muted">Enable automatic reads with Sofascore's consent. The reader starts with the newest matches and reads up to ${r.batch} per batch. Every attempt counts toward the rolling limit. After a refusal, it waits at least six hours.</p>
        ${stored ? html`<p class="xsmall muted">${r.credit}</p>` : null}
      </details>
    </div>
  </${Card}>`;
}
