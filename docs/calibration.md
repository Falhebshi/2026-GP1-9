# Calibration and validation

Calibration checks that the simulated intersection behaves like the real one. It measures the SUMO simulation the way RCRC measured the road: with a detector at each of the 12 stop-bar positions of site 1444, compared hour by hour with the RCRC counts. The generated demand is built from those same counts, so comparing it with them would always match; the loops instead measure what the simulated vehicles actually do at the stop bar. Validation repeats the comparison on later weeks that played no part in the calibration.

## How to run it

The RCRC report must be loaded into the feed first, as [RCRC traffic feed](rcrc_traffic_feed.md) describes; with no report loaded, the runner stops and runs nothing. The runs need days the demonstration clock has not released yet, so start the feed with offset 0, in its own terminal:

```powershell
$env:JAADAH_REPLAY_OFFSET_WEEKS = "0"
python -m uvicorn traffic_source.rcrc_replay.server:app --port 8002
```

On macOS or Linux: `JAADAH_REPLAY_OFFSET_WEEKS=0 python -m uvicorn traffic_source.rcrc_replay.server:app --port 8002`.

The official runs and their charts:

```powershell
python simulation/scripts/run_calibration.py --days 2026-08-30..2026-09-12 --seeds 42 43 44 45 --label calibration_final
python simulation/scripts/run_calibration.py --days 2026-09-27..2026-10-03 --seeds 42 43 44 45 --label validation_final
python analysis/calibration/calibration_charts.py
```

Without `--seeds`, a run uses seed 42 only; without `--label`, its files are named by date and time, and the charts read `calibration_final` and `validation_final` by default. `--jobs N` runs N SUMO simulations at once.

A tuning run sets driver settings on a copy of the route file:

```powershell
python simulation/scripts/run_calibration.py --days 2026-08-30..2026-09-12 --set tau=1.2 --set sigma=0.4 --seeds 42 43 44 45 --jobs 2
```

Driver settings given with `--set` must be finite and not negative; `tau`, `accel`, `decel` and `speedFactor` must be above 0, and `sigma` at most 1.

The shared-lane sensitivity check, described below:

```powershell
python simulation/scripts/run_calibration.py --days 2026-08-30..2026-09-12 --left-share-shift -0.2 --jobs 11 --label sensitivity_left_minus
python simulation/scripts/run_calibration.py --days 2026-08-30..2026-09-12 --left-share-shift 0.2 --jobs 11 --label sensitivity_left_plus
```

The tests:

```powershell
python -m pytest -q jaadah/calibration tests/test_rcrc_replay_offset.py tests/test_rcrc_replay_source.py tests/test_run_calibration.py tests/test_calibration_charts.py
```

## How it works

### Acceptance criteria

Agreed on 19 Nov 2026 after two team reviews. The values the code uses are in `jaadah/calibration/parameters.py`.

| Item | Rule |
|---|---|
| Measures | Volume and occupancy per detector per 15 minutes, from the 12 stop-bar detectors of RCRC site 1444, against SUMO induction loops at the mapped positions |
| Compared unit | One detector-hour: the sum of four 15-minute counts |
| Eligible | All four observed intervals reported and none imputed, and every seed has all four simulated intervals |
| Days | Only days after the late-August demand increase. The National Day week, 20–26 Sep 2026, is left out, and so is any day with more than 10% of its test-hour intervals without an observed count, counted over all 12 detectors, because their demand would be imputed. The runner applies both, from `EXCLUDED_DAYS` and `MAX_MISSING_DAY_SHARE`, and lists the days it leaves out; the late-August start is applied by choosing the date range |
| Split | Whole weeks, calibration weeks first and validation weeks later, with the same mix of workdays, Fridays and Saturdays: 30 Aug – 12 Sep for calibration and 27 Sep – 3 Oct for validation, 2 + 1 weeks. If runs are fast, 30 Aug – 19 Sep and 27 Sep – 10 Oct, 3 + 2 weeks |
| Hours | The two busiest hours of each day type, workday, Friday and Saturday, with all 12 detectors summed. They are at least 3 hours apart, found on the calibration weeks only, kept fixed for validation, and listed in `TEST_HOUR_STARTS`. Quiet hours are left out because GEH is more lenient at low volumes. A test hour belongs to the calendar day it falls in: Friday 00:00–01:00 is Thursday-night traffic, and Saturday 00:00–01:00 is Friday night |
| Warm-up | Each test-hour run starts 15 minutes before the hour, with its demand loaded, and ends 15 minutes after it, as a baseline run does. Loop periods start at the run start, so they line up with the source's 15-minute intervals |
| Pass, primary | GEH < 5 for at least 85% of eligible detector-hours, checked separately on the calibration and the validation set. This pass rate on all eligible hours is the result. The number of eligible detector-hours is reported, and a set with fewer than 100 is called indicative |
| Within capacity | Reported next to the result. A detector-hour is within capacity when the observed hourly volume of its lane group is at or below that lane group's capacity under the network's signal plan: saturation flow × effective green / cycle, as the KPI engine calculates it. Failing hours over capacity are a signal-plan limitation, not a driver-behavior one: the real controller is actuated and can give an approach more green than the fixed plan. This rule was set before the full results were seen |
| Reported, not pass/fail | Observed against simulated occupancy, 15-minute GEH and errors, and time-series plots. Occupancy is not pass/fail because it depends on the signal plan: the real controller is actuated, while the simulation runs one fixed plan. It is compared as a pattern, when it rises and falls, not as exact values, because a SUMO loop is not the same length as the real detector |
| Seeds | Tuning on seed 42. Acceptance uses, for each detector-hour, the GEH of the mean simulated count over 4 seeds; the pass rate of each seed and the spread between seeds are reported |
| Tuned | SUMO driver parameters `tau`, `sigma`, `minGap`, `accel`, `decel` and `speedFactor`; lane-change parameters only if lane-level counts stay off |
| Not tuned | Demand, which comes from the counts; the signal plan; the slip and bypass share assumptions |
| Stop tuning | When the target is met, or when a round improves the pass share by less than 1 percentage point; what was reached is reported either way |

```text
GEH = sqrt(2 (M - C)^2 / (M + C))     M = simulated, C = observed, vehicles per hour
C = 600, M = 660  ->  GEH = 2.39  (match)
C = 600, M = 780  ->  GEH = 6.85  (no match)
```

The target of GEH < 5 for at least 85% of hourly flows follows the Wisconsin DOT calibration criteria, reproduced as an example in Table 4 of FHWA 2004 and based on UK guidelines. FHWA 2019 uses broader criteria. The combination above is Jaadah's own protocol, not one FHWA prescribes.

- Dowling, R., Skabardonis, A. and Alexiadis, V. (2004). *Traffic Analysis Toolbox Volume III: Guidelines for Applying Traffic Microsimulation Modeling Software.* FHWA-HRT-04-040, FHWA, June 2004.
- Wunderlich, K., Vasudevan, M. and Wang, P. (2019). *TAT Volume III: Guidelines for Applying Traffic Microsimulation Modeling Software, 2019 Update to the 2004 Version.* FHWA-HOP-18-036, FHWA, April 2019.

### The runner

Before building any demand, the runner leaves out the days in `EXCLUDED_DAYS` and every day with more than 10% of its test-hour intervals without an observed count. Each left-out day is listed with its reason in the output and in the summary JSON.

For each test hour and seed, the runner:

1. reads the hour, with its warm-up and clearance, from the RCRC traffic feed and builds the SUMO demand with the same steps as `run_baseline.py`: ingestion, demand transformation, departure planning, the demand writer, and the demand checks. An hour with rejected source records, or whose demand cannot be built, is skipped and listed, never filled in;
2. keeps the generated demand in `../jaadah-private-data/processed/calibration/demand/<mapping_version>_net-<network hash>/` and reuses it on later runs, so tuning only reruns SUMO. The folder name holds the first 12 characters of the network file's SHA-256, so demand built for another mapping version or network is never reused; the runner prints the folder it uses. After a change to the demand code, meaning ingestion, demand transformation, departure planning or the demand writer, delete the stored demand so it is built again. The observations for all test hours, with their 35-day history, are read from the feed once and sliced per hour; the feed returns rows ordered by interval end, so a slice equals a separate request. The seed-independent steps, ingestion, history and demand transformation, are done once per hour; only departure planning and the demand files are per seed;
3. runs SUMO with the induction loops and without FCD output, with the same settings as a baseline run: `--begin 0`, a 0.4 s step, the seed, and `--random false`. Settings given with `--set` go on a copy of the route file; the generated demand is never changed;
4. compares each detector-hour with the observed counts, on the mean of the seeds and once per seed;
5. calculates each lane group's capacity for the hour with the KPI engine, from the hour's movement demand and the signal plan in the network, and compares it with the lane group's observed volume, the sum of its detectors' counts.

It shows each SUMO run as it finishes, then prints the share of eligible detector-hours with GEH below 5, for all hours, which is the result, and within capacity, per approach and, with several seeds, per seed with the spread. A set with fewer than 100 detector-hours is marked indicative. It writes the detail and a summary to `../jaadah-private-data/processed/calibration/results/<label>.csv` and `.json`. The detail has one row per detector-hour, with the observed and simulated count, GEH, occupancy, lane group, the lane group's observed volume and capacity, and whether it is within capacity. These files hold numbers derived from RCRC data, so they stay in the private data folder.

The runner reuses `run_baseline.py`'s constants and building blocks but repeats its short ingestion-to-demand sequence, because `run_baseline.py` runs SUMO in the same function. Choosing which settings to try is done by hand with `--set`.

### Shared-lane sensitivity check

The split of the shared-lane counts on `LANE_W_2` and `LANE_E_2` between their left-turn and through movements is an assumption, because there are no turning counts. To show how much the result depends on it, the runner can shift the left-turn share of both shared lanes, using the demand transformation's `share_adjustments` with the team's agreed values of −0.2 and +0.2, as described under Sensitivity Runs in [Traffic demand transformation](traffic_demand_transformation.md#sensitivity-runs).

- The shift applies to `MOV_W_N` and `MOV_E_S`, listed in `SHARED_LANE_LEFT_MOVEMENTS`; the through movement of each lane receives the rest, so lane and approach totals do not change.
- Shifted demand is kept in its own folder, `demand/<mapping_version>_net-<network hash>/left_share_shift_<shift>/`, and never mixes with the official demand. The runner marks the output as a sensitivity check.
- The values are fixed in advance and every version is reported. The run without a shift stays the official result: choosing the share that scores best would fit the demand to the score that checks it.

### Charts

`analysis/calibration/calibration_charts.py` reads `calibration_final.csv` and `validation_final.csv`, or other files given with `--calibration` and `--validation`, and draws two figures, each with calibration and validation side by side:

- `observed_vs_simulated`: one point per detector-hour, on the mean of the seeds, with the line of perfect agreement and the band where GEH < 5. Within-capacity hours are blue circles and over-capacity hours orange triangles, so the distinction does not rely on color alone;
- `geh_distribution`: the number of detector-hours per GEH bin of 1, stacked by within and over capacity, with the GEH = 5 threshold marked and everything from 15 up in one bar.

Each is written as PNG at 300 dpi and as SVG to `../jaadah-private-data/processed/calibration/figures/`, because the figures show RCRC-derived values. The script needs `matplotlib`, which is in `requirements.txt`.

### Rules and why

- **Loop IDs** are `E1_<site>_<detector>`, for example `E1_1444_144409`. They are SUMO-side IDs; the reader turns them back into source detector IDs, so nothing outside this package sees them.
- **Intervals align with the source.** Every Jaadah run starts on a 15-minute boundary and E1 aggregation starts at simulation second 0, so each 900 s period is one source interval. Intervals are labeled by their end, like source time stamps.
- **Count = `nVehContrib`**, the vehicles whose front passed the loop in the interval.
- **Hourly count = the sum of four 15-minute counts**, because GEH is defined on hourly flows.
- **Missing is never zero.** A detector-hour is compared only if all four observed intervals were reported and every seed has all four simulated intervals. A reported 0 is kept.
- **Seeds are averaged before GEH**: one GEH per detector-hour on the mean simulated count.
- **No comparisons is not a pass**: `pass_share` and `meets_target` return `None`.
- **No RCRC values in the repository.** Tests use invented counts; results and statistics stay in the private data folder.
- **Detector positions** are the modeled lane end minus 1 m, copied from the synthetic placement in [Network mapping](network_mapping.md), not surveyed locations. Calibration results must name this as a limitation.

## Results

Calibration, 30 Aug – 12 Sep 2026, and validation, 27 Sep – 3 Oct 2026, were both run with 4 seeds and SUMO's default driver settings. One round of driver-parameter tuning did not improve the result by the required margin, so the defaults were kept, as the [Tuning round](#tuning-round) describes. The figures stay outside the repository, with the other RCRC-derived numbers, in `../jaadah-private-data/processed/calibration/results/calibration_final.*` and `validation_final.*`.

- **Validation meets the target; calibration falls just short of it.** On all eligible detector-hours, validation reaches the 85% target and calibration misses it by a single detector-hour. Both sets are within sampling uncertainty of the 85% line, and the simulation behaves the same way on the unseen validation week as on the calibration weeks. The sampling uncertainty is the standard error of a proportion, √(p (1 − p) / n), with p the pass rate and n the number of eligible detector-hours.
- **Within capacity, both sets exceed the target.**
- **The seeds agree closely.** The pass rates of the 4 seeds differ by about one percentage point, so 4 seeds are enough.
- **North and South match almost completely; East matches well; West does not.**

The misses have two causes, and neither is driver behavior, so tuning the driver settings would only hide them:

1. **Signal plan.** At its busiest hours, the West approach carries more traffic than the fixed Webster plan's green can serve, so SUMO passes fewer vehicles than were counted. The real controller is actuated and can give that approach more green. This is a limitation of the single fixed plan; issue #70 covers an actuated signal.
2. **Shared-lane split.** Where the plan has capacity, the remaining misses are on the East and West approaches: each approach's total matches, but vehicles are distributed differently across the lanes, in opposite directions on the two approaches, around the shared lanes `LANE_E_2` and `LANE_W_2`. This follows from the proportional split of the shared-lane counts between the left-turn and through movements, which is a demand assumption, because RCRC supplied no turning counts. The split is not tuned, because the same detectors build the demand and check it, so fitting it to the score would be circular. The shared-lane sensitivity check, shifting the left-turn share by −0.2 and +0.2, confirms the split as the cause: North and South do not change, while East and West change by a few percentage points in opposite directions, East matching better with a lower left-turn share and West with a higher one. No single shift suits both approaches, and the official result keeps the current rule. Without turning counts the split stays a documented limitation; replacing the proportional rule with the HCM lane distribution already used by the KPI engine is proposed as future work.

### Tuning round

One round was run on the calibration weeks with 4 seeds, moving one parameter at a time a step down and a step up from SUMO's defaults: `tau` 0.8 and 1.2, default 1.0, and `sigma` 0.3 and 0.7, default 0.5. Each was compared with the official run on the same 4 seeds, as the criteria require at least 4 matched seed pairs for a before-and-after comparison. Result files: `tune_tau0.8`, `tune_tau1.2`, `tune_sigma0.3` and `tune_sigma0.7`, in the same folder.

- **No setting improved the pass rate by 1 percentage point or more**, so tuning stopped under the stop rule and the defaults were kept. The best setting, `sigma` 0.3, passed one more detector-hour than the defaults, which reaches the 85% line but is smaller than the spread between seeds; choosing it would mean picking, after seeing the results, whichever of four settings happened to land on the right side of the line.
- **Raising either parameter lowered the pass rate by several points**, mainly on the West approach at its over-capacity hours: less efficient drivers pass fewer vehicles through a green that is already too short. Lowering either changed little. This confirms that the remaining misses come from the signal plan and the shared-lane split, not from driver behavior.
- **Lane-change parameters were not tried**, although lane-level counts stay off on East and West: the lane errors go in opposite directions on the two approaches, so a single global lane-change setting would improve one approach only by worsening the other.

### Longer split: 3 + 2

The criteria allow a 3 + 2 split if runs are fast, so it was run as a check on the official 2 + 1 result: calibration 30 Aug – 19 Sep and validation 27 Sep – 10 Oct, with the same test hours, the same 4 seeds and SUMO's default driver settings. No day in either range was left out. Result files: `calibration_3plus2` and `validation_3plus2`, in the same folder.

- **The result is the same.** The 3-week calibration set meets the target and the 2-week validation set misses it by a single detector-hour: the mirror image of the 2 + 1 split. Across the four sets, two meet the target and two miss it by one detector-hour each, so the simulation sits at the 85% line, within sampling uncertainty of it, on every set.
- **Within capacity, both sets exceed the target**, as in the 2 + 1 split.
- **The pattern per approach does not change:** North and South match almost completely, East matches well, West does not. Adding weeks moves no approach by more than a few percentage points.
- **The seeds agree closely** again. In the validation set every individual seed reaches 85%, while the acceptance measure, the GEH of the mean over the seeds, falls just below it: averaging the seeds moves a few borderline detector-hours across GEH 5 in either direction.

The official result stays the 2 + 1 split, because it was fixed before the runs; the 3 + 2 split shows that the result does not depend on which weeks were chosen.

### Conclusion

The SUMO simulation is accepted for use by Jaadah's simulation and intervention-evaluation features at site 1444, with SUMO's default driver settings and the Release 1 Webster plan. Validation meets the target, and calibration falls short of it by one detector-hour, which is within sampling uncertainty; the [longer 3 + 2 split](#longer-split-3--2) gives the same result with the two sets reversed. It is accepted with three limitations, which apply to every result the simulation produces:

1. **The West approach at its busiest hours is limited by the signal plan.**
   - *Cause:* the simulation runs one all-day fixed Webster plan, while the real controller is actuated and lengthens the green of whichever approach is busy. At the West approach's busiest hours, the counted traffic exceeds what the fixed plan's green can serve.
   - *Effect:* SUMO passes fewer vehicles than were counted, so delays, queues and level of service on West at those hours are overstated, and the traffic it sends downstream is understated. Results there describe the fixed plan rather than the real intersection. This matters most when an intervention changes the West green: part of any improvement shown is the plan's own shortfall being removed.
   - *Removed by:* actuated signal control, issue #70, or time-of-day plans.
2. **Lane-level results on the East and West approaches rest on an assumption.**
   - *Cause:* each of these approaches has a shared left-and-through lane whose count is split between the two movements in proportion to the neighboring lanes, because RCRC supplied no turning counts.
   - *Effect:* approach totals match the counts, but vehicles are distributed differently across the lanes than in reality, in opposite directions on the two approaches. Results per lane or per lane group on East and West, such as lane queues and the left-turn and through lane groups' volume-to-capacity ratios, are less reliable than approach totals; the shared-lane sensitivity check shows the assumption moves the pass rate by a few percentage points. North and South have no shared lane and are not affected.
   - *Removed by:* turning counts. Issue #82 evaluates replacing the proportional split with the HCM lane distribution the KPI engine already uses: a standard method that would make the split better founded, although still an assumption about how drivers choose lanes.
3. **Delays and queues are simulation outputs, not validated measurements.**
   - *Cause:* calibration compares vehicle counts at the stop-bar detectors only. RCRC supplied no travel times or queue lengths, and occupancy is compared only as a pattern, because it depends on the signal plan and on the loop length.
   - *Effect:* the delay, queue and level-of-service values the KPI engine reports have not been checked against observations. They are consistent with the calibrated counts, but their absolute values carry the simulation's assumptions.
   - *Removed by:* observed travel times or queue lengths.

## Files

| File | What it does |
|---|---|
| `jaadah/calibration/parameters.py` | The values the criteria use: the GEH threshold, the required pass share, the test hours, the excluded days, the tunable attributes, and the shared-lane movements |
| `jaadah/calibration/detectors.py` | Selects the source's detectors at a site from `network_mappings.json` and writes a SUMO additional file with one induction loop, E1, per detector, at the mapped `sumo_lane_id` and `sumo_position_m`, with a 900 s period. A detector without a position is an error, not a skip |
| `jaadah/calibration/e1_output.py` | Reads the loops' output into `DetectorInterval` records: detector, interval end in Riyadh time, vehicle count from `nVehContrib`, and occupancy in percent |
| `jaadah/calibration/geh.py` | Sums four 15-minute counts into an hourly count, compares observed with the mean of the seeds' simulated counts, and computes GEH, the pass share and whether the target is met |
| `jaadah/calibration/peak_hours.py` | The day type of a date and its two test hours, in Riyadh time |
| `jaadah/calibration/vehicle_type.py` | Checks driver settings, only the attributes in `TUNABLE_VEHICLE_ATTRIBUTES`, and writes a copy of a route file with them set on its vehicle type |
| `traffic_source/rcrc_replay/config.py` | `ReplayConfig.from_environment()`, which reads the replay offset from `JAADAH_REPLAY_OFFSET_WEEKS`, as [RCRC traffic feed](rcrc_traffic_feed.md) describes |
| `simulation/scripts/run_calibration.py` | Runs every test hour of a range of days for each seed, scores the simulation, and marks each detector-hour within or over its lane group's capacity using the KPI engine's `backend/analytics/kpi/capacity.py`. The capacity part lives in the script because `jaadah/` must not import from `backend/` |
| `analysis/calibration/calibration_charts.py` | Draws the two charts |

## Limitations and open points

- **No travel times or queue lengths were observed,** so delay and queues are checked only indirectly, through occupancy.
- **Detector positions are modeled, not surveyed.**
- **Source time stamps are assumed to mark interval ends.**
- **The simulation runs a fixed signal plan** where the real one is actuated; issue #70 covers an actuated signal.
- **Slips, the south bypass, the tunnel, ramps and U-turns have no detector,** so they cannot be checked.
- **The results hold for site 1444 only,** the one intersection calibrated.
- **Slip and bypass demand rests on assumed shares,** and the shared-lane split on a proportional rule; issue #82 evaluates the HCM lane distribution instead.

What these mean for every result is in the [Conclusion](#conclusion).
