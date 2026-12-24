// The Seasons tab of a player: what its rows cover, in words.
import { seasonLabel } from "./format.js";

/** How many of the season's games have xG, when that is some of them; null when it is all of them, or none (the xG is blank then). */
export const xgGames = (r) => (r.xg_games > 0 && r.xg_games < r.games ? r.xg_games : null);

/** The seasons under a small chart: 2021/22, 21/22 once five or more share the width, ’21 once even that runs into its neighbour. */
export const seasonTicks = (rows) => rows.map((r) => {
  const label = seasonLabel(r.season);
  return rows.length > 6 ? `’${label.slice(2, 4)}` : rows.length > 4 ? label.slice(2) : label;
});

/** The line under the table's title. `own`: the seasons come from his own Understat page, not only from the league tables stored here. */
export function careerNote(rows, own) {
  const from = own ? "Every league season Understat has for him." : "The league seasons on this computer that are his for certain.";
  const partly = rows.some((r) => r.xg_games < r.games) ? " xG and its rates cover only the games Understat has published." : "";
  return `${from} Rates use league minutes only.${partly}`;
}
