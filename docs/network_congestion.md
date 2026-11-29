# Network congestion map

Network Traffic Overview colors every main road in Riyadh every 15 minutes. Traffic is counted at one intersection only, RCRC site 1444, so the colors on those roads are **modeled, not measured**. The page says so in its notice.

The code is in `jaadah/network_congestion/`. Each module's docstring explains its method; this page is the overview.

## How to run it

The [launcher](launcher.md) starts the map server together with everything it needs: `python -m backend.start`. To run the services one by one for debugging, start each from the repository root in its own terminal:

```powershell
python -m uvicorn traffic_source.rcrc_replay.server:app --port 8002   # RCRC traffic feed
python -m uvicorn backend.accounts.server:app --port 8003            # accounts, for logging in
python -m uvicorn jaadah.network_congestion.server:app --port 8001   # network map
cd frontend; npm run dev                                             # website, port 5173
```

The [RCRC traffic feed](rcrc_traffic_feed.md) and the [accounts server](accounts.md) have their own documents. The map server needs the RCRC traffic feed running. On its first start it fills the last 7 days; after that it adds each completed 15 minutes. With `JAADAH_NETWORK_SOURCE=synthetic`, it uses the older synthetic speeds instead.
Both sources need the private data: the synthetic one reads the RCRC sample in `jaadah-private-data/`. Without it, the map server can't start, and the page shows the basemap without road colors.

The speeds are stored in `data/network_congestion/network_speeds.db`, which is not in Git. If the server says the database was built from other inputs, delete the file and start the server again.

### Rebuilding the data

The committed files in `data/processed/network/` are enough to run the map. To rebuild them, download the OpenStreetMap and WorldPop inputs into `data/raw/network/`, as the docstrings of `segments.py` and `demand.py` describe, then run:

```powershell
python -m jaadah.network_congestion.segments
python -m jaadah.network_congestion.demand
python -m jaadah.network_congestion.zones
python -m jaadah.network_congestion.trips
python -m jaadah.network_congestion.assignment --date 2026-09-16
python -m jaadah.network_congestion.assignment --date 2026-09-18 --out data/processed/network/assigned_flows_friday.json --hourly-vc data/processed/network/segment_hourly_vc_friday.json
```

The assignment takes several minutes per hour. Delete `network_speeds.db` afterwards, since its speeds came from the old files. The sources and licenses of each file are in `data/processed/network/README.md`.

### Validation and tests

`python -m jaadah.network_congestion.validation` checks the map's pattern against the site 1444 counts on later weeks. It prints summary numbers only and writes nothing.

```powershell
python -m pytest jaadah/network_congestion/network_congestion_tests
```

## How it works

### What decides the color

Three inputs each decide one thing:

| Input | Decides | Where |
| --- | --- | --- |
| Trip model, from open data | Which roads are busier than others, hour by hour | `zones.py`, `trips.py`, `timing.py`, `assignment.py` → `segment_hourly_vc.json` for Sunday–Thursday and `segment_hourly_vc_friday.json` for Friday and Saturday |
| TomTom Traffic Index | How congested the city is in each 15 minutes of a typical week | `TOMTOM_TRAVEL_TIME_10KM_S` in `parameters.py`, used in `observed.py` |
| Counts at site 1444 | Whether today is busier or quieter than usual: the day factor | `observed.day_factors`, limited by `DAY_FACTOR_LIMITS` |

Each 15 minutes:

1. The city level is TomTom's 10 km drive time over the time the same drive takes on our roads at free-flow speed, times the day factor.
2. Each segment's v/c follows how its road ranks in the trip model at that hour, around that level, with the spread set by `NETWORK_SPREAD`. The level is chosen so the network as a whole matches step 1.
3. The BPR function turns v/c into speed as a share of free flow, and the HCM speed bands give the color: above 67% green, above 40% orange, 40% or less red.

The timeline bar of each 15 minutes is the speed of the slowest 20% of the road length, `TIMELINE_SLOWEST_SHARE` in `parameters.py`.

### The trip model in short

- **Zones,** in `zones.py`: squares of about 2 km with their WorldPop population and what they attract. Attraction comes from OpenStreetMap places and the major centers in `activity_centres.csv`, turned into trips with ITE rates.
- **Trips,** in `trips.py`: a gravity model sends trips from homes to activities for each purpose; the mean trip lengths come from published values.
- **Times,** in `timing.py`: when each purpose travels, by kind of day, with school terms, holidays and Riyadh Season.
- **Roads,** in `assignment.py`: each hour's trips are put on the main roads in four rounds, with travel times following BPR between rounds.

### Basemap

The basemap is OpenFreeMap: `positron` in light mode and `dark` in night mode, set in `NetworkMap.jsx`. When the mode changes, `setStyle` swaps the basemap and keeps our sources and layers, placed above the basemap's roads and below its names.

## Files

| File | What it does |
| --- | --- |
| `segments.py` | Cuts the OpenStreetMap main roads into one-direction segments |
| `demand.py` | Scores how much traffic each segment is likely to carry, by weighted network centrality; the ranking used when the trip model's files are missing |
| `zones.py`, `trips.py`, `timing.py`, `assignment.py`, `employment.py` | The trip model: zones, trips, times, assignment to the roads, and company buses |
| `observed.py` | The speeds from the TomTom level, the trip model's ranking and the site 1444 day factor |
| `synthetic.py` | The older synthetic speeds, used with `JAADAH_NETWORK_SOURCE=synthetic` |
| `producer.py`, `storage.py`, `server.py` | Keep the speeds up to date every 15 minutes, store them in SQLite, and serve them to the page on port 8001 |
| `validation.py` | Checks the map's pattern against the site 1444 counts |
| `parameters.py` | Every constant the model uses, with its source |
| `login_roads.py` | Draws the main roads around the study intersection for the Login page, `frontend/src/assets/login-roads.svg`. The colors rank each segment's share of city traffic from `segment_demand.json`, not stored speeds, so the picture holds no RCRC data |

## Limitations and open points

- **Modeled, not measured.** Only site 1444 is counted. The city level is scaled to TomTom, so agreeing with TomTom proves nothing; the only independent check is the validation script.
- **Two fixed days.** The road ranking comes from one Wednesday, 16 Sep 2026, for Sunday–Thursday, and one Friday, 18 Sep 2026, for Friday and Saturday. Other days differ only through TomTom's day-of-week pattern and the day factor.
- **Not an equilibrium assignment.** Trips are loaded in four rounds, `ASSIGNMENT_ROUNDS`, not iterated until no driver can find a faster route.
- **The model's evening is lighter than TomTom's.** Commuting and school alone don't make the evening the busiest period; the TomTom level corrects the overall level, not each road.
- **Roads with no model data.** About 700 segments, about 5% of the road length and a few more on Fridays and Saturdays, are on roads the trip model sends no trips along. They get no speed, are drawn in gray as "No data", and are left out of the city level and the timeline.
- **Display smoothing.** Ramps and pieces under 200 m are drawn between the speeds of the roads at their two ends, in `frontend/src/services/segmentNeighbours.js`. The stored speeds and the timeline are not changed.
- **One day factor for the whole city,** from one intersection, limited to 0.8–1.25 so it can't turn the city green or red.
