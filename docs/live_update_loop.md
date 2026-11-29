# Live update loop

The live update loop keeps the Current Traffic page up to date. Each time the traffic source delivers a new 15-minute interval, the loop simulates it, calculates its KPIs and builds its playback, and the page shows it within a few minutes. It implements option A2 of issue #48, **short runs chained through saved state**, which the team chose after the five experiments of #48.

```text
traffic source: the RCRC traffic feed, port 8002
   │  every 15 minutes: one new interval
   ▼
simulation/live/demand.py      the new interval's demand, built once and then kept
   ▼
simulation/live/update.py      plan the chain's departures, run one SUMO segment from the last saved state
   ▼
simulation/live/publish.py     KPIs of the last two intervals, their playback, run.json
   ▼
frontend/public/data/INT_001/live/    read by the Current Traffic page
```

## How to run it

The [launcher](launcher.md) starts the loop together with the RCRC traffic feed: `python -m backend.start`. To run the loop on its own, with the [RCRC traffic feed](rcrc_traffic_feed.md) running, from the repository root:

```powershell
python simulation/scripts/run_live.py --source rcrc          # runs until Ctrl+C
python simulation/scripts/run_live.py --source rcrc --once   # one pass, then exits
```

| Option | Meaning |
| --- | --- |
| `--source`, `--source-url` | `rcrc`, the default, at `http://127.0.0.1:8002`, or `synthetic` at `:8000` |
| `--work-dir` | The chains' working files; default `simulation/outputs/live/` |
| `--out` | Where the page reads; default `frontend/public/data/<intersection>/live/` |
| `--poll` | Seconds between passes; default 10 |
| `--seed`, `--mapping`, `--net`, `--sumo-bin` | As for `run_baseline.py`; seed 42 |
| `--no-backfill` | Does not fill in the timeline after a restart, as [section 6.1](#61-filling-in-the-timeline-after-a-restart) describes |
| `--verbose` | Logs every pass |

Both folders are ignored by Git: the loop rebuilds live outputs, and they are never committed. The loop logs one line per update, for example `RUN_LIVE_20260819T0245_S42: interval ending 08:15 done in 16 s`. Keep the computer awake while the loop runs, as [Launcher](launcher.md) describes: sleep stops the loop.

The tests are listed in [section 9](#9-tests).

## 1. Why chained runs

A digital twin's simulation must carry on from one interval to the next: the queue at 08:14 is still there at 08:15. Experiment 5 of #48 compared three ways of keeping that state, on a synthetic day with 79 updates:

| Option | How | Result |
| --- | --- | --- |
| Anchored replay | Simulate the whole day again at every update | Exact, but each update takes longer than the one before |
| **A2, saved-state chain**, chosen | Simulate 15 minutes, save SUMO's state, continue from it at the next update | Within 2.8 % of one uninterrupted run, with no drift over the day; flat cost |
| A1, one long TraCI session | One SUMO process all day, with cars added live | As far from the uninterrupted run as another seed, 12.1 %; a crash loses the state |

A2 also leaves a saved state of "now" at every update, which forecasts and interventions can start from.

## 2. One chain

A **chain** is one run of the live twin. It starts with a warm-up and grows by one interval at every update. The daily chain warms up for 15 minutes before 03:00; a chain started during the day warms up from 02:45 to the newest interval. Each interval is simulated by one **segment**: a bounded SUMO run that loads the state the previous segment saved, in `simulation/live/segments.py`.

| | |
| --- | --- |
| Second 0 | The start of the warm-up, as in every Jaadah run, so the KPI engine and the playback builder read a chain as they read a baseline run |
| Run ID | `RUN_LIVE_<second 0>_S<seed>`, for example `RUN_LIVE_20260819T0245_S42` |
| Daily chain | Starts at 03:00 with a warm-up from 02:45, the quietest hour. A day runs from 03:00 to 03:00, so 01:00 belongs to the day before |
| Other chains | A chain started at another time, such as the first start, after a pause or after a long stop, starts at the newest data instead of simulating the whole day so far. It warms up from the start of the day, 02:45, as far back as the intervals can be built, as [section 2.5](#25-warm-up-of-a-chain-started-during-the-day-and-outages) describes, and shows the newest interval at once. Its run ID names the moment it is first shown, `RUN_LIVE_<epoch>_R<HHMM>_S<seed>`, because it can start at the day chain's epoch. When the interval before the newest cannot be built, as after a pause, the newest interval alone is the warm-up and results follow one interval later. A warm-up that crosses 03:00 belongs to the chain: a chain belongs to the day its results start in. The hours before its first interval are filled in afterwards, as [section 6.1](#61-filling-in-the-timeline-after-a-restart) describes |
| Filled-in chains | Chains that fill in the timeline after a restart carry the tag `_B`, for example `RUN_LIVE_20260819T0245_R1730_B_S42`, so their run IDs never match a chain the loop ran |

### 2.1 Where a segment stops: the 60-second lag

The demand planner starts each vehicle earlier than the time it was counted at the stop line, by its free-flow travel time from the network edge, as [SUMO demand generation](sumo_demand_generation.md) describes; on this network the longest is about 57 s. So some vehicles of the **next** interval must start before the newest interval ends, and their demand is not known yet.

Each segment therefore stops **60 s before** the end of its interval. The next interval's early vehicles then start on time in the next segment instead of late; Experiments 3–5 of #48 found this removes every late vehicle. `check_lag` refuses to start if a network change ever makes a free-flow time 60 s or longer.

| Update when the source has delivered | Segment simulates, in seconds from 02:45 | |
| --- | --- | --- |
| 03:00, for 02:45–03:00 | 0 – 840 | warm-up, nothing published |
| 03:15, for 03:00–03:15 | 840 – 1740 | 03:00–03:15 published, provisional |
| 03:30, for 03:15–03:30 | 1740 – 2640 | 03:00–03:15 final, 03:15–03:30 provisional |

### 2.2 How SUMO saves and loads state

Checked on SUMO 1.27.1:

- The random number generators are saved with the state, `--save-state.rng`, at 8 decimals, `--save-state.precision`. Without them a reloaded run draws other random numbers than an uninterrupted one would.
- SUMO writes a state for time *t* only if the run goes on past *t*, so a segment runs one step beyond its end and saves the state at its end.
- A segment that loads a state writes the timestep and the signal state at its begin time again. The earlier segment's copy is kept when outputs are joined, in `simulation/live/outputs.py`.
- A segment inserts the departures after its begin time, up to and including its end.
- SUMO is started directly, not stepped through TraCI: a segment needs no control while it runs.

### 2.3 How close a chain is to one uninterrupted run

Checked with RCRC demand over a 2-hour weekday morning in 9 segments, first with the old 120 s signal plan on 19 Nov 2026 and again with the Webster plan on 20 Nov:

- **Identical through the first reload.** After that, single vehicles start to differ by tiny amounts, because after a reload SUMO times the 3-second yellows, which are not a whole number of 0.4 s steps, one step differently. The signal cycle moves by one 0.4 s step once and stays there; it does not drift further.
- **Every KPI result has the same status,** ok, unavailable or not applicable, as in the uninterrupted run: 1,770 of 1,770. The values differ much less than they do between two seeds of the uninterrupted run:

| 90th percentile of the difference in KPI values | Old 120 s plan | Webster plan |
| --- | --- | --- |
| Chain against the uninterrupted run | 4.4 % | 0.6 % |
| Two seeds of the uninterrupted run, for scale | 13.5 % | 6.1–6.5 % |

- **The KPIs of each update,** from 45 minutes of FCD as [section 4](#4-kpis-and-playback) describes, are identical to those of the whole chain calculated at once: 1,470 of 1,470.

### 2.4 Step length: a chain identical to one uninterrupted run

The remaining difference comes from signal times that are not whole multiples of the 0.4 s step: the 3 s yellows, and on the Webster plan also the 27, 41 and 47 s greens. After a reload SUMO rounds them differently. Run with a 0.5 s step, which divides every time of the plan and is exact in binary, the same chain on the Webster plan and the same morning is practically identical to the uninterrupted run:

| Step | Timesteps that differ | Vehicles with identical trips | KPI results identical |
| --- | --- | --- | --- |
| 0.4 s, in use | 11,012 of 16,081 | 3,665 of 10,046 | 1,526 of 1,770 |
| **0.5 s** | **3 of 16,081** | **9,940 of 10,046** | **1,770 of 1,770** |
| 0.2 s | 17,483 of 40,201 | 4,832 of 10,046 | not measured |

0.2 s divides the plan on paper but is not exact in binary, so rounding returns. A 0.5 s step would also make runs a little faster. It is not adopted: the step length is part of the calibrated simulation, as [Calibration and validation](calibration.md) describes, so changing it needs the team's agreement and a new calibration run.

### 2.5 Warm-up of a chain started during the day, and outages

A chain that starts during the day, at the first start, after a pause or after a long stop, starts on empty roads. Where an approach is over capacity at a peak, as the West approach is in the evening under the fixed signal plan, its queue builds up over hours, so a short warm-up shows too little time loss. `analysis/rcrc_site_1444/warmup_evaluation.py` measured it: restarts at the busy times of a workday, a Friday and a Saturday, each warmed up on empty roads on the same demand, against a run from 03:00. The table gives the mean time loss of the vehicles departing in the hour after the restart, as SUMO's `timeLoss` in the trip information rather than the KPI engine's control delay, as the mean of 3 seeds:

| Restart | 15 min | 30 min | 60 min | 90 min | 2 h | 3 h | 4 h |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Tue 6 Oct 07:45 | −1.6 % | −0.7 % | −0.4 % | −1.3 % | −0.1 % | +0.1 % | −0.6 % |
| Tue 6 Oct 14:15 | −1.5 % | −0.5 % | +0.2 % | −0.9 % | −1.9 % | −1.8 % | −1.8 % |
| **Tue 6 Oct 17:30** | **−29.7 %** | **−30.0 %** | **−29.7 %** | **−30.0 %** | **−30.5 %** | **−26.1 %** | **−6.8 %** |
| Thu 8 Oct 07:45 | −0.1 % | +0.3 % | −0.3 % | +0.3 % | +0.3 % | −0.1 % | 0.0 % |
| Thu 8 Oct 14:15 | −0.5 % | −0.7 % | −0.3 % | −0.1 % | +0.2 % | −0.3 % | +0.6 % |
| **Thu 8 Oct 17:30** | **−46.9 %** | **−18.8 %** | **−15.8 %** | **−15.8 %** | **−15.7 %** | **−15.3 %** | **−0.7 %** |
| Fri 25 Sep 17:30 | 0.0 % | 0.0 % | −0.3 % | +0.2 % | −0.1 % | +0.6 % | −0.2 % |
| Fri 25 Sep 21:30 | −0.6 % | −1.2 % | −0.2 % | +0.3 % | +1.9 % | +1.3 % | +1.5 % |
| Sat 3 Oct 17:30 | +0.6 % | −0.1 % | +0.1 % | −0.3 % | −0.1 % | −0.5 % | −0.2 % |
| Sat 3 Oct 21:30 | −0.5 % | −0.5 % | −0.4 % | −0.2 % | −0.5 % | −0.3 % | −0.9 % |

Most restarts need no more than 15 minutes, but at the workday evening peak no warm-up up to 4 hours is reliably enough: the queue builds through the afternoon, and by more on busier days; on 18 Aug, 2.5 hours was enough. So a chain started during the day warms up **from the start of the day**, 02:45, as the day's chain does, as far back as the intervals can be built, with `RESTART_WARMUP_INTERVALS = None`. That gives it the queues the day's chain would have. Warm-up intervals run SUMO only, without KPIs or playback, but each takes longer as the day's traffic builds: on a laptop, from about 2 s at night to about 60 s in the afternoon, so a restart at 17:00 took about 40 minutes before its first interval was shown.

**Outages.** After a 3-hour outage ending at 17:30 on those two workdays, a chain warmed up from 03:00 on the real counts, with the 3 silent hours estimated, showed +0.6 % and +0.5 % mean time loss against the real day, over 3 seeds each and all within about 1 %. These two figures come from a one-off run that is not in the repository: `warmup_evaluation.py` reproduces only the next case. Without the hours before the outage, warmed up on estimated traffic only, it is 5–8 % off, and a restart after the outage on empty roads is as far off as the table above. So the live loop goes on simulating through an outage of any length on estimated traffic, since `LIVE_FALLBACK_GAP_INTERVALS` has no limit, and shows it on the page as "No detector data" rather than pausing and restarting. It pauses only when an interval cannot be estimated at all, because its time slot has fewer than 3 earlier values of its day type. At site 1444 this happens on Friday and Saturday afternoons, where outages recur in the same slots. Friday and Saturday evenings need no long warm-up, as the table shows, so the restart after such a pause is close to the day's chain.

## 3. Demand

Each update builds the movement demand of the **newest interval only**, with the same transformation as every Jaadah run, as [Traffic demand transformation](traffic_demand_transformation.md) describes, and adds it to the chain's demand file, `live_demand.json`. Earlier intervals are never rebuilt.

- **Built once, kept unchanged.** The intervals already simulated must keep the demand they were simulated with. Demand IDs and each record's departures depend only on the movement, the interval and the seed, so adding an interval changes nothing before it. Each update also checks this: the departures already simulated are fingerprinted, and an update whose plan would change them stops with an error instead of running.
- **History.** The 35 whole days before the interval's day, plus that day up to the interval, fetched again at every update in about a second. Whole days give every time slot the same days behind it. The history includes the chain's own day, so a gap is counted back from the newest interval, not from the end of the history.
- **Missing counts** are estimated as in every run: from neighboring detectors first, otherwise from the time-slot average scaled by the hour before the gap, for up to 5 intervals. **Only the live loop** then goes on with the plain time-slot average, however long the gap, through `fallback_gap_intervals=LIVE_FALLBACK_GAP_INTERVALS`, which has no limit. After 5 intervals the hour before no longer helps, but the plain average is as accurate at the 6th interval as at the 1st. These intervals are shown as "No detector data", never as traffic; simulating them keeps the queues right for the results after the outage, as [section 2.5](#25-warm-up-of-a-chain-started-during-the-day-and-outages) describes. Baseline and historical runs keep the gap limit of 5.
- **Estimated intervals.** An interval in which any count was estimated for a silent detector is recorded with its approaches and methods. The page shows "No detector data" for it instead of KPIs and cars: estimated results are hidden on Current Traffic and kept in the trends. The simulation still runs on the estimate, so the chain stays continuous and the intervals after the outage start from realistic queues. Allocated shared lanes and the slip and bypass shares are assumptions of every interval, not missing data, so they do not mark an interval.
- **Rejected rows** are left out and reported, as in all ingestion; the loop logs how many there are per interval. Their detectors count as not reported, so they are estimated and the interval is marked.

## 4. KPIs and playback

After each segment, `publish.py`:

1. joins the outputs: the FCD of the **last 3 segments**, 45 minutes, and the trip information and signal states of the whole chain, which are both small;
2. calculates the KPIs of the **previous and the newest interval**, the newest provisional, with the KPI engine's time window from [KPI engine](kpi_engine.md) section 16.5, and merges them into the day's `kpis.json` and `kpis_all.json`;
3. rebuilds the vehicle files of the same two intervals with `build_interval_payloads` in `simulation/scene_3d/build_playback.py`, and the signal file;
4. writes `run.json` last.

Why these rules:

- **45 minutes of FCD** is the two intervals reported plus one before them, so every vehicle that arrives in them is seen before it enters its measurement zone. A vehicle already inside its zone when this FCD starts entered before it, belongs to an earlier interval, and is left out, through `fcd_start_s` in `collect_vehicle_passages`. With these rules the results are **identical** to calculating the whole chain at once: 1,470 of 1,470 in the 19 Nov check.
- **The previous interval is calculated again.** At the last update it was the newest, simulated only up to 60 s before its end, with vehicles still driving. Now it is complete, and its values are final.
- **The planned departures given to the KPIs end where the simulation ends.** A vehicle planned for later has not been simulated yet; it is not "never inserted".
- **The KPI engine is given the chain as a completed run.** It only calculates KPIs of a completed run, and everything it is given has been simulated to its end.
- **Every file is written under a temporary name and renamed**, with `run.json` last, so the page never reads a half-written file and `run.json` always describes files that are already there. On Windows a rename fails while another program, such as OneDrive or a virus scanner, has the file open for a moment, so `replace` in `publish.py` tries it again for up to about 5 seconds; a status that still cannot be written is logged and written again at the next pass, not counted as a failed update.
- **Each folder holds one run, and the page shows the last 24 hours.**
  - When a new chain publishes for the first time, the run in `live/` moves to `live/previous/`: `run.json` leaves `live/` first and arrives in `previous/` last. The run that was in `previous/` moves to `live/earlier/<run ID>/` in one rename and is listed in `live/earlier/index.json`, oldest first. So any number of restarts in a day, such as a computer that slept or a loop that was stopped, keeps every earlier run, not only the last one.
  - "Oldest first" means by the first moment a run shows, its run start plus its analysis start, not by its run start: every chain of a day starts at 02:45, because a restart warms up from the start of the day. The page orders the runs the same way, and treats the run just before the newest one as the previous run, whichever folder it is in. After a restart that is usually a filled-in run in `earlier/`, as [section 6.1](#61-filling-in-the-timeline-after-a-restart) describes.
  - After every update, the intervals that are 24 hours older than the newest interval are dropped from `previous/` and from every run in `earlier/`: first from its `run.json`, whose analysis period then starts later, then their vehicle files, and the folder once none is left. `index.json` is written again, and `earlier/` is removed when it is empty.
  - The page joins all the runs on one timeline, so it always shows the last 24 hours, across the 03:00 handover and across restarts. An interval that no run covers, because the loop was not running, gets an empty bar whose hover says "Not simulated", so the gap shows and the bars on its two sides are not read as next to each other. The scene shows one run at a time and switches when a bar of another run is chosen.
  - A new chain's first update is built in `live/.next/` while the previous chain stays on the page. Only when its `run.json` is written does the previous chain move to `previous/` and the new files move into `live/`, with `run.json` last. So `live/run.json` is missing only while the files are renamed, not for the minute or two the first update takes. If a new run's first publish fails half way, `.next/` is discarded at the next attempt and the page keeps the previous chain.
- **Only the loop's own files are moved or deleted.** The output folder must be named `live` and hold a live run or nothing, as `check_output_folder` checks, and cleaning up deletes only chain folders: `RUN_LIVE_*` folders with a `chain.json`. A wrong `--out` or `--work-dir` is refused or left alone instead of losing the committed sample run or the baseline runs.
- **One log line per interval with its KPIs.** After each update the loop logs the final control delay of the interval before the newest, at the intersection and on each approach, or the KPI engine's reason for not measuring it, for example `APP_S none (... end of the measurement zone ...)`. What the page showed for an interval can then be checked later, after its files are gone.

An update takes from about 5 s at night to about 100 s at the evening peak, measured on a weekday on RCRC demand with the Webster plan, on a 2-core cloud machine:

| Hour, 18 Aug | 07 | 08 | 13 | 14 | 16 | 17 | 18 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Longest update | 38 s | 50 s | 41 s | 52 s | 78 s | 87 s | 100 s |

On a laptop the evening peak of Sunday 30 Aug was slower still: updates took up to about 320 s at 19:30–20:00, when more than 200 vehicles could not enter the network on the West approach.

The time follows the traffic in the last 45 minutes, not the length of the day. About half is building the vehicle playback, a quarter the KPI measurements, a tenth the SUMO segment, and the parts that grow with the day, joining the trip records and the demand files, about 3 %. The 15 minutes between intervals leave a wide margin, but the page's live clock leaves an update only about 4 minutes, as the next section explains.

## 5. `run.json` of a live run

Every run has a playback index, `run.json`, described in the [3D scene guide](../simulation/scene_3d/README.md). A live run's has `status` `running` and a `live` part:

| Field | Meaning |
| --- | --- |
| `source` | `live` |
| `status` | `running` while the loop runs, also while it waits or is paused; `completed` once it has stopped |
| `live.state` | `running`: up to date, or catching up. `starting`: a new chain is warming up, and this `run.json` still describes the previous one. `waiting`: the traffic source cannot be reached, or has no data yet. `paused`: an interval cannot be built, as [section 6](#6-outages-pauses-and-restarts) describes. `stopped`: the loop was stopped |
| `live.message` | Why, in words, for the page |
| `live.updated_at` | When the loop last reported, in real time; it reports every pass, about every 10 s |
| `live.data_until` | End of the newest interval simulated, in data time |
| `live.simulated_until_s` | Where the simulation stopped, in seconds from `run_start`: `data_until` minus the lag |
| `live.clock_offset_s` | How far the source's clock is behind the real clock, in seconds: 13 weeks for the RCRC traffic feed, from its `replay_time` in `/health`, and 0 for a source on real time. The page uses it for the live clock |
| `live.lag_s`, `live.update_interval_s` | 60 and 900 |
| `live.provisional_interval_start_s` | Start of the provisional, newest interval, in seconds from `run_start` |
| `live.estimated_intervals` | `[{start_s, end_s, approach_ids, methods}]`: intervals with estimated traffic |
| `live.problems`, `live.since_interval_end` | Only while paused: the demand problems, at most 10, and the interval the pause began at; removed when the pause ends |

### The page's live clock

While it follows the live run, the page plays the traffic at the time it happened in data time, **20 minutes behind it**: the moment shown is the source's "now", the real time minus `clock_offset_s`, minus 20 minutes. By then that moment has been simulated whenever an update takes less than about 4 minutes: an interval arrives only after it ends, the loop stops 60 s early, and the page looks for new files every minute. An update takes up to about 100 s at the evening peak on the machine of [section 4](#4-kpis-and-playback), but up to about 320 s on a laptop at the busiest evening intervals; there the scene waits a minute or two at the end of what has been simulated.

- **One moment everywhere.** The scene is moved to that moment at every frame, so reloading the page, a second tab or another laptop all show the same moment, and a tab left in the background is right again when it comes back.
- **No jumps.** A new interval is published a few minutes before the clock reaches it, so the playback runs on without a jump. If the simulation has not reached the moment, because the loop is late or stopped, the scene waits at the end of what has been simulated. In the minutes after a new chain is published, at 03:00 or after a restart, the clock has not reached its start, so the page keeps playing the previous run and moves into the new one at its start, without a pause.
- **The time shown is the traffic's.** The info button next to the "Live" badge explains the delay.
- **The timeline stops at the interval the clock is in.** A new interval's bar appears when the clock reaches it, a few minutes after it is published, so the timeline, the scene, the clock and the KPIs always agree on what "now" is. Clicking an earlier interval replays it; clicking the newest interval follows the clock again.
- **Swapping runs in place.** When a new interval is published, or another run such as the previous day's is picked on the timeline, the scene loads only the run, meaning `run.json`, `signals.json` and the vehicle file of the moment shown, and swaps it in once those cars are loaded. The roads, buildings and camera stay, with no loading screen. Vehicle files already loaded for the same run are kept, except the newest two intervals, which each update rewrites.

`kpis.json` names the provisional interval too, as `provisional_interval_start`, described in [KPI engine](kpi_engine.md) section 16.4. The vehicle files of the warm-up intervals are listed in `intervals` but not written: the page shows only the analysis period, as for every run.

## 6. Outages, pauses and restarts

| Situation | What the loop does | What the page shows |
| --- | --- | --- |
| A new interval has arrived | Simulates and publishes it | The newest interval, provisional; the one before, final |
| No new interval yet | Reports that it is up to date | Unchanged |
| The traffic source cannot be reached | Keeps its chain, reports `waiting` and tries again at every pass | A "Not updating" badge whose info button says the traffic source cannot be reached; the results so far stay |
| Detectors silent, however long | Simulates on estimated traffic and marks the intervals | "No detector data" for those intervals, with no KPIs and no cars |
| An interval cannot be built: silent, with too few earlier days of the same type to estimate from | Pauses, and tries the newest interval at every pass | A "Paused" badge whose info button gives the reason; the last results stay |
| Data again after a pause | Starts a new chain at the first interval that can be built; the silent hour before cannot be built, so that interval is its warm-up | A "Starting" badge whose info button says a new run has started, while it warms up; results again one interval later, from the new chain only |
| 03:00 | Starts the new day's chain | The previous day until 03:15, marked as starting; then the new day from 03:00, with the previous day still on the timeline until it is 24 hours old |
| The loop is stopped with Ctrl+C | Writes `state: stopped` | "Live updates have stopped" in a banner above the page |
| The loop stops without saying so, as when the laptop sleeps | Nothing | After 30 minutes without a report, "Live updates are not arriving" in a banner above the page |
| The loop starts again | Continues its chain if it is at most 8 intervals behind, catching up one interval at a time; otherwise starts a new chain at the newest data, warmed up from the start of the day, and then fills in the hours before it, as [section 6.1](#61-filling-in-the-timeline-after-a-restart) describes | The missed intervals appear one by one, or the new chain's newest interval at once and the hours before it stretch by stretch |

A chain cannot continue across an interval without demand, because SUMO cannot skip simulated time. So after a pause the old chain ends and a new one starts. The old chain moves to `live/previous/`, and the one before it to `live/earlier/`, so the page still shows it on the timeline, with "Not simulated" bars where the loop was paused. Its `run.json` is marked `completed` as it moves.

An update that fails, for example because SUMO crashed, changes nothing in the chain's record. The loop reports the failure and tries the same update again at the next pass, first removing any segment folder it left behind. After 3 failures in a row, or at once when the chain itself is inconsistent because its departures would change, the loop starts a new chain at the newest data instead of retrying forever. A traffic source that cannot be reached because it is stopped, restarting or off the network is not a failed update: nothing was simulated, so the loop keeps its chain, reports `waiting`, and catches up when the source answers again, up to 8 intervals, as after a stop.

### 6.1 Filling in the timeline after a restart

A chain started during the day shows only its newest interval at first. Its warm-up from 02:45 runs SUMO only, so the hours before are simulated but not published, and the hours before 03:00 are not simulated at all. Without more, the page would show "Not simulated" for most of the last 24 hours, although the traffic source holds the data.

So after a new chain's first update, the loop looks for the stretches of the last 24 hours before it that no published run covers, as `missing_ranges` in `simulation/live/publish.py` finds them, and starts a **filler** for them: a separate process, `simulation/scripts/run_backfill.py`, that `simulation/live/backfill.py` describes. The filler runs an ordinary live chain over each stretch, newest first and never across 03:00, as fast as it can go, and publishes it into a folder of its own, `live/.backfill/<n>/live/`, which the page never reads. Each time a stretch is finished, the loop moves its runs into `live/earlier/`, lists them in `index.json` and trims them to the last 24 hours, and the page shows them at its next refresh, within a minute.

For example, a loop started at 17:30 publishes 17:15–17:30 once its warm-up is done. The filler then runs two chains: today's from 02:45, publishing 03:00–17:15, and yesterday's from 02:45, SUMO only up to 17:30, then publishing 17:30–03:00. On a laptop each filled interval took about 1–2.5 minutes at busy hours, so a stretch of 45 intervals took about 1.5–2 hours, and the filler's warm-up before a stretch late in the day takes as long as a restart's, up to about 40 minutes.

| Rule | Why |
| --- | --- |
| The filler is an ordinary chain, with the warm-up of any chain started during the day | Same epoch, seed, demand and segments as a chain the loop would have run, so it shows what the page would have shown. Simulating the warm-up again costs about a tenth of each update, as [section 4](#4-kpis-and-playback) shows; the KPIs and the playback, the other nine tenths, have to be built anyway |
| It runs as a separate process at low priority, and the loop freezes it, with its SUMO run, while it updates, with `simulation/live/freeze.py`, which uses NtSuspendProcess on Windows and SIGSTOP elsewhere. If it cannot be frozen, a flag, a file named `loop_busy` in the filler's working folder, still makes it wait before its next interval | The live updates are not delayed: the KPIs and the playback are Python work, which a thread in the loop's own process would hold up, and low priority alone does not lower disk use. On a laptop at the evening peak, live updates took 268–642 s with a filler running alongside; waiting only between intervals was not enough, because the filler's intervals and its warm-up run for minutes. With the filler frozen, an update takes as long as with no filler |
| Only the loop moves the filler's runs and writes `earlier/` | Two processes never write the same files |
| It simulates one interval past each stretch, except at 03:00 | The stretch's last interval is final, not provisional. The extra interval belongs to the next run, which the page shows there. At 03:00 it would start a new day's chain, so there the last interval stays provisional, as the daily chain's does |
| Before each stretch and each interval, it checks the traffic source's newest time: it starts a stretch where the page's 24 hours begin and stops one whose rest has aged out | The 24 hours move on while the filler works, and on a laptop a stretch can take hours. Without the check, a stretch filled late, such as the evening before after a long day, can be older than 24 hours by the time it is done, and the loop trims it all away as it moves it in |
| An interval that cannot be built is handled as the loop handles it | The chain pauses and starts again after it, and the interval stays "Not simulated": the source has no data for it |
| The loop looks for stretches once it has published, and after each new chain's first update, but not again when a filler finishes | An interval that cannot be built is not tried over and over |
| However the loop ends, its filler ends with it. The intervals the filler had published, of the stretch it was filling too, are moved onto the page when the loop stops, or when it starts again if it was ended by force; then the filler's files are removed | A stopped filler loses only the interval it was simulating. A stretch it had not finished ends at its last published interval, which stays provisional, as a stopped chain's does, and the next filler fills only what is left |

## 7. Working files and cleaning up

`simulation/outputs/live/` holds `active.json`, which names the chain the loop is running, and one folder per chain:

```text
RUN_LIVE_20260819T0245_S42/
  chain.json                  the chain's record: second 0, versions, its segments, its estimated intervals
  live_demand.json            the chain's demand, interval by interval
  demand/                     the SUMO demand files of the chain so far: route file, manifest, demand
  segments/007_0430/          one segment: routes.rou.xml, segment.sumocfg, sumo.log, state.xml.gz, raw/
  update/                     the joined outputs of the last update: FCD, trip information, signal states, manifest
backfill/                     the filler's chains while it runs, one folder per stretch, removed when it ends
  loop_busy                   raised by the loop while it updates; the filler waits while it is there
```

`chain.json` is written whole, under a temporary name and then renamed, after every segment. After each update the loop deletes the FCD of segments older than the last 3, keeps the saved states of the last 4, and deletes a chain's folder 24 hours after its last update. It deletes only `RUN_LIVE_*` folders with a `chain.json` and leaves anything else in the working folder alone. Trip information and signal states are small and kept for the chain. A day of playback in `live/`, `live/previous/` and `live/earlier/` together is about 2 GB; the fast run in [section 9](#9-tests) reached 1.9 GB for a weekday.

## 8. Limitations and open points

| Limitation | What would remove it |
| --- | --- |
| A chain started during the day warms up from 02:45, as far back as its intervals can be built. When the hours before cannot be built, as in a restart after a pause, the warm-up is shorter, and a restart at the workday evening peak then shows less time loss than the day had: about 30 % less on 6 Oct, as [section 2.5](#25-warm-up-of-a-chain-started-during-the-day-and-outages) shows | Keep the loop running from 03:00, so the day runs as one chain; an actuated signal plan, issue #70, would keep the queues from building up |
| A chain is very close to an uninterrupted run, about a tenth of the difference between two seeds, but not identical, as [section 2.3](#23-how-close-a-chain-is-to-one-uninterrupted-run) shows | A nightly rebuild of the day with one uninterrupted run, the anchored replay, if live and historical results must match exactly |
| At a site whose outages recur at the same time of the week, as at site 1444 on Friday and Saturday afternoons, those time slots have too few earlier values to estimate, and the loop pauses and restarts after them | A fallback to neighboring time slots, or to all day types, when a slot has too few values; a follow-up issue |
| The provisional interval's delay is biased low, because the vehicles that finish first are the least delayed, as [KPI engine](kpi_engine.md) section 16.5 explains | None needed: it becomes final at the next update |
| Saved states belong to one SUMO version, network and computer type | Start a new chain after any of these changes; the loop does so when the record cannot be read |
| One intersection, one source | A loop per intersection |
| After a restart the hours before it fill in stretch by stretch, not at once; on a laptop a stretch of a day's busy hours takes about 1.5–2 hours | Keep the loop running, so no restart is needed |

## 9. Tests

**A day in an hour.** `simulation/scripts/tests/run_live_fast.py` runs the loop through a stretch of the RCRC report as fast as it can go: it gives the loop the intervals back to back instead of every 15 minutes, with the loop's clock set to the data time. A whole day, with its peaks, the 03:00 handover and the cleaning up, takes about as long as its updates, around an hour. After every update it prints how long the update took, the disk use of the working and page folders, and the memory used, and it writes them to `simulation/outputs/tests/live_fast/report.csv`, which Git ignores. It checks what a day-long run would show about the loop, but not the parts that depend on real time: waiting for the source, the page's clock, and removing a chain's working folder 24 hours after its last update, a rule that reads the files' real times.

```powershell
python simulation/scripts/tests/run_live_fast.py --first 2026-08-18T02:45 --last 2026-08-19T03:30
```

| Test file | Covers |
| --- | --- |
| `tests/test_live_chain.py` | Chain days, run IDs, the lag, which departures a segment inserts, the chain record, joining FCD, signal states and trip information |
| `tests/test_live_segments.py` | Segment times and command; two chained segments against one run with SUMO: same timesteps, identical up to the reload, same vehicles |
| `tests/test_live_loop.py`, with SUMO | On an invented site 1444 report: the new interval's demand, with the whole-day history, a silent interval with its slips, the plain average after 5 intervals and a long outage still estimated; whole passes: publishing, a restarted loop continuing its chain, starting again when far behind, an outage estimated, paused and restarted, the 03:00 chain |
| `tests/test_live_loop.py`, without SUMO | Demand saved by an update that did not finish is left out; only a folder named `live` is published into; cleaning up deletes only old chain folders; a pause's problems leave `run.json` when it ends; a new run moves in only once it is complete |
| `tests/test_live_backfill.py`, without SUMO | Filling in after a restart: the stretches no run covers, the filler's run IDs and its last interval, the order of the earlier runs, moving a filler's runs into `earlier/` and trimming them, keeping what a stopped filler had published, a file briefly in use on Windows, and the loop starting, freezing, reading and stopping a stand-in filler. Two tests freeze real processes, so they also check that freezing works on Windows |
| `tests/test_live_backfill.py`, with SUMO | A filler fills in the hour before a restart: published, final, listed, and the live run untouched. It takes a few minutes |
| `jaadah/kpi_inputs/kpi_inputs_tests/test_vehicle_passages.py` | A vehicle already inside its zone when a partial FCD starts is left out; anywhere else it is still an error |
| `jaadah/kpi_inputs/kpi_inputs_tests/test_cycle_queues.py` | A cycle that starts before a partial FCD gets no record, rather than a measured 0 |
| `tests/test_kpi_service.py` | In a provisional interval, a vehicle due in the last 60 s that has not entered does not block its approach, while one waiting for minutes does; measurements of the end of a run refuse earlier intervals |

All values in tests are invented; none are copied from the RCRC report.
