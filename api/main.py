"""ACC Reality Check API.

Serves results from acc.db, the SQLite database built by "ACC Reality Check.ipynb".
It reads nothing but that file and makes no outside requests, so it runs on a free
PythonAnywhere account.

Run it locally from the repository root:
    uvicorn main:app --app-dir api --reload
then open http://127.0.0.1:8000/docs
"""
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query

HERE = Path(__file__).resolve().parent
# On PythonAnywhere acc.db is uploaded next to main.py; in the repository it sits one folder up.
DB_CANDIDATES = (HERE / "acc.db", HERE.parent / "acc.db")

# Request value -> player_games column. Column names cannot be ? placeholders, so only these are allowed.
LEADER_STATS = {"points": "pts", "rebounds": "reb", "assists": "ast", "steals": "stl", "blocks": "blk"}
# Like the NCAA's statistical leaders, a player qualifies by appearing in 75% of his team's games.
MIN_SHARE_OF_GAMES = 0.75
STRONG_RECORD = 0.75

app = FastAPI(
    title="ACC Reality Check",
    description=(
        "Which ACC men's basketball teams are as good as their records? Records and box scores come "
        "from ESPN, ratings from Bart Torvik's newest saved snapshot. DS2002 Fall 2026 capstone."
    ),
    version="1.0.0",
)


def database_path():
    for path in DB_CANDIDATES:
        # A 0-byte acc.db is what SQLite leaves behind when the site ran before the real file arrived.
        if path.exists() and path.stat().st_size > 0:
            return path
    raise HTTPException(status_code=500, detail="acc.db is missing or empty next to main.py; upload it and reload.")


def query(sql, params=()):
    """Run one read-only query and return its rows as dictionaries."""
    uri = database_path().as_uri() + "?mode=ro"   # read-only, so a bad path can never create an empty database
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def newest_snapshot():
    return query("SELECT MAX(snapshot_date) AS d FROM ratings")[0]["d"]


def find_team(name, acc_only):
    """Look a team up by any ESPN or Torvik spelling ('NC State', 'N.C. State', 'nc-state')."""
    candidates = [name.strip(), name.strip().replace("-", " ").replace("_", " ")]
    for candidate in candidates:
        rows = query(
            """
            SELECT t.team_id, t.espn_name, t.torvik_name, t.is_acc
            FROM team_crosswalk c
            JOIN teams t ON t.team_id = c.team_id
            WHERE lower(c.source_name) = lower(?)
            """,
            (candidate,),
        )
        if rows and (rows[0]["is_acc"] or not acc_only):
            return rows[0]
    if not acc_only:
        # Teams no ACC school has played are in Torvik's file but not in the crosswalk.
        for candidate in candidates:
            rows = query(
                "SELECT NULL AS team_id, torvik_team AS espn_name, torvik_team AS torvik_name, 0 AS is_acc "
                "FROM ratings WHERE lower(torvik_team) = lower(?) LIMIT 1",
                (candidate,),
            )
            if rows:
                return rows[0]
    kind = "ACC team" if acc_only else "team"
    raise HTTPException(status_code=404, detail=f"No {kind} named '{name}'. Try a name from /teams.")


TEAM_SUMMARY_SQL = """
WITH latest AS (
    SELECT * FROM ratings WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM ratings)
),
acc AS (
    SELECT tg.team_id,
           COUNT(*)               AS games,
           SUM(tg.win)            AS wins,
           COUNT(*) - SUM(tg.win) AS losses,
           AVG(r.barthag)         AS avg_opp_barthag,
           COUNT(*) - COUNT(r.barthag) AS unrated_opponents
    FROM team_games tg
    JOIN teams t   ON t.team_id = tg.team_id AND t.is_acc = 1
    JOIN teams opp ON opp.team_id = tg.opponent_id
    LEFT JOIN latest r ON r.torvik_team = opp.torvik_name
    GROUP BY tg.team_id
)
SELECT t.team_id, t.espn_name AS team, t.torvik_name,
       a.wins, a.losses, a.wins || '-' || a.losses AS record,
       ROUND(1.0 * a.wins / a.games, 3)  AS win_pct,
       ROUND(l.adj_margin, 1)            AS efficiency_margin,
       ROUND(l.barthag, 3)               AS barthag,
       l.barthag_rank                    AS national_rank,
       ROUND(a.avg_opp_barthag, 3)       AS avg_opponent_barthag,
       a.unrated_opponents,
       a.avg_opp_barthag >= (SELECT AVG(avg_opp_barthag) FROM acc) AS tough_schedule
FROM acc a
JOIN teams t  ON t.team_id = a.team_id
JOIN latest l ON l.torvik_team = t.torvik_name
ORDER BY l.adj_margin DESC
"""


def label(row):
    """A short verdict: how strong the record is, and how hard the schedule behind it has been."""
    schedule = "tough schedule" if row["tough_schedule"] else "soft schedule"
    if row["losses"] == 0:
        return f"unbeaten, {schedule}"
    record = "strong record" if row["win_pct"] >= STRONG_RECORD else "mixed record"
    return f"{record}, {schedule}"


def team_summaries():
    rows = query(TEAM_SUMMARY_SQL)
    for row in rows:
        row["label"] = label(row)
        row["tough_schedule"] = bool(row["tough_schedule"])
    return rows


@app.get("/")
def root():
    """What this API serves and where its data comes from."""
    counts = query("SELECT COUNT(*) AS games, MIN(game_date) AS first, MAX(game_date) AS last FROM games")[0]
    return {
        "project": "ACC Reality Check (DS2002 Fall 2026)",
        "ratings_snapshot": newest_snapshot(),
        "games": counts["games"],
        "game_dates": [counts["first"], counts["last"]],
        "routes": ["/teams", "/teams/{team}", "/games?date=YYYY-MM-DD", "/matchup?a=...&b=...",
                   "/leaders?stat=points|rebounds|assists|steals|blocks", "/docs"],
    }


@app.get("/teams")
def teams():
    """All 18 ACC teams with record, efficiency margin, average opponent Barthag, and a label.

    A record is strong at a winning percentage of .750 or better. A schedule is tough when the team's
    average opponent Barthag is at or above the ACC average.
    """
    return {
        "ratings_snapshot": newest_snapshot(),
        "label_rule": "strong record = win_pct >= .750; tough schedule = avg_opponent_barthag >= ACC average",
        "teams": team_summaries(),
    }


@app.get("/teams/{team}")
def one_team(team: str):
    """One ACC team's summary and its last five games. Any ESPN or Torvik spelling works."""
    found = find_team(team, acc_only=True)
    summary = next(row for row in team_summaries() if row["team_id"] == found["team_id"])
    last_five = query(
        """
        SELECT tg.game_date, opp.espn_name AS opponent, tg.site,
               tg.pts_for, tg.pts_against, tg.margin,
               CASE WHEN tg.win = 1 THEN 'W' ELSE 'L' END AS result
        FROM team_games tg
        JOIN teams opp ON opp.team_id = tg.opponent_id
        WHERE tg.team_id = ?
        ORDER BY tg.game_date DESC, tg.game_id DESC
        LIMIT 5
        """,
        (found["team_id"],),
    )
    return {"ratings_snapshot": newest_snapshot(), **summary, "last_five_games": last_five}


@app.get("/games")
def games_on(date: date = Query(..., description="Eastern game date, YYYY-MM-DD")):
    """Every game in the database on one Eastern date, with both teams and both scores."""
    rows = query(
        """
        SELECT g.game_id, g.game_date, g.start_utc,
               a.espn_name AS away_team, g.away_score,
               h.espn_name AS home_team, g.home_score,
               g.neutral_site
        FROM games g
        JOIN teams h ON h.team_id = g.home_id
        JOIN teams a ON a.team_id = g.away_id
        WHERE g.game_date = ?
        ORDER BY g.start_utc
        """,
        (date.isoformat(),),
    )
    for row in rows:
        row["neutral_site"] = bool(row["neutral_site"])
    return {"date": date.isoformat(), "count": len(rows), "games": rows}


@app.get("/matchup")
def matchup(a: str = Query(..., description="first team"), b: str = Query(..., description="second team")):
    """Both teams' newest ratings, the favorite (higher Barthag), and the gap between their efficiency margins."""
    snapshot = newest_snapshot()
    sides = []
    for name in (a, b):
        team = find_team(name, acc_only=False)
        if team["torvik_name"] is None:
            raise HTTPException(status_code=404, detail=f"'{name}' has no Torvik rating (not a Division I team).")
        rating = query(
            """
            SELECT ROUND(barthag, 3) AS barthag, barthag_rank AS national_rank,
                   ROUND(adjoe, 1) AS adjoe, ROUND(adjde, 1) AS adjde,
                   ROUND(adj_margin, 1) AS efficiency_margin, record
            FROM ratings WHERE snapshot_date = ? AND torvik_team = ?
            """,
            (snapshot, team["torvik_name"]),
        )[0]
        sides.append({"team": team["espn_name"], **rating})
    first, second = sides
    if first["barthag"] == second["barthag"]:
        favorite = None
    else:
        favorite = max(sides, key=lambda side: side["barthag"])["team"]
    return {
        "ratings_snapshot": snapshot,
        "a": first,
        "b": second,
        "favorite": favorite,
        "efficiency_margin_gap": round(abs(first["efficiency_margin"] - second["efficiency_margin"]), 1),
    }


@app.get("/leaders")
def leaders(
    stat: str = Query(..., description="points, rebounds, assists, steals, or blocks"),
    limit: int = Query(10, ge=1, le=100, description="how many players to return"),
):
    """ACC players ranked by a per-game stat, among players who appeared in 75% of their team's games."""
    column = LEADER_STATS.get(stat.lower())
    if column is None:
        raise HTTPException(status_code=400,
                            detail=f"stat must be one of {', '.join(LEADER_STATS)}; got '{stat}'.")
    # The column name comes from LEADER_STATS, never from the request; the values still use placeholders.
    rows = query(
        f"""
        WITH team_n AS (SELECT team_id, COUNT(*) AS team_games FROM team_games GROUP BY team_id)
        SELECT MAX(pg.player) AS player, t.espn_name AS team,
               COUNT(*) AS games,
               SUM(pg.{column}) AS total,
               ROUND(1.0 * SUM(pg.{column}) / COUNT(*), 1) AS per_game
        FROM player_games pg
        JOIN teams t  ON t.team_id = pg.team_id AND t.is_acc = 1
        JOIN team_n n ON n.team_id = pg.team_id
        GROUP BY pg.athlete_id, pg.team_id
        HAVING COUNT(*) >= ? * MAX(n.team_games)
        ORDER BY 1.0 * SUM(pg.{column}) / COUNT(*) DESC, total DESC
        LIMIT ?
        """,
        (MIN_SHARE_OF_GAMES, limit),
    )
    return {"stat": stat.lower(), "qualifier": "appeared in at least 75% of team games", "players": rows}
