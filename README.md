# ACC Reality Check

DS2002 Fall 2026 capstone · **Viet Huynh** (solo project)

Which ACC men's basketball teams are as good as their records, and which ones built their records on easy opponents? This project pulls Bart Torvik's team ratings and ESPN's game data, cleans and joins them in a pipeline, stores everything in a SQLite database (`acc.db`), answers six questions with SQL, and publishes the results as a FastAPI web API.

- **Notebook:** [`ACC Reality Check.ipynb`](ACC%20Reality%20Check.ipynb) (pipeline, the six answers, charts, decision log)
- **API:** `https://gzw2nc.pythonanywhere.com` (PythonAnywhere account `gzw2nc`) (code in [`api/`](api/))
- **Reflection:** at the end of the notebook, section 7
- **Presentation video:** https://youtu.be/4rbcAEMkyKY

## Sources and pull dates

| Source | Address | Pulled |
|---|---|---|
| Bart Torvik team ratings (CSV, one row per Division I team) | https://barttorvik.com/2027_team_results.csv | One snapshot per day from 2026-11-18 through 2026-12-18, saved as `raw/torvik/torvik_YYYY-MM-DD.csv`. Downloaded on their own dates: 2026-12-14, 12-16, 12-17, 12-18. The other 27 were rebuilt on 2026-12-17 from Torvik's T-Rank Time Machine archive (https://barttorvik.com/timemachine/bundles/2027_team_results_daily.zip), where `torvik_D.csv` holds the archive's ratings dated D-1, rounded to 4 decimals. [`raw/torvik/SNAPSHOTS.md`](raw/torvik/SNAPSHOTS.md) lists the source of every file. |
| ESPN scoreboard (JSON, every game an ACC team played on one date) | https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard?groups=2&dates=YYYYMMDD&limit=200 | Pulled 2026-12-14 for every date from 2026-11-01 through 2026-12-13, and 2026-12-18 for 2026-12-14 through 2026-12-17 |
| ESPN game summary (JSON, the box score for one game) | https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/summary?event=GAME_ID | Pulled with the scoreboards for all 215 finished games (204 on 2026-12-14, 11 on 2026-12-18) |

Every raw response is saved under `raw/` and read from there on later runs. The ESPN files in `raw/espn/` are not committed; the notebook rebuilds them from the source. The Torvik snapshots in `raw/torvik/` are committed, because a past day's file cannot be downloaded again; every snapshot is also kept in the `ratings` table of `acc.db`.

## How to run the notebook

1. Use Python 3.10 or newer and install the packages: `pip install pandas matplotlib requests jupyter`.
2. Open `ACC Reality Check.ipynb` from the repository folder and choose **Restart & Run All**.
3. The Extract section saves today's Torvik CSV and every ESPN date through yesterday. If Torvik refuses the request, the cell stops and says so: open the CSV address in a browser, save the file as `raw/torvik/torvik_YYYY-MM-DD.csv` with today's date, and run again.
4. A first run with an empty `raw/` folder makes about 250 ESPN requests and takes a few minutes. Later runs read the saved files and take seconds, adding only the new days.

Each run loads with `INSERT OR REPLACE`, so rerunning adds new games and snapshots to `acc.db` without duplicating rows.

## The database

`acc.db` holds six tables, each with a primary key.

| Table | One row per | Primary key | Contents |
|---|---|---|---|
| `teams` | team in the games | `team_id` | ESPN id, ESPN name, Torvik name (NULL outside Division I), ACC flag |
| `team_crosswalk` | source spelling | `source, source_name` | which ESPN or Torvik spelling belongs to which team, and how it was matched |
| `ratings` | team per snapshot date | `snapshot_date, torvik_team` | Torvik's record, adjusted efficiencies and margin, Barthag and its rank, tempo, sos, WAB for all Division I teams |
| `games` | finished game | `game_id` | Eastern game date, UTC start time, home and away teams and scores, neutral-site flag |
| `team_games` | team per game | `game_id, team_id` | opponent, site, points for and against, margin, win, box score totals, possessions |
| `player_games` | player per game | `game_id, athlete_id` | minutes, points, rebounds, assists, steals, blocks, turnovers, fouls, shooting |

## The API

Live address: **https://gzw2nc.pythonanywhere.com** (interactive docs at `/docs`). It reads only `acc.db` and uses `?` placeholders for every value that comes from a request.

| Route | Returns |
|---|---|
| `/teams` | the 18 ACC teams with record, efficiency margin, average opponent Barthag, and a label (strong record = win percentage of .750 or better; tough schedule = average opponent Barthag at or above the ACC average) |
| `/teams/{team}` | one team's summary and its last five games with opponent and margin; any ESPN or Torvik spelling works; 404 for an unknown team |
| `/games?date=YYYY-MM-DD` | every game on that Eastern date with both teams and both scores |
| `/matchup?a=...&b=...` | both teams' newest ratings, the favorite (higher Barthag), and the gap between their efficiency margins; 404 for an unknown or unrated team |
| `/leaders?stat=...` | ACC players ranked per game by `points`, `rebounds`, `assists`, `steals`, or `blocks` (players in 75% of their team's games); 400 for any other stat |

Run it locally from the repository root with `pip install -r api/requirements.txt` and `uvicorn main:app --app-dir api`, then open http://127.0.0.1:8000/docs. Locally it reads the `acc.db` in the repository root; on PythonAnywhere it reads the copy uploaded next to `main.py`.

Local test with uvicorn, 2026-12-14:

| Request | Status | Result |
|---|---|---|
| `/teams` | 200 | 18 teams |
| `/teams/Virginia`, `/teams/n.c. state`, `/teams/virginia-tech` | 200 | summary and last five games |
| `/teams/Kentucky`, `/teams/Nowhere State` | 404 | not an ACC team |
| `/games?date=2026-12-02` | 200 | 6 games, including Kentucky 76, Virginia 73 |
| `/games?date=2026-07-04` | 200 | 0 games |
| `/games?date=12-13-2026` | 422 | not a YYYY-MM-DD date |
| `/matchup?a=Duke&b=North Carolina` | 200 | Duke favored |
| `/matchup?a=Duke&b=Adams State` | 404 | no Torvik rating |
| `/leaders?stat=points` (also rebounds, assists, steals, blocks) | 200 | ranked players |
| `/leaders?stat=dunks` | 400 | stat not allowed |
| `/docs` | 200 | all five routes listed |

### Deploying to PythonAnywhere

Following the course how-to: create the `my_fastapi` folder and the `my_venv` virtual environment, install `fastapi` and `uvicorn[standard]` into it, upload `api/main.py` **and** `acc.db` into `~/my_fastapi/`, and create the site with

```
pa website create --domain USERNAME.pythonanywhere.com --command '/home/USERNAME/.virtualenvs/my_venv/bin/uvicorn --app-dir /home/USERNAME/my_fastapi --uds ${DOMAIN_SOCKET} main:app'
```

After every new pipeline run, upload the new `acc.db`, check its size with `ls -lh ~/my_fastapi/acc.db`, and run `pa website reload --domain USERNAME.pythonanywhere.com`.

## Repository

```
ACC Reality Check.ipynb   the pipeline, answers, charts, and decision log
acc.db                    the database the answers and the API come from
api/main.py               the FastAPI application
api/requirements.txt      packages the API needs
raw/torvik/               the daily Torvik snapshots and SNAPSHOTS.md (committed)
raw/espn/                 saved ESPN responses (not committed; rebuilt by the notebook)
```

## Reflection

The answers to the five reflection questions are at the end of the notebook, in section 7.

## Presentation video

[Watch the presentation on YouTube](https://youtu.be/4rbcAEMkyKY)
