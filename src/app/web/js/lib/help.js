// Plain-language help for every card and chart: what it shows, what good looks like, what to watch for.
// Card and Section look their title up here, so an (i) button appears automatically wherever there is an entry.
// Colour rule used across the app: blue = above expectation, orange = below. Neither colour means good or bad on its own.

const SHOT_MAP = {
  what: "Every shot drawn where it was taken. Circle size is the quality of the chance (xG): a big circle is a big chance. A dark rim marks a goal.",
  good: "Big circles close to the goal, and rimmed circles inside them: good positions that were finished.",
  bad: "Lots of small circles far from goal means speculative shooting. Big circles with no rim are chances that were wasted.",
};

const PERCENTILES = {
  what: "Each bar places him among comparable players (same role, enough minutes): a full bar is the best of them, an empty bar the lowest, and the tick the typical one (the median). The number is how many of every 100 of them he beats.",
  good: "Longer bars. 50 is typical, 90 means better than 90 of every 100. For things like fouls and errors the bar is flipped, so a longer bar is still better.",
  bad: "Short bars are weaker than most peers. Grey bars describe style, not quality, so neither long nor short is better. A few minutes can swing any rate, so small samples are flagged.",
};

const TEAM_PERCENTILES = {
  what: "Where the team ranks among all teams in the league on each measure. The tick marks the league median.",
  good: "Longer bars. Every bar reads 'higher is better': a long 'Chance prevention' bar means few chances allowed.",
  bad: "Short bars are bottom-of-the-league areas. Compare 'Results' with 'Overall quality': results far above quality often fade.",
};

const XPTS = {
  what: "Points actually won (solid line) against expected points (dashed): the points the chances created and allowed were worth.",
  good: "Both lines rising together means results are backed by performances.",
  bad: "Points far above expected points is usually luck that fades; far below is bad luck that tends to correct.",
};

export const HELP = {
  // Briefing
  "What stands out": {
    what: "Findings the numbers throw up right now, ranked by how far they sit from expectation.",
    good: "'Upside' items: better than the results show, or likely to last.",
    bad: "'Watch' and 'Downside' items: results flattering the team or player. 'Small sample' means few games or minutes, so be cautious.",
  },
  "Next fixtures": {
    what: "The coming matches, with kickoff in your own time zone and what each side looks like going in: league position, last five results and chance difference per game.",
    good: "A side high in the table with strong recent form and a positive chance difference is in good shape.",
    bad: "Form is five matches, a small sample. The chance difference is the steadier guide.",
  },
  "Latest results": {
    what: "Recent scores with who scored, the xG (chances), possession and shots.",
    good: "When the score matches the xG, the result was deserved.",
    bad: "'Against the run of play' marks results that flattered a team or were unfair to them.",
  },
  "Points against expected points": {
    what: "Each team's actual points against the points the chances were worth (xPts).",
    good: "Small gaps mean the table reflects performance.",
    bad: "A big positive gap means over-performing, likely to slip. A big negative gap means under-performing, likely to recover.",
  },

  // League
  "Attack against defence": {
    what: "Each team placed by chances created against chances allowed per game. Dotted lines are league averages; click a team to open it.",
    good: "Teams that create a lot and allow little, the strongest underlying sides.",
    bad: "Teams that create little and allow a lot. A team far from where the table would put it is a candidate to rise or fall.",
  },
  "The race, matchweek by matchweek": {
    what: "Each team's league position after every round, drawn as a line.",
    good: "Lines rising or staying near the top.",
    bad: "Lines falling toward the bottom places. Click a team to follow it.",
  },

  // Match report
  "What the chances say": {
    what: "The result the chances deserved, from playing out every shot.",
    good: "When the deserved result matches the score, nothing lucky happened.",
    bad: "If the winner had a lower deserved chance, the result flattered them.",
  },
  "How the chances built up": {
    what: "Running total of xG for each side through the match. Steps up are shots; the bigger the step, the better the chance.",
    good: "The higher line was creating the better chances at that point.",
    bad: "Flat stretches mean no danger. A line that jumps late can hide a game that was quiet for most of it.",
  },
  "Shot map": SHOT_MAP,
  "Head to head": {
    what: "Team totals side by side: shots, xG, and other match numbers.",
    good: "The longer side of each bar did more of that thing.",
    bad: "Shots alone mislead. Compare xG per shot to see who took better chances.",
  },
  "The best chances": {
    what: "The highest-quality shots of the match, in order of xG.",
    good: "High xG (0.30+) is a big chance: about one in three or better to score.",
    bad: "Big chances missed are where the result was decided.",
  },
  "When the chances came": {
    what: "Expected goals (xG) for each side in each period of the match.",
    good: "A taller bar means that side created better chances in that period.",
    bad: "Very short bars mean a quiet spell. One tall bar can be a single big chance rather than sustained pressure.",
  },
  "How the game was played": {
    what: "Possession (share of passes), passing, corners, fouls, cards and the shape each side used, from the event data.",
    good: "More of the ball is not the same as better chances: compare it with the xG.",
    bad: "A side with little possession can still be the dangerous one (counter-attacking). Read possession next to chance quality.",
  },

  // Player
  "Every metric": PERCENTILES,
  "Role": {
    what: "How the app decides who this player is compared with (attacker, midfielder, defender, goalkeeper).",
    good: "A clear role gives fair comparisons.",
    bad: "Roles inferred from minutes alone are less exact and sharpen as position data arrives.",
  },
  "Where the shots come from": {
    what: "His shots split by situation (open play, set piece, penalty), body part or zone. Use the buttons to switch.",
    good: "Most shots from central zones near goal and from open play: the best positions.",
    bad: "Lots of long shots or a heavy reliance on penalties means lower-quality, less repeatable output.",
  },
  "How unusual is his finishing?": {
    what: "Each bar is the chance of him scoring exactly that many goals from the shots he took. The highlighted bar is what he actually scored.",
    good: "The highlighted bar among the tallest bars means finishing is ordinary and the numbers are trustworthy.",
    bad: "Highlighted bar far to the right (tinted bars) means running hot and likely to cool. Far to the left means unlucky and goals may follow.",
  },
  "Shot quality": {
    what: "Average quality of his shots (xG per shot) and how many were big chances.",
    good: "Higher xG per shot means he gets into better positions.",
    bad: "Low xG per shot with many shots means speculative shooting.",
  },
  "Season by season": {
    what: "His league seasons, with per-90 rates.",
    good: "Steady or rising rates across seasons.",
    bad: "One outlier season can be luck, so check the minutes.",
  },
  "Players with a similar profile": {
    what: "Players whose percentile profile is closest across the metrics that define the role.",
    good: "High match percentages mean a very similar style.",
    bad: "Similar style is not similar quality. Compare minutes and role score too.",
  },
  "Maps": {
    what: "Where he touches the ball, passes, defends and carries it, drawn from every match of the event data he played. Choose a layer above the pitch.",
    good: "Heat where his role says it should be: a full-back high on the touchline, a centre-back in front of his own box.",
    bad: "Few matches make a thin picture. Carries are an estimate from the order of events, and a pass network's receiver is inferred.",
  },

  // Team
  "Every match: chances against results": {
    what: "One bar per match: blue if the team created more chances than it allowed, orange if it allowed more. The marker above is what happened: won, drew or lost.",
    good: "Blue bars and green wins together: winning while the better team.",
    bad: "Wins on orange bars were lucky; losses on blue bars were unlucky. A row of orange bars is a warning.",
  },
  "How they play": {
    what: "Where the team stands among the teams of its own league and season on results, chance creation and prevention, possession, pressing and set pieces. Bars are percentiles; a dot on a track is a style measure where more is neither better nor worse.",
    good: "Long bars in the areas that matter for the way the team wants to play. The thin tick is the league median.",
    bad: "A style measure is not a grade: a low possession share can be a plan. Read the style next to the chance quality.",
  },
  "Against the rest of the league": TEAM_PERCENTILES,
  "Chances created and allowed": {
    what: "Rolling five-match average of xG for (created) and against (allowed). Until six matches are played it shows each match instead.",
    good: "The 'for' line above the 'against' line and rising.",
    bad: "'Against' climbing above 'for' means the team is being outplayed.",
  },
  "Points and expected points": XPTS,
  "Where the output comes from": {
    what: "The squad's biggest contributors to the team's non-penalty xG, xA and attacking chains, as shares.",
    good: "Output spread across several players.",
    bad: "One or two players carrying most of it is a dependency: the team is easier to stop, and fragile when they are missing.",
  },
  "Splits": {
    what: "The same team in different circumstances, such as home and away or against strong and weak sides.",
    good: "Strong splits everywhere means a consistent team.",
    bad: "A big home/away gap or poor results against weaker sides shows where points leak.",
  },
  "What is next": {
    what: "Upcoming games, with kickoff in your time zone and how strong each opponent is on chance difference.",
    good: "Kind opponents and a run-in easier than the games already played.",
    bad: "A tougher run-in than the games already played.",
  },
  "Style and maps": {
    what: "Pitch maps of everything the team does with the ball and against it, from the event data: touches, passes, pass network, defending, carries, take-ons, goalkeeper actions and shots.",
    good: "Shapes that match the way the manager says the team plays.",
    bad: "A few matches make a thin picture; narrow by home, away or recent matches only when there are enough.",
  },
  "Every shot": SHOT_MAP,
  "Match by match": {
    what: "Every league match with the score, the chances and (where event data is stored) possession, passing, field tilt, pressing and the shape used.",
    good: "Results that follow the chances and style that stays steady.",
    bad: "A dash means no event data for that match yet, never zero.",
  },
  "Does having the ball help?": {
    what: "One dot per match: possession on the way across, chance difference up the side, coloured by the result.",
    good: "Dots rising to the right mean possession turns into better chances for this team.",
    bad: "Dots high on the left show a team that is dangerous without the ball.",
  },

  // Team history
  "Seasons to compare": {
    what: "Pick which of this team's seasons to lay over each other. Each keeps its own colour in every chart and in the table.",
    good: "Five seasons is a good window: enough to see a pattern without the chart getting crowded.",
    bad: "Seasons where the team was in a lower division cannot be drawn and are listed as 'not in the league'.",
  },
  "Seasons side by side": {
    what: "One row per season: final position, points, expected points (xPts), goal difference and expected goal difference (xGD).",
    good: "Points close to xPts and xGD in line with GD mean the finish was earned by the chances.",
    bad: "Points far above xPts (blue) means a lucky finish that often fades the next year; far below (orange) means an unlucky one.",
  },
  "Points by matchweek": {
    what: "Running total of league points after each of the team's matches, one line per season. Matchweek means the team's nth match, so a postponed game shifts later weeks.",
    good: "A line that is higher and steeper than the others: a faster start or a better run.",
    bad: "A line that flattens early shows a stall. Compare the finish, not just the start: the lines can cross.",
  },
  "League position by matchweek": {
    what: "The team's table position after each round, one line per season. 1st is at the top.",
    good: "Lines near the top of the chart, especially staying there.",
    bad: "Lines sinking toward the bottom places. Early-season positions swing a lot, so read the later weeks.",
  },
  "Chances trend by matchweek": {
    what: "Chances created minus chances allowed (xG difference). 'Running total' adds it up over the season; 'Last 5 matches' shows the current form of the chances.",
    good: "Above the zero line and rising: the team keeps creating more than it allows.",
    bad: "Below zero means being outplayed. A season with good points but a low xG line is likely to slip.",
  },

  // Data
  "Automatic updates": {
    what: "While the app is open it looks for newly finished matches and fetches only those, politely and within a time budget. It keeps what it has if something fails and tries again later.",
    good: "'On', with a recent cycle and no problems.",
    bad: "Problems listed under 'Needs attention' are retried by themselves with a growing delay; a season that does not exist yet is not a problem.",
  },
  "What is on this computer": {
    what: "Each league season stored, and of the matches played so far how many are here: results, match pages (scorers, shots and xG) and event data (maps, passing, duels). Matches played are counted from the fixture list.",
    good: "Full bars for what you chose above.",
    bad: "A part-filled bar means matches are still missing: they are being read, their source does not answer, or it is off for that league.",
  },

  // Player: actions led to
  "What his actions led to": {
    what: "Action outcomes: Shot = the move came to a shot (it ended in one, or won a corner, free kick or penalty that did) — not a pass completion, since progressive passes are completed by definition and the next player can still waste the move. Lost ≤3 = his side lost the ball within three more actions (a team loss, not necessarily his error). Neither = neither happened; No shot = the shot-only remainder for crosses and final-third entries. Carries, final-third entries and the combined row are estimated from the order of events; rows under 5 actions hide shares. Adj role pct is the adjusted role percentile (shrinkage and shared ties), shown only when qualified.",
    good: "Bar length is volume: solid Shot, dark Lost ≤3, hatched Neither / No shot. Inline baselines give the role median and the league's best with his name; hover for role best, leader team and volume, and minimum attempts.",
    bad: "Shot is the next-move outcome, not a pass completion; Lost ≤3 describes his side, not necessarily his error. Small samples are faded and not ranked.",
  },
  "Contribution summary": {
    what: "The four impact stats for the selected span: shots from moves he was part of, Understat xG on those shots with its known count, his share of his side's whole-match shots (including minutes he was off the pitch), and moves lost / opponents' moves ended per 90 event minutes. Coverage compares event rows (listed appearances plus event-only rows) with his profile games and the selected seasons; event-only rows are counted once and unlinked records are included.",
    good: "All four stats on event data, with shot and xG coverage matching the matches listed below.",
    bad: "Profile games without a listed row are not assumed to have identified rows; missing shot data is shown as unavailable, never zero, and no shots is kept distinct from missing Understat xG.",
  },
  "Compared with the league": {
    what: "One row per action kind against qualified role and league peers: his count and raw %, role and league median and best (name and volume), adjusted role percentile where the registry has one, qualified pool sizes with the minimum attempts, and the league distribution strip (middle half, median, league best, him). Lost within 3 actions is lower-is-better.",
    good: "His marker near the league best and a high adjusted percentile.",
    bad: "Adj pct is the adjusted role percentile from the shrunk estimate with shared ties — never a raw share beating a percentage of peers; raw league ranks are in League leaders. Small pools or too few attempts are labelled not ranked.",
  },
  "Match by match": {
    what: "One row per match for the picked kind, with the sticky fixture (short year on multi-season rows), result and minutes, total, shot, share, lost within 3 actions where counted, and neither or no shot. Matches without event data say so and are excluded from the total, never zero; shares under 5 actions are faded. The totals footer names the season span and reconciles with the shared breakdown above.",
    good: "Click Date or Opponent in the sticky fixture header — or any heading — to sort; the focused heading is a real button with aria-sort.",
    bad: "Event-only rows have no listed lineup appearance and may have no match report link; they use event minutes for per-90 rates.",
  },
  "His impact on each match": {
    what: "Per match: moves he was part of, moves that came to a shot, unique shots those moves came to (counted once), Understat shot xG with known counts, and his side's whole-match shot and known-xG shares (including minutes he was off the pitch). Lost and Ended are moves he lost and opponents' moves he ended; the headline stats and per-90 rates are in the top summary.",
    good: "Understat xG is shown only where stored; known N/M in the match rows (known for N of M in the top summary) says how many shots carry it.",
    bad: "No shots from his moves and no xG yet are different states: a zero-shot match shows – with no shots, while missing xG says no xG yet. Missing shot data shows –, never zero.",
  },
  "League leaders": {
    what: "The top 10 qualified players for the picked kind and view by raw share, with his own place when he is outside the top ten. Qualification needs the event-minute pool and minimum attempts; raw ranks share ties by competition rank.",
    good: "His row is highlighted when he is in the top ten.",
    bad: "These are raw league ranks; the adjusted role percentile in the comparison card uses shrinkage and shared ties and is a different measure.",
  },

  // Compare
  "Profile against role peers": PERCENTILES,
  "Profile against the league": TEAM_PERCENTILES,
  "Net chances through the season": {
    what: "Running total of xG created minus xG allowed, match by match.",
    good: "A line that climbs means the team keeps creating more than it allows.",
    bad: "A line that falls means it is being outplayed.",
  },
};

/** Help for a card title. Handles the few titles that are built from data. */
export function helpFor(title) {
  if (typeof title !== "string") {
    return null;
  }
  if (HELP[title]) return HELP[title];
  if (title.startsWith("Against ") && title.endsWith("with enough minutes")) return PERCENTILES;
  return null;
}

export const FEATURES = [
  { name: "Find players by anything", where: "Scout", what: "Every player is listed; narrow with role, position, profile, club, minutes, age, playing time or a limit on any metric. Nothing is pre-selected.", href: "/scout" },
  { name: "Ready-made searches, explained", where: "Scout and Teams → the filter rail", what: "Goal threats, Ball winners, High press and more. Switching one on says which rules it applies, shows the measures it looks at and ranks by the main one; 'Edit these rules' hands the rules to you.", href: "/scout" },
  { name: "Your own columns, and what a heading means", where: "Scout, Teams, Players, Shortlist, League → the tabs and headings", what: "Sets of measures are tabs, or pick any measures under Columns. Point at a heading for its full name; click it for its spread, sorting and a filter on it.", href: "/scout" },
  { name: "The map, and Top N", where: "Scout and Teams → Table / Map", what: "Plot everyone on any two metrics. 'Show Top 20' limits both the table and the map to the first 20 of your sort.", href: "/scout" },
  { name: "Scout for teams", where: "Teams", what: "The same desk over every team measure: results, chances, possession, pressing, set pieces, discipline. Filter by usual formation or a rule on any measure; click a team to see its ranks beside the list.", href: "/teams" },
  { name: "Team style profile", where: "Teams → a team → Overview → 'How they play'", what: "Where a side stands in its league on results, creating, preventing, possession, pressing and set pieces.", href: "/teams" },
  { name: "Pitch maps for a team", where: "A team → Style & maps", what: "Touch heat map, passes by type, pass network, defending, carries, take-ons, goalkeeper actions and shots, for the whole season, home or away, or the last 5, 10 or 20 matches.", href: "/teams" },
  { name: "Any metric, match by match", where: "A player → Match trend", what: "How a metric moved through the season, who he played when it did (shaded by the opponent's strength), his form over the last five, and how he does against the top, middle and bottom of the league and at home and away.", href: "/scout" },
  { name: "Actions led to, match by match", where: "A player → Actions led to", what: "The compact action-outcome sheet, event coverage against his profile games, the league comparison matrix, sortable match and impact tables with sticky fixtures, and the league's top 10 leaders.", href: "/scout" },
  { name: "Pitch maps for a player", where: "A player → Maps", what: "The same layers for one player across all his matches.", href: "/scout" },
  { name: "Chances in one chart with toggles", where: "A team → Chances", what: "Break the chances down by situation, zone, timing, game state, speed, formation or result, and draw them as bars, versus the league, columns, a mix or on the pitch. Every shot is drawn below.", href: "/teams" },
  { name: "The whole squad, ranked", where: "A team → Players", what: "The club's players on the same desk as Scout: filters, ready-made searches, any columns, one player beside the list, and a map.", href: "/teams" },
  { name: "Match by match", where: "A team → Matches", what: "Every league match with the chances, possession, passing and pressing, and whether having the ball helped.", href: "/teams" },
  { name: "Matches, with scorers", where: "Matches", what: "Each matchweek as compact cards: score, scorers, xG, possession and shots. Times are in your time zone. Pick a team for its whole season (next games, then every result); 'Results that lied' lists results that went against the chances.", href: "/matches" },
  { name: "Every player in one match, in depth", where: "A match → Players → Deep analytics", what: "Both sides in one table with every Scout measure for that match alone, filtered by side, role, minutes or who started, the best and the weakest of each measure ringed.", href: "/matches" },
  { name: "One match, in depth", where: "Matches → a match", what: "Who was on top and when (momentum), the numbers of the whole match or one half, each side's leaders, and where the play went. Tabs: Overview, Shots, Passing, Moves, Defending, Line-ups, Players. Moves cuts the match into spells of possession: every move with its passes numbered in order, how it ended, who lost the ball and who took it. It fills in at half time and full time for matches being followed.", href: "/matches" },
  { name: "Passing and defending on the pitch, for one match", where: "A match → Passing, Defending", what: "Pass network of the starting eleven, progressive passes, entries into the final third and the box, chances created, crosses and carries; then where each side won the ball back and how high its line was.", href: "/matches" },
  { name: "Before kick-off", where: "Matches → a match not played yet", what: "The two sides' seasons side by side: position, form, chances for and against, pressing. A description of the season so far, not a prediction.", href: "/matches" },
  { name: "A player's shape at a glance", where: "A player → Profile", what: "Sixteen measures as slices: a slice reaching the rim is the best of his role, the dashed ring the typical player. Compare overlays two to four players on one radar.", href: "/scout" },
  { name: "What stands out, with the table", where: "Briefing", what: "The findings furthest from expectation, each with its numbers drawn on one scale, beside the table and how far every side's points sit from its chances.", href: "/" },
  { name: "Expected points (xPts)", where: "League → the 'Expected' tab", what: "The table the chances say it should be, who is over- or under-performing, and the luck at each end of the pitch.", href: "/league" },
  { name: "Compare two players or two teams", where: "Compare, or tick players in Scout", what: "Side-by-side percentile profiles with the differences spelled out.", href: "/compare" },
  { name: "Track players you like", where: "Star any player, then open Shortlist", what: "Live numbers in the same table as Scout, your own note on each, and a tray to compare them.", href: "/shortlist" },
  { name: "What a number means", where: "Dictionary, or hover any (i) button", what: "Every metric, raw or derived: its formula, inputs, how to read it, caveats and typical values.", href: "/dictionary" },
  { name: "How fresh the data is, and what failed", where: "Data", what: "Automatic updates, coverage of every league season, what the last cycle did, what failed and when it will retry. Switch event data on or off.", href: "/data" },
];
