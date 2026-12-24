// What may still be read from Sofascore, and how far a season's running data is.
import { plural } from "./format.js";

/** `every`: every match of the season was chosen, so there is no weekly number (then `left` is null, and null <= 0 is true). `full`: the week is used up. */
export const allowance = (r) => {
  const every = r.weekly_limit == null;
  return { every, full: !every && r.left <= 0 };
};

/** "14 of 160 matches", or "14 matches" while the number played is not known; matches read that Sofascore had not tracked are named. */
export const progressText = (league, played) => (played ? `${league.stored} of ${plural(played, "match", "matches")}` : plural(league.stored, "match", "matches"))
  + (league.tracked < league.stored ? `, ${league.tracked} with tracking` : "");
