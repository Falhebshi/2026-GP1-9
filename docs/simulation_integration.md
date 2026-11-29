# Simulation integration

This part runs the SUMO simulation. `run_baseline.py` takes one analysis period from a traffic source to raw SUMO outputs, through ingestion, demand transformation and demand generation. Underneath it, `run_scenario.py` turns a canonical scenario and its generated demand into a SUMO configuration, and `run_simulation.py` runs that configuration as one bounded SUMO process. The KPI engine and the 3D playback read the raw outputs afterwards.

## How to run it

### A baseline run

Start the RCRC traffic feed in one terminal and run the baseline in another, from the repository root:

```powershell
python -m uvicorn traffic_source.rcrc_replay.server:app --port 8002
python simulation/scripts/run_baseline.py --analysis-start 2026-08-10T08:00+03:00 --analysis-end 2026-08-10T09:00+03:00
```

The RCRC report covers 13 July to 13 October 2026, and the feed releases it on a replay clock 13 weeks behind real time, as [RCRC traffic feed](rcrc_traffic_feed.md#the-replay-clock) describes. The feed needs the private report loaded first. For a window the clock has not reached yet, start the feed with `JAADAH_REPLAY_OFFSET_WEEKS=0`. For the synthetic source, start `python -m uvicorn traffic_source.synthetic.server:app` instead and add `--source synthetic`; it needs the private profile files in `../jaadah-private-data/processed/rcrc_sample/`, as [Synthetic traffic source](synthetic_traffic_source.md) describes.

| Parameter | Meaning |
| --- | --- |
| `--analysis-start`, `--analysis-end` | Required. The analysis period in Riyadh time, `+03:00` |
| `--source` | `rcrc`, the default, for the [RCRC traffic feed](rcrc_traffic_feed.md), or `synthetic` |
| `--source-url` | Default `http://127.0.0.1:8002` for `rcrc` and `http://127.0.0.1:8000` for `synthetic`; 8001 is the network map server |
| `--history-days` | Days before the run window ingested to estimate missing counts. Default 35 for `rcrc` and 0 for `synthetic` |
| `--seed`, `--step-length` | Default 42 and 0.4 s |
| `--run-id` | Default `RUN_BASELINE_<date>T<start>-<end>_S<seed>`, for example `RUN_BASELINE_20260810T0800-0900_S42` |
| `--out` | A fresh output folder; default `simulation/outputs/baseline_runs/<run-id>/` |
| `--mapping`, `--net`, `--sumo-bin` | Default to the study-area mapping, the study-area network and `sumo` |

Exit codes: 0 completed, 1 the SUMO run failed, 2 the run did not start, which includes an existing output folder and an unreachable source.

### The SUMO runner alone

```powershell
python simulation/scripts/run_simulation.py
python simulation/scripts/run_simulation.py --config simulation/configs/tests/stress_test.sumocfg --seed 42 --step-length 0.4 --end-time 600
python simulation/scripts/run_simulation.py --verbose
```

| Parameter | Meaning |
| --- | --- |
| `--config` | An existing `.sumocfg`; default `simulation/configs/tests/smoke_test.sumocfg`. Relative input paths stay relative to that config |
| `--sumo-bin` | Executable name or path; default `sumo` |
| `--end-time` | Absolute simulation end in seconds from the warm-up start; without it, the config's finite positive `time/end` is required |
| `--seed` | Explicit seed; otherwise the config seed, otherwise SUMO's deterministic default 23423 |
| `--step-length` | Simulation step in seconds; otherwise the config step, otherwise SUMO's default 1 s |
| `--verbose` | Prints the active vehicle IDs, speeds and XY positions at each step |
| `--allow-overwrite` | Permits replacing existing output files. Collisions with the config or input files stay forbidden. Off by default |

The smoke config runs to its 300 s deadline even if all vehicles finish sooner. Exit codes: 0 success, 1 failure, 130 interruption during execution.

`simulation/scripts/tests/run_movement_smoke.py` is a separate route-validation utility for all 18 movements. It checks departure, arrival, teleports and deadlines in isolated simulations, and stops each one when it is clear, on purpose. Use `--out` with a fresh folder to keep earlier results.

### Verification

```powershell
python -m pytest tests/test_simulation_runner.py tests/test_movement_smoke.py
python -m pytest tests/test_scenario_execution.py
python -m pytest tests/test_baseline_run.py
```

- The runner tests mock the SUMO process and the TraCI connection.
- `test_scenario_execution.py` covers the adapter's scenario, window, artifact and provenance checks, and that invalid input never launches SUMO.
- `test_baseline_run.py` runs the baseline against an in-process synthetic source with artificial profiles. It checks that the run stops when SUMO cannot be run, when the source is behind or when a detector is missing; that the files of a failed demand check are kept; and that a 15-minute analysis reaches the raw SUMO outputs. That last test is skipped when SUMO is not installed.

These tests check the runner. A live acceptance run should use the study-area network and the existing smoke and stress inputs, with an explicit seed, step and end, and the intended installed TraCI package. Check the reported server and API version and the imported `traci.__file__`, because `SUMO_HOME` or `PYTHONPATH` can select a different client than the project's pinned package. It should cover running through empty periods to the deadline, stopping with vehicles still expected, repeatability with a fixed seed, and keeping the 225 s baseline signal cycle. Check output protection with temporary files, including non-ASCII filenames and environment-variable prefixes and suffixes. End-to-end demand generation and output processing need their own integration tests.

## How it works

### The baseline run

The run window is the analysis period plus 900 s of warm-up and 900 s of clearance: 07:45–09:15 for an 08:00–09:00 analysis, one continuous 5400 s SUMO run. `run_baseline.py` first checks that SUMO can be run, then:

1. with the RCRC source, reads `data_start` and `data_end` from the source's `/health` and stops, naming the report's dates, if the run window is not inside them. With either source, it then reads `latest_available_timestamp` and stops unless it is at or after the end of the run window. Records are labeled by interval end, so 09:15 means 09:00–09:15 is stored. With the RCRC traffic feed, that stop names the replay clock and `JAADAH_REPLAY_OFFSET_WEEKS=0`;
2. ingests the observations of the run window, and stops if any record is rejected;
3. builds `SimulationDemand` for the run window, and stops if any movement or interval cannot be built. With `--history-days`, the days before the window are ingested too, and missing counts are estimated within the gap limit, as [Traffic demand transformation](traffic_demand_transformation.md#missing-detector-imputation) describes. The source's latest available timestamp is passed on, so a silent newest interval counts as missing;
4. creates a historical baseline `Scenario` and a pending `SimulationRun`, then calls `generate_and_execute_scenario()`.

Every stop lists all the problems found. Nothing is written before step 4, so a run that stops early leaves no route file. If step 4 stops before SUMO runs, for example because the generated demand fails its check, the files already written are kept for diagnosis and the message names their folder.

The output folder holds `demand/`, with the route file, manifest and demand records; `run/`, with `scenario.sumocfg`, `tls_states.add.xml`, `raw/fcd.xml`, `raw/tripinfo.xml` and `raw/tls_states.xml`; and `summary.json`. The summary holds the run window, the source timestamp, record counts, demand file paths and fingerprints, the raw outputs, the execution summary, and the `SimulationRun` record after the run: `completed` or `failed`, with `started_at`, `mapping_version`, `demand_sha256` and `route_file_sha256`. The record is saved only in `summary.json`. `started_at` is the start of step 4, so it includes demand generation as well as the SUMO run.

### Scenario execution with generated demand

The `jaadah/sumo_demand/` package owns `build_run_window`, departure planning, route writing, manifests and fingerprints, and `check_generated_demand(..., window=..., seed=...)`; the SUMO runner does not duplicate them. `simulation/scripts/run_scenario.py` connects a canonical scenario and a pending run to demand files already produced by `write_sumo_demand()`:

```python
from simulation.scripts.run_scenario import execute_scenario

result = execute_scenario(
    scenario, simulation_config, pending_run, generated_demand,
    mapping_path="data/processed/road_network/network_mappings.json",
    network_path="data/processed/road_network/jaadah_study_area.net.xml",
    run_dir="simulation/outputs/baseline_run",
)
```

`generated_demand` is the `GeneratedDemand` the writer returns. The adapter accepts baseline scenarios only: an intervention scenario needs a signal-control configuration, which does not exist, and is rejected before execution. The adapter then:

- loads and validates the mapping and network, derives the window, validates the generated folder for that window and run seed, and checks that its files still match the writer's fingerprints;
- rejects network, route and run-configuration paths containing `${...}` or commas, because SUMO could read them as different inputs;
- creates a fresh run folder with a `scenario.sumocfg` holding that network, route file and raw-output settings;
- calls `run_simulation()` once with `RunWindow.duration_s`, `SimulationRun.random_seed` and `SimulationRun.step_length_s`.

Validation errors are raised before SUMO starts; runtime failures stay in the runner's execution summary. The adapter never reuses an existing run folder or edits generated demand files. The manifest's link from vehicle ID to demand ID supplies each vehicle's movement, so vehicle IDs are never parsed to infer movements.

To start from canonical `SimulationDemand` records, call `generate_and_execute_scenario(scenario, simulation_config, pending_run, demands, mapping_path=..., network_path=..., demand_dir=..., run_dir=...)` with one record per demand movement and 15-minute interval across the whole run window. It plans departures, writes the three demand files into a new folder, and passes the returned `GeneratedDemand` to `execute_scenario()`. The result has `generated_demand` and `scenario_execution` entries. To run the same files again, keep the demand folder and its returned artifact reference and call `execute_scenario()` with it. Demand and run folders must be fresh and separate. Generated files stay available if the SUMO run fails.

Second zero is the analysis start minus the warm-up. With 900 s of warm-up, 3600 s of analysis and 900 s of clearance, the adapter passes 5400 s; the durations come from the scenario and the configuration. The result includes `window_epoch`, the analysis boundaries, the configuration and route paths, the execution summary and provenance. Scenario timestamps come from the window epoch, separate from the wall-clock execution timestamps.

The result carries `mapping_version` from the mapping configuration and `demand_sha256` and `route_file_sha256` from `GeneratedDemand`. The canonical `SimulationRun` requires these fields for running and completed records, but neither the adapter nor the runner creates or saves a `SimulationRun`. A baseline and an intervention compared with each other must use the same generated demand and route files.

Use the study-area network and its 225 s baseline signal cycle; the runner adds no lane-change tuning. Do not use `simulation/configs/tests/stress_test_v2.sumocfg` as a baseline for demand generation: it sets a 2 s lane-change duration, as [SUMO network](sumo_network.md) describes. The existing smoke and stress configs are validation assets, not generated demand.

### The SUMO runner

`simulation/scripts/run_simulation.py` starts one SUMO child process, connects to it through TraCI, steps continuously from second zero to a bounded deadline, and closes and reaps its own process. Before launch it calls `sumo_config_validator.py` to validate the execution settings, inspect the referenced files, protect existing outputs, and check for baseline conflicts. It loads the network, routes and baseline signal program from the given configuration without editing them. It does not plan demand or calculate measurements.

**Settings.** Explicit end, seed and step values override the configuration. The runner forces begin 0, deterministic random mode and one TraCI client. Seeds must be integers from 0 to 2147483647. The end and the step must be finite and positive; steps use whole milliseconds, and the end must be an exact multiple of the step. Invalid values fail before SUMO starts instead of overshooting the deadline.

**Preflight.** Two short SUMO inspection commands, `--save-template stdout` and `--save-configuration stdout`, export the option metadata and the effective configuration with the runner's overrides applied; neither runs a simulation. From them the runner finds the configured file options, their aliases and resolved paths, and checks output and log destinations and the `file`, `dest` and `output` declarations in referenced XML before launching. Includes and gzip route and additional files are inspected too. The inspection XML is parsed from bytes so its declared encoding is respected, including UTF-8 filenames on Windows, and diagnostic stderr is decoded as UTF-8 with replacement for invalid bytes. An inspection failure stops startup.

**Output protection.** Existing destinations are rejected unless `--allow-overwrite` is given; collisions with the config or input files are always rejected, including aliases of the same file. `${VARIABLE}` references in filenames, output prefixes and suffixes are expanded before the collision checks, and undefined variables are rejected. Prefix and suffix placement follows SUMO's rules. `TIME` in prefixes and suffixes, `${LOCALTIME}`, `${UTC}`, `${PID}`, and the supported families of generated filenames are checked conservatively against matching existing files. Export directives such as `save-schema` in an execution config are rejected, so the inspection cannot write those files itself.

**Baseline checks.** The runner rejects a nonzero `lanechange.duration`, and an explicit `lcSpeedGain` other than 1 in referenced vehicle-type XML; `lcSpeedGain` is a vehicle-type attribute, not a SUMO command-line option. Default-valued settings and other vehicle attributes stay valid. This is a narrow baseline check, not the demand and route validation of [SUMO demand generation](sumo_demand_generation.md), and it reads files without changing them.

**Running to the deadline.** Empty-network periods do not stop the simulation, vehicles still present at the deadline do not extend it, and there are no restarts at 15-minute boundaries. `completed` means the run reached its deadline and shut down successfully, not that all vehicles finished or that measurements passed validation.

**Python use and result.** Python callers use `run_simulation(config_path=DEFAULT_CONFIG, verbose=False, *, sumo_bin="sumo", end_time_s=None, seed=None, step_length_s=None, shutdown_timeout_s=5.0, allow_overwrite=False)`. It returns a dictionary with `status`, `completed` or `failed`; `final_time_s`; `steps`; `remaining_expected_vehicles`; `error`; `cleanup_errors`; and the observed SUMO and TraCI API versions. The resolved end, seed and step are included after input validation. Simulation time and the remaining-vehicle count are the last successful observations and are null until available; `steps` starts at zero. This is a local execution result, not a canonical `SimulationRun` record.

**Failures.** Missing executables or configs, rejected SUMO input, connection errors, an early process exit, step failures and interruption all produce a failed summary. SUMO's stdout and stderr stay visible for diagnosis. The connection is tried at most 21 times, 0.1 s apart. Ordinary TraCI commands use the library's blocking socket behavior, so this is not a watchdog for a hanging run: use the runner under supervision.

**Cleanup.** Cleanup closes TraCI without its unbounded process wait, then waits up to the shutdown timeout for the owned child. A blocked close is interrupted by killing that child. A child that stays alive is terminated, then killed if needed, with bounded waits. An interruption during the wait after terminating is recorded and still triggers the final kill and reap attempt, whose errors are reported too. Cleanup failures are kept separate from the original error and also mark the run failed. The runner never searches for processes by name or ends an unrelated process.

### Raw outputs

Each fresh run folder holds `raw/fcd.xml`, `raw/tripinfo.xml` and `raw/tls_states.xml` beside `scenario.sumocfg` and `tls_states.add.xml`. All outputs are written with 3 decimals, `--precision 3`.

FCD is written at every simulation step, so its spacing is `SimulationRun.step_length_s`, and there is no separate FCD sampling period: a 0.4 s step gives a sample every 0.4 s, and a 1 s step cannot supply genuine 0.4 s samples. Each row has `id`, `x`, `y`, `angle`, `type`, `speed`, `lane`, `pos`, `odometer` and `signals`:

| Field | Meaning | Used by |
| --- | --- | --- |
| `x`, `y` | WGS84 longitude and latitude, from `--fcd-output.geo true` | 3D playback |
| `angle` | Heading, 0° = north, clockwise | 3D playback |
| `lane`, `pos` | SUMO lane and distance along it | KPI measurements |
| `odometer` | Distance driven since insertion | KPI measurements |
| `speed` | Speed in m/s | KPI measurements |
| `signals` | SUMO signal bitset: indicators and brake lights | 3D playback |

FCD has no `edge` field; the edge is derived from the lane and the network. `raw/fcd.xml` is large: about 1.1 GB for a 5400 s run with 100 vehicles per detector per interval. `simulation/outputs/baseline*/` is ignored by Git.

`tls_states.add.xml` declares one `SaveTLSSwitchStates` event, so SUMO writes a `<tlsState>` line to `raw/tls_states.xml` each time the signal switches, with the time, program, phase and signal state string. A 5400 s run with the 225 s cycle gives about 290 lines.

TripInfo records actual departures, arrivals and departure delays, including vehicles unfinished or still waiting to depart at the deadline. The retained demand manifest supplies planned departures and vehicle identities for reconciliation. Whole-trip waiting time and time loss are not measurement-zone delay records.

`execute_scenario()` returns a `raw_outputs` entry, `fcd`, `tripinfo` and `tls_states`, for each file, with its configured absolute `path`, whether the file `exists`, and whether it is `potentially_partial` because execution failed. Files are kept after a failure. Even a file from a completed run has not yet been parsed or validated as a canonical measurement: output processing reduces these files to canonical states and measurement records, as [KPI measurements](kpi_measurements.md) describes. Zone entry decides which vehicles are measured, so output processing must account for measured vehicles still unfinished at the clearance deadline.

The SUMO runner has no observers or callbacks, no FCD or E2 parsers, no zone geometry, no canonical conversion and no KPI calculations. Real detector points, canonical lane chains, KPI zones and the network boundary are separate things, and their distances and identities do not belong in the runner. Output directives already in a config still apply, subject to preflight.

### Live update loop

`simulation/scripts/run_live.py` keeps the Current Traffic page up to date. Instead of one bounded run, it simulates each new 15-minute interval as one short segment that continues from the SUMO state the previous segment saved, the option A2 chosen in issue #48, and publishes the KPIs and playback of the newest intervals to `frontend/public/data/INT_001/live/`. It uses the same demand transformation, demand writer, demand checks, KPI engine and playback builder as a baseline run. See [Live update loop](live_update_loop.md).

## Files

| File | What it does |
| --- | --- |
| `simulation/scripts/run_baseline.py` | One baseline run from a traffic source to the raw SUMO outputs and `summary.json` |
| `simulation/scripts/run_scenario.py` | `execute_scenario()` and `generate_and_execute_scenario()`: a canonical baseline scenario and its generated demand to a fresh run folder and one SUMO run |
| `simulation/scripts/run_simulation.py` | Runs one SUMO process through TraCI to a bounded deadline and cleans it up |
| `simulation/scripts/sumo_config_validator.py` | The runner's preflight: settings, referenced files, output protection and baseline checks |
| `simulation/scripts/tests/run_movement_smoke.py` | Route validation for all 18 movements in isolated simulations |
| `simulation/configs/tests/` | The smoke and stress configs used to check the runner |

## Limitations and open points

- **Baseline scenarios only.** Intervention execution, the orchestration of baseline and intervention comparisons, and saving `SimulationRun` records anywhere but `summary.json` are not built.
- **No timeout for unattended runs.** A startup or runtime timeout is needed before the backend runs the simulation unattended.
- **Preflight is a check, not a reservation.** Do not run several writers to the same destinations, or change input or config files between inspection and execution. Device-generated filenames that the configuration or XML does not declare need more output-contract work before unattended execution.
- **E2 queue detectors are deferred.** Their geometry, output files and exact contract must be agreed with output processing.
- **The synthetic source's coverage check is partial.** Step 1 shows that the source has reached the end of the window, not that it holds data that far back. On its first start, the synthetic source fills only the 7 days before it, and an older window is reported in step 3 as missing observations.
