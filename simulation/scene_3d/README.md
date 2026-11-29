# Frontend data for the 3D intersection view

These scripts build the files the 3D intersection view reads from
`frontend/public/data/INT_001/`. Everything is generated from data in the repository and from a
simulation run, so the view can be rebuilt whenever the network or the run changes.

## How to run it

From the repository root, in PowerShell:

```powershell
python -m pip install -r requirements.txt
python simulation/scene_3d/build_all.py
python simulation/scene_3d/build_playback.py simulation/outputs/baseline_runs/<run id>
python -m backend.analytics.service simulation/outputs/baseline_runs/<run id>
```

`build_all.py` builds the roads, buildings, background and signal heads. `build_playback.py` turns
one simulation run into the vehicles and signal indications, and `backend.analytics.service`
calculates that run's KPI results and writes them next to the playback files.

Two scripts make made-up data for checking the view without real demand:

```powershell
python simulation/scene_3d/build_test_run.py
python simulation/scene_3d/build_test_kpis.py
```

Both write into `frontend/public/data/INT_001/baseline/` and replace the committed baseline run
there, so restore it with `git restore frontend/public/data/INT_001/baseline` afterwards.

Each script can also be run on its own; its usage is at the top of the file.

## How it works

### Playback from a run

For a baseline run made with `simulation/scripts/run_baseline.py`, `build_playback.py` only needs
the run folder. It reads `demand/`, which holds the manifest and demand files, `run/raw/fcd.xml`,
`run/raw/tls_states.xml` and `summary.json`, which gives the run ID, its times and whether it
completed. The runner writes the FCD with geo positions and signals, and the signal states with
`SaveTLSSwitchStates`.

Another run folder, such as the one `build_test_run.py` makes, holds the same four files in one
place, and the run is described with options: `--run-id`, `--run-start`, the real time of SUMO
second 0, which is the analysis start minus the warm-up, `--duration-s`, and `--warm-up-s` and
`--clearance-s`, which default to 900. All are whole 15-minute intervals. `--scenario` names the
output folder and defaults to `baseline`.

The vehicle records and signal changes are produced by `backend/outputs/vehicles.py` and
`backend/outputs/signals.py` and are checked against the `VehicleState` and
`MovementSignalState` models. `build_playback.py` adds the underpass depth for display and stops
if the movements of one approach ever show different indications, because the view colors a
whole approach with one indication.

`tunnel.py` is shared by several scripts: SUMO's network is flat, so it gives every point on the
roads through the underpass its depth below street level.

### Build order

`build_all.py` runs the scripts in this order:

1. `extract_buildings.py`, then `merge_buildings.py`
2. `build_network_layers.py`
3. `build_underpass.py`, which needs the road surface from step 2
4. `build_network_layers.py` again, so the edge lines stay off the underpass ramps
5. `build_streetscape.py`, `build_signal_heads.py`, `build_approaches.py`, `build_context.py`, `build_surface_detail.py`

### The live update loop

The live update loop, `simulation/scripts/run_live.py`, writes the same files into `live/` as each
interval arrives. It builds only the newest intervals' vehicle files with
`build_interval_payloads()`, from the last 45 minutes of FCD. When a new run starts, the run before
it moves to `live/previous/`, and the run that was in `previous/` moves to
`live/earlier/<run ID>/`, listed in `live/earlier/index.json`. Each stays until its intervals are
24 hours old, so the page can show the last 24 hours across restarts. Its `run.json` also has
`source: "live"`, `status: "running"` and a `live` part with the loop's state, the newest
interval, the provisional interval and the intervals without detector data; see
[Live update loop](../../docs/live_update_loop.md), section 5.

### The committed baseline run

The committed `baseline/` files are one baseline run from the synthetic traffic source,
`RUN_BASELINE_20261118T0800-0900_S42`: Wednesday 18 November 2026, 08:00 to 09:00, seed 42, on the
current network with the Webster signal plan. They were built with `run_baseline.py --source
synthetic`, then `build_playback.py` and `python -m backend.analytics.service` on its run folder,
so `run.json`, the vehicle files, `signals.json` and the KPI files all describe the same run. They
are committed so the page works right after cloning; runs from the RCRC traffic feed stay in
`jaadah-private-data`. Current Traffic shows them as a sample run whenever there is no live run.

## Files

### Inputs

| File | What it is |
|---|---|
| `data/processed/road_network/jaadah_study_area.net.xml` | The SUMO network |
| `data/processed/road_network/network_mappings.json` | The network mappings: movements, approaches, signal links |
| `data/raw/road_network/jaadah_study_area.osm` | OpenStreetMap extract of the study area |
| `data/raw/buildings/overture_buildings.geojson` | Building footprints from Overture Maps, which add the Microsoft footprints OSM lacks |
| `data/raw/buildings/landmarks_traced.geojson` | 8 landmark outlines traced by the team from Esri World Imagery |
| a run folder | SUMO outputs and the demand files of one run, for `build_playback.py` only |

### Network files

Written to `frontend/public/data/INT_001/network/` by `build_all.py`.

| File | Built by | Contents |
|---|---|---|
| `road_surface.geojson` | `build_network_layers.py` | Lane and junction surfaces, with height, negative in the underpass |
| `road_markings.geojson` | `build_network_layers.py` | Lane dividers, edge lines and stop lines |
| `turn_arrows.geojson` | `build_network_layers.py` | Painted turn arrows before the stop lines |
| `flow_arrows.geojson` | `build_network_layers.py` | Direction chevrons along the roads |
| `underpass.geojson` | `build_underpass.py` | Open ramps, walls and roof of the Prince Turki Rd underpass |
| `streetscape.geojson` | `build_streetscape.py` | Curbs, sidewalks and medians |
| `context.geojson` | `build_context.py` | Parking, green areas, land use and side streets around the roads |
| `buildings.geojson` | `extract_buildings.py`, `merge_buildings.py` | Building footprints with heights |
| `surface_detail.geojson` | `build_surface_detail.py` | Lane center lines and paved aprons around buildings |
| `signal_heads.json` | `build_signal_heads.py` | The signal heads of every approach, one per lane at the stop line, and the approach's movements |
| `approaches.json` | `build_approaches.py` | The approaches with their road and the movements that have KPIs, with type and control, for the approach chips and details |

`frontend/public/data/INT_001/signal_program.json`, the signal plan shown on the Location card, is
written by `python -m backend.outputs.signal_program`.

### Run files

Written to `frontend/public/data/INT_001/<scenario>/`.

| File | Built by | Contents |
|---|---|---|
| `run.json` | `build_playback.py` | The run: ID, real start time, length, analysis period and its 15-minute vehicle files |
| `vehicles_HHMM.json` | `build_playback.py` | The vehicles of one 15-minute interval, named by the interval end: `vehicles_0815.json` holds 08:00–08:15. A sample on a boundary is in both files |
| `signals.json` | `build_playback.py` | The indication, green, yellow or red, of every signal-controlled movement each time one changes |
| `kpis.json` | `backend.analytics.service` | The KPI results the page shows, as `KpiResult` records, for every 15-minute analysis interval at intersection, approach and movement level |
| `kpis_all.json` | `backend.analytics.service` | Every KPI result of the run |

## Limitations and open points

- SUMO IDs in the frontend: the traffic files, `run.json`, the vehicle files, `signals.json`,
  `kpis.json` and `approaches.json`, use only Jaadah IDs. The road drawing, `network/*.geojson` and
  `signal_heads.json`, is the agreed exception: its drawn lanes and roads are tagged with their SUMO
  lane and edge IDs, `edge`, `id`, `lane` and `lane_id`, so the view can connect lanes, arrows and
  signal heads. It is display-only and carries no traffic data. `tests/test_frontend_data_ids.py`
  checks both.
- The scene data is for display only. No KPI is calculated from it.
- Building heights: OSM rarely has them in Riyadh, so most heights are estimated, as described in
  `extract_buildings.py`. Each building records whether its height is from OSM or estimated.
- One OSM footprint is left out on purpose, through `EXCLUDED_OSM_IDS` in `merge_buildings.py`: it
  duplicated the traced CST podium.
- Test files are marked `"is_test": true`, in `run.json` from `build_test_run.py` and in
  `kpis.json` from `build_test_kpis.py`. While they are, Current Traffic says that it shows test
  data. The committed baseline run has no mark. The test KPI values are made up and are not
  calculated from the test run.
- A failed run writes only `run.json`, with status `failed` and its reason. The vehicle and signal
  files of an earlier run may stay in the folder; the view ignores them, because `run.json` lists
  none.
- No detector counts the tunnel movements, `MOV_N_S_TUNNEL`, `MOV_S_N_TUNNEL` and
  `MOV_TUNNEL_ONRAMP`, so the detector demand leaves the underpass empty, as in the committed
  baseline run. A test run from `build_test_run.py` gives them the same made-up demand as every
  other movement, for display only.
- The view shows only the analysis period, `analysis_start_s` to `analysis_end_s` in `run.json`,
  never the warm-up, when the network is still filling up, or the clearance. The warm-up and
  clearance vehicles stay in the files.
- SUMO changes lanes in one step, as the KPIs need. The view spreads each lane change over 2 s
  on screen, with `smoothLaneChanges` in `frontend/src/simulation_3d/vehicles.js`; the files keep
  SUMO's positions.
- Map data: OpenStreetMap contributors, ODbL; Overture Maps Foundation, ODbL; Esri World
  Imagery for the traced landmarks.
