# 3D intersection view

Current Traffic shows the study intersection in 3D: the roads, the underpass, the buildings around it, the signal heads, and the vehicles of a simulation run moving with the signal indications. The view is drawn in the browser with deck.gl from files in `frontend/public/data/INT_001/`, which scripts in `simulation/scene_3d/` build from the SUMO network, map data and one simulation run. The view is for display only: no KPI is calculated from its files.

## How to run it

From the repository root, in PowerShell:

```powershell
python simulation/scene_3d/build_all.py
python simulation/scene_3d/build_playback.py simulation/outputs/baseline_runs/<run id>
python -m backend.analytics.service simulation/outputs/baseline_runs/<run id>
```

The first command builds the roads, buildings and signal heads, the second the vehicles and signal indications of one run, and the third that run's KPI results. The committed files already hold a sample run, so the view works right after cloning.

## More detail

The [3D scene guide](../simulation/scene_3d/README.md) covers the rest: the inputs, every file each script writes, the build order, how the live update loop writes its files, the committed sample run, and the view's limitations.

## Files

| File | Contents |
| --- | --- |
| `simulation/scene_3d/` | The scripts that build the view's files, and the guide |
| `frontend/src/components/TrafficScene3D.jsx` | The view |
| `frontend/src/simulation_3d/` | Its layers: roads, buildings, signals, vehicles |
| `tests/test_scene_3d_scripts.py`, `tests/test_build_playback_files.py`, `tests/test_playback.py`, `tests/test_frontend_data_ids.py` | Tests of the scripts, the playback files and the IDs the frontend files use |
