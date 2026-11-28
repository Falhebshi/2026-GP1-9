# Synthetic traffic source

Jaadah's main traffic source is the [RCRC traffic feed](rcrc_traffic_feed.md) for the study intersection. The synthetic source is for development and testing: the baseline runner, the live loop and the historical analysis use it only with `--source synthetic`.

It is a standalone service that behaves like an external traffic-data provider. It generates realistic detector-level volumes, stores them, and serves them over HTTP, so the rest of Jaadah can be developed and tested without the RCRC report and through the real ingestion path. It lives outside the simulation package, in `traffic_source/synthetic/`, because it stands for a provider, not for the simulation; a real provider can replace it without changing the simulation layer.

```text
synthetic source  --detector observations-->  traffic ingestion  -->  canonical models  -->  demand transformation  -->  SUMO  -->  KPIs and visualization
```

The source only produces and serves observations. It does not generate SUMO routes, map detectors to SUMO lanes or edges, create simulation demand, calculate KPIs or run SUMO.

## How to run it

From the repository root, with the project environment active and the requirements installed:

```powershell
python -m uvicorn traffic_source.synthetic.server:app --port 8000
```

Add `--reload` to restart on code changes. The interactive API documentation is at `/docs` once the server runs.

Starting the server starts the background producer, which needs the traffic-profile files in `../jaadah-private-data/processed/rcrc_sample/`, next to the repository, as [Traffic profiles](#traffic-profiles) describes. The repository does not contain them.

**Tests.** They use artificial in-memory profiles and temporary SQLite databases, so they need no private files:

```powershell
python -m pytest -v tests/test_synthetic_traffic_generator.py tests/test_synthetic_traffic_storage.py tests/test_synthetic_traffic_producer.py tests/test_synthetic_traffic_server.py
```

They cover deterministic generation; detector generation and variation; database initialization, duplicate prevention and transactions; retrieval-window semantics; the seven-day initial history; recovery of missing intervals; reproducibility across producer restarts; midnight and interval boundaries; timezone normalization; API request validation; detector filtering; that GET requests generate nothing; and clean startup and shutdown of the background producer.

## How it works

| Module | Responsibility |
| --- | --- |
| `config.py` | Timezone, seed, scenario, interval, profile and database paths, and initial history length |
| `generator.py` | Generates detector observations from the traffic profiles |
| `storage.py` | Stores observations in SQLite |
| `producer.py` | Keeps the store up to date |
| `server.py` | Serves the stored observations over HTTP |

**Defaults.** The interval is 15 minutes, timestamps are in `Asia/Riyadh`, the seed is 42 and the scenario is `normal`.

### Generator

The generator creates detector-level observations from traffic patterns derived from the reference data. It models variation over the time of day, differences between day types and between detector streams, variation shared across detectors, persistence between consecutive intervals, and configurable volume scenarios.

It exposes **16 synthetic detector streams** at one site, `9`, with stable detector IDs. They represent directional streams around the study intersection and are defined in the source itself, without SUMO lane, edge or route IDs; mapping a detector to Jaadah movements and to the SUMO network belongs to the [network mapping](network_mapping.md). Each observation is a `SyntheticDetectorObservation` with `site_id`, `detector_id`, `timestamp`, `volume` and `description`.

**Scenarios.** `low`, `normal` and `high` scale the volumes by 0.80, 1.00 and 1.20. They are development settings to exercise the pipeline at different demand levels, not measured Riyadh traffic classes or RCRC scenario definitions.

### Traffic profiles

Generation uses profile files produced by the [RCRC sample analysis](rcrc_sample_analysis.md). They are kept **outside the Git repository**, in the private data folder next to it:

```text
<parent-of-repository>/
├── 2026-GP1-9/
└── jaadah-private-data/
    └── processed/
        └── rcrc_sample/
```

The analysis contract is methodology version 2, in `rcrc_profile_summary.json`. Regenerate all analysis files together before running this source. The loader rejects old versions, missing workday-noise columns, and sample standard deviations without at least two observations.

The reference is one week from a different intersection: 18 reference detectors, 672 intervals each, five Sunday–Thursday workdays, one Friday and one Saturday. It does not measure Jaadah's study intersection. Boundary timestamps can span partial calendar dates under interval-end semantics.

- **Workday noise.** Expected detector-slot means and stochastic `std_volume` come from workdays only. The standard deviation uses the ordinary sample denominator, `ddof=1`, with no additional `5/4` correction. Friday and Saturday reuse this workday noise model as an explicit development assumption.
- **Weekend shapes.** Weekend expected profiles use the workday temporal reference multiplied by smoothed weekend-to-workday slot ratios. A centered five-slot circular mean of 75 minutes wraps within the daily template, and the resulting curve is rescaled to keep its observed weekend mean level. This keeps broad weekend differences without copying one day's spikes as an expected pattern; detailed weekend shapes remain uncertain. `observed_mean_volume` keeps the raw reference; the generator uses the revised expected level and normalized shape from `day_type_time_profile.csv`.
- **Shared variation.** The shared-correlation JSON key is unchanged, but its value is computed from residuals around these expected profiles. The shared daily adjustment is the ratio of total observed to total expected traffic over the same observed slots, not the mean of individual ratios. Adjusted lag-1 persistence uses the same residuals. Full residual matrices and a pooled workday residual-noise summary remain analysis outputs; the generator uses one shared-correlation parameter, not a full matrix.

One-week estimates are development references, not universal parameters.

### Reproducibility

Generation is deterministic. The producer derives a daily seed from the **interval-start traffic-day date**:

```text
base seed + date of (record timestamp − configured interval)
```

The generator resets before the first interval-ending record of that traffic day. With 15-minute intervals, Thursday's sequence runs from Thursday `00:15` through Friday `00:00`: Thursday `23:45` and Friday `00:00` share the same seed and continuous temporal state, and the next reset is before Friday `00:15`. All replay boundaries use `config.interval_minutes`.

The daily seed controls reproducibility. There is no separate random daily traffic-level multiplier, and no daily-level distribution estimated from only five workdays. Identical profiles, settings and seeds give identical values; updated profiles give different values, and stored rows are never rewritten.

For a missing suffix, the producer rebuilds the state from the traffic day's first interval-ending timestamp and returns only the requested missing rows: if only Friday `00:00` is missing, it replays Thursday `00:15` through Friday `00:00` and returns only the midnight batch.

So a detector and timestamp always receive the same value, whether the interval was generated at the first startup, in a later synchronization, or while recovering a gap after a restart.

This reset rule changed generated values relative to the earlier methodology-v2 producer, which reset at calendar midnight. History stored before the change is not rewritten; use newly generated history when validating the revised sequence.

### Time and intervals

Each observation covers 15 minutes, and its timestamp is the **end** of the interval: `08:15` stands for `08:00 <= t < 08:15`. The day type of the expected profile is taken from `timestamp − interval_minutes`, so a Friday `00:00` observation uses Thursday's workday profile.

A request's `start` and `end` describe a physical traffic window, and storage returns `start < observation timestamp <= end`: `start = 08:00` and `end = 09:00` return `08:15`, `08:30`, `08:45` and `09:00`. Both boundaries must be on the interval grid.

Incoming timestamps are converted to Riyadh time, so `2026-10-14T05:00:00+00:00` and `2026-10-14T08:00:00+03:00` are the same request. For development convenience, a timestamp without a timezone is read as Riyadh local time.

### Storage

Observations are stored in SQLite, by default in `data/synthetic_traffic/synthetic_traffic.db`, with `site_id`, `detector_id`, `timestamp`, `volume` and `description`. `site_id + detector_id + timestamp` is the unique key, so an observation is never stored twice.

The database also stores the seed, scenario, interval and timezone it was generated with. When an existing database is opened, the source checks that they match the active configuration, so observations generated under different settings are never mixed.

The database is a generated file and is ignored by Git:

```gitignore
/data/synthetic_traffic/*.db
/data/synthetic_traffic/*.db-*
```

The producer recreates it when the source starts.

### Producer

The producer connects the generator and storage, in a background thread of the API server. At startup it checks the newest stored timestamp:

- **Empty database:** it generates **7 days** of history, ending at the latest completed 15-minute interval.
- **Existing database:** it generates only the missing intervals after the newest stored one, never regenerating stored observations.

It then waits for each 15-minute boundary and stores the newly completed interval.

### API

The API only **retrieves**: a GET request never generates observations. Generation happens in the producer, so clients receive only what the source has already stored, as from a real provider.

**`GET /health`** returns the status and the latest stored timestamp, which is `null` while the store is empty:

```json
{
  "status": "ok",
  "source": "synthetic",
  "latest_available_timestamp": "2026-10-14T08:30:00+03:00"
}
```

**`GET /detectors`** returns the detector catalog, read from the static detector definitions without building the generator:

```json
{
  "site_id": 9,
  "count": 16,
  "detector_ids": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
}
```

**`GET /observations?start=...&end=...`** returns the stored observations of a window. One or more `detector_id` parameters filter the response:

```json
{
  "source": "synthetic",
  "scenario": "normal",
  "seed": 42,
  "interval_minutes": 15,
  "timezone": "Asia/Riyadh",
  "start": "2026-10-14T08:00:00+03:00",
  "end": "2026-10-14T08:30:00+03:00",
  "latest_available_timestamp": "2026-10-14T08:30:00+03:00",
  "observations": [
    {
      "Site ID": 9,
      "detector_id": 1,
      "Date  & Time": "2026-10-14T08:15:00+03:00",
      "volume": 51,
      "description": "SYN-EB-L1-L-STB"
    }
  ]
}
```

The response is shaped like an external source, not like Jaadah's canonical model; [traffic ingestion](traffic_ingestion.md) converts it.

### Private data

The raw RCRC sample, the profiles derived from it, and generated synthetic databases are kept outside Git. The generator reads the derived profiles locally, so the source code and its tests can stay in the repository without publishing restricted data.

## Files

```text
traffic_source/
└── synthetic/
    ├── config.py
    ├── generator.py
    ├── producer.py
    ├── server.py
    └── storage.py

tests/
├── test_synthetic_traffic_generator.py
├── test_synthetic_traffic_storage.py
├── test_synthetic_traffic_producer.py
└── test_synthetic_traffic_server.py
```

## Limitations and open points

- **Not the study intersection.** The profiles come from one week at another intersection, site 1028; the volumes are realistic in shape, not measured at site 1444.
- **Weekend noise and shapes are assumptions.** Fridays and Saturdays reuse the workday noise, and their shapes come from one day each.
- **Timestamps without a timezone are accepted** and read as Riyadh time, which is more permissive than the canonical models.
