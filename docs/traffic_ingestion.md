# Traffic ingestion

The ingestion layer retrieves traffic observations from an external traffic source and converts them into Jaadah's canonical `TrafficObservation` model. It is the boundary between source-specific data formats and the rest of Jaadah: downstream components never depend on a provider's field names, response structure or implementation details.

It supports two sources:

- the [RCRC traffic feed](rcrc_traffic_feed.md), Jaadah's main source, which replays RCRC reports for the study intersection, site 1444, as a live feed;
- the [synthetic traffic source](synthetic_traffic_source.md), read over HTTP, for development and testing.

```text
traffic source  --HTTP-->  client  -->  raw source records  -->  source adapter  -->  TrafficObservation  -->  mapping and demand transformation
```

Ingestion does no detector-to-movement mapping, SUMO route mapping, demand generation or simulation. A `TrafficObservation` records what the source supplied; it holds no Jaadah movement IDs, intersection mappings or SUMO edge, lane or route IDs. Those belong to the later mapping and [demand transformation](traffic_demand_transformation.md) stages, so the source's observation stays separate from what Jaadah derives from it.

## How to run it

Ingestion runs inside the simulation scripts, such as `run_baseline.py`; it has no command of its own. The tests:

```powershell
python -m pytest -v tests/test_ingestion_adapter.py tests/test_ingestion_client.py tests/test_ingestion_service.py tests/test_ingestion_integration.py tests/test_rcrc_ingestion.py
```

They cover:

- adapting valid records, deterministic observation IDs, required fields, 15-minute boundaries and vehicle-count validation;
- building HTTP requests, passing on HTTP and connection errors, and checking the response envelope;
- partial rejection of malformed records, records that are not objects, and all-valid batches;
- the RCRC client, the RCRC adapter, and ingestion through the real RCRC traffic feed.

**End-to-end.** `test_ingestion_integration.py` runs the synthetic generator, producer, SQLite storage, FastAPI application, HTTP client, adapter and ingestion service together, with artificial profiles, an isolated test database and the application's in-process test client, so no private files or running server are needed. A request covering two 15-minute intervals across all 16 synthetic detectors must give 32 received, 32 accepted and 0 rejected. The tests cross the Thursday/Friday, Friday/Saturday and Saturday/Sunday midnights: records ending at midnight keep the previous traffic day's level, and the following `00:15` records use the new day type. Adaptation keeps both timestamps, the vehicle counts, and the `SLP` descriptions on detectors 13 and 14 and `BYP` on detectors 15 and 16. Ingesting again returns the same observation IDs without adding rows to the source database. Ingestion does not interpret the description suffixes as movements or SUMO mappings; it keeps the provider's description for later stages.

## How it works

The package has three parts, so HTTP communication, reading a source's format and batch processing stay independent:

| Module | Responsibility |
|---|---|
| `client.py` | Talks to the traffic source over HTTP and checks the response envelope |
| `adapter.py` | Converts one source record into a canonical `TrafficObservation` |
| `service.py` | Fetches a batch, adapts each record, and reports the rejected ones |

### Synthetic source

**Client.** `SyntheticTrafficClient` takes the source's base URL and an optional timeout, 5 s by default:

```python
client = SyntheticTrafficClient(base_url="http://127.0.0.1:8000", timeout_s=5.0)
```

`fetch_observations(start, end)` calls `GET /observations` with `start` and `end` as ISO 8601 datetimes, for example `/observations?start=2026-10-15T20:00:00+03:00&end=2026-10-15T20:30:00+03:00`. `fetch_latest_available_timestamp()` reads how far the source has delivered from `/health`. The response must contain an `observations` list:

```json
{
  "source": "synthetic",
  "observations": [
    {
      "Site ID": 9,
      "detector_id": 1,
      "Date  & Time": "2026-10-15T20:15:00+03:00",
      "volume": 50,
      "description": "SYN-EB-L1-L-STB"
    }
  ]
}
```

The client checks only that the list exists. Checking each record is the adapter's job.

**Adapter.** `adapt_synthetic_record` maps the source's fields to the canonical ones:

| Source field | Canonical field |
|---|---|
| `Site ID` | `site_id` |
| `detector_id` | `detector_id` |
| `Date  & Time` | `interval_end` |
| `volume` | `vehicle_count` |
| `description` | `description` |

`Date  & Time` is the **end** of a 15-minute interval, so the adapter sets the interval start 15 minutes earlier: `2026-10-15T20:15:00+03:00` becomes `interval_start = 20:00` and `interval_end = 20:15`. A timestamp off a 15-minute boundary, such as `20:17`, is rejected.

### RCRC source

RCRC delivers reports as files, so the [RCRC traffic feed](rcrc_traffic_feed.md) replays them: a separate service with the same kind of API as the synthetic source, releasing one 15-minute interval at a time as its clock advances. Jaadah pulls from it exactly as it would from a live RCRC feed, which would replace only the feed; the client, adapter and everything after them stay the same.

```text
private RCRC report (CSV)  -->  RCRC traffic feed  --HTTP /health, /observations-->  RcrcReplayClient  -->  RCRC adapter  -->  IngestionResult
```

**Client.** `RcrcReplayClient` in `backend/ingestion/client.py` has:

- `fetch_observations(start, end)`, which returns an `RcrcBatch`: the rows as RCRC wrote them and the `site_id` of the response, because RCRC rows do not name their site;
- `fetch_latest_available_timestamp()`, which reads `/health`. An interval ending at or before this time that has no rows is **missing data**, not data still to come; the demand transformation uses this to fill the newest interval during an outage, as [Traffic demand transformation](traffic_demand_transformation.md#site-wide-outages) describes;
- `fetch_data_window()`, the start and end of the data the feed holds, which do not move with its clock, so a window outside them will never be delivered;
- `fetch_source_clock()`, the feed's own "now", `replay_time`, which the live loop uses for the page's clock.

A response without an `observations` list or a `site_id`, an HTTP error or a connection failure is raised, never turned into an empty batch.

**Converting a row.** `ingest_rcrc_observations(client, start, end)` in `backend/ingestion/service.py` adapts every row with `adapt_rcrc_record` in `backend/ingestion/adapter.py` and returns the same `IngestionResult` as the synthetic ingestion.

| RCRC field | Canonical field |
|---|---|
| `site_id` of the response | `site_id` |
| `Detector ID : Description` before the colon | `detector_id` |
| `Detector ID : Description` after the colon | `description` |
| `Time Stamp` | `interval_end` |
| `Volume (Vehicles)` | `vehicle_count` |
| `Occupancy (Seconds)` | `occupancy_s` |
| `Occupancy (Percent)` | `occupancy_percent` |

Detector IDs are kept exactly as RCRC sends them, such as `144409`. A `TrafficObservation` records what the source supplied and is never rewritten; Jaadah's own names are the lanes and movements the mapping links each detector to. The RCRC export format is **not** the format of the site 1028 sample that the synthetic source imitates, with `Site ID`, `Date  & Time` and `volume`, so the two sources have separate adapters.

**Time stamps.** RCRC time stamps have no timezone. They are read as Riyadh time, UTC+03:00, and as the **end** of the 15-minute interval, the convention used in the [RCRC sample analysis](rcrc_sample_analysis.md). A `00:00` time stamp therefore closes the previous day's last interval. The report does not state this convention, and the first site 1444 report has a record at both its start, `Jul 13 00:00`, and its end, `Oct 13 00:00`, one interval more than the period holds. **It should be confirmed with RCRC.** If RCRC uses interval starts, only `parse_rcrc_interval_end()` and the interval-start calculation in `adapt_rcrc_record()` change.

**Row validation.** A row is rejected, and reported in `IngestionResult.errors` without stopping the batch, when:

- a field is missing, or the row is not an object;
- the detector value is not `<numeric ID>: <description>`;
- the time stamp does not look like `Jul 13, 2026 00:15:00` or is not on a 15-minute boundary;
- the volume is not a non-negative whole number;
- an occupancy value is present but not a non-negative finite number, the occupied seconds are longer than the interval, or the percentage is above 100.

A row with a valid volume but invalid occupancy is rejected as a whole, because a damaged occupancy value suggests the row itself is damaged. Blank occupancy values are allowed and stored as `None`. A volume of zero is a valid count.

**Detectors.** All 12 site 1444 detectors are stop-bar detectors, `STB`. Their descriptions read `<phase>-<travel direction>-<lane>-<turns>-STB-<ring/phase>`: `P4-EB-L2-TL-STB-RP4`, for example, is phase 4, eastbound, lane 2, left and through. Lanes are numbered from the median, as in Jaadah, which RCRC's numbering of the westbound approach confirms. The report has no detectors on the right-turn slips or the south bypass, as [Network mapping](network_mapping.md#rcrc-site-1444-detectors) describes.

### Occupancy

A loop detector reports, for each interval, how many vehicles passed over it, the volume, and how long a vehicle was over it, the occupancy. An interval is 15 × 60 = 900 seconds, so occupancy is between 0 and 900 seconds, or 0–100 %. The percentage is the seconds divided by 900, rounded.

Occupancy is stored on `TrafficObservation` as an optional field, because the synthetic source has none. The demand transformation does not use it; it uses volume only. It is kept for:

- calibration, by comparing it with occupancy from SUMO detectors placed at the same stop bars;
- recognizing oversaturation, when volume levels off while occupancy keeps rising, so the counts understate demand;
- anomaly detection and detector fault checks.

These are stop-bar detectors, so occupancy also rises with red time and changes with the signal plan. It should be compared within the same timing plan and time of day, and it is not a user-facing KPI.

### Observation IDs

Each accepted record gets a deterministic ID, so ingesting the same observation again gives the same ID:

```text
OBS_<SOURCE>_<SITE>_<DETECTOR>_<INTERVAL_END>
OBS_SYN_9_1_20261015T2015               synthetic source, site 9, detector 1, interval ending 20:15
OBS_RCRC_1444_144409_20260713T0015      RCRC, site 1444, detector 144409, interval ending 00:15
```

A synthetic observation then reads:

```text
observation_id      = OBS_SYN_9_1_20261015T2015
source              = synthetic
site_id             = 9
detector_id         = 1
interval_start      = 2026-10-15T20:00:00+03:00
interval_end        = 2026-10-15T20:15:00+03:00
vehicle_count       = 50
description         = SYN-EB-L1-L-STB
average_speed_kmh   = null
travel_time_s       = null
```

`average_speed_kmh` and `travel_time_s` are `None` because neither source measures them. Ingestion never invents a measurement.

### Validation

The adapter checks what is specific to its source: the record is an object; the required fields exist; the identifiers are not null; the description is not null or empty; the timestamp is valid and on a 15-minute boundary. The canonical `TrafficObservation` checks what holds for every source: identifiers are not empty; timestamps carry a timezone and are in Riyadh time; `interval_end` is later than `interval_start`; `vehicle_count` is a non-negative integer, and a boolean is never read as a count. Keeping the two apart means no adapter repeats Jaadah's own checks.

### Batches, partial rejection and errors

`ingest_synthetic_observations` and `ingest_rcrc_observations` fetch a batch, adapt each record on its own, and return an `IngestionResult` with the accepted `observations` and the `errors`, plus `received_count`, `accepted_count` and `rejected_count`.

**One bad record does not discard the batch.** If a source returns three records and the second has an invalid count, the result is 3 received, 2 accepted and 1 rejected: the two valid observations are kept and the invalid one is reported. Each rejected record gives an `IngestionError` with, where available, its record number in the batch, the error message, and the source's site ID, detector ID and timestamp. For a record that is not even an object, those identifying fields are `None`, so a malformed record can be reported without having to match the expected structure.

**A failed source fails the ingestion.** A record failure, such as a negative count, a missing field, an invalid timestamp or a blank description, rejects that record and the rest continue. A source failure, such as a connection failure, an HTTP server error or an invalid response envelope, stops the ingestion and passes the error on. An outage is therefore never read as a valid period with zero traffic.

### Missing data

| Case | Handling | Marked as |
|---|---|---|
| Invalid row | Rejected at ingestion and reported | `IngestionError` |
| One detector silent while others report | Estimated from neighboring detectors, or from its time-slot average scaled by the hour before | `imputed_detectors` |
| Whole site silent, for up to 5 intervals | Estimated from time-slot averages scaled by the hour before, including shared lanes | `imputed_detectors` |
| Silent for longer | Left missing and reported, so a baseline or historical run does not start; the [live update loop](live_update_loop.md) keeps estimating with the plain time-slot average | Demand transformation error |
| Movement with no detector, the slips and bypass | Ratio of the counted movements on the same approach | `share_estimate` |

The 5-interval limit was chosen by evaluation on the site 1444 report, with `analysis/rcrc_site_1444/gap_limit_evaluation.py`. Every estimated value is labeled, and the KPI engine reports results that use one as `modelled_assumption`.

## Files

```text
backend/ingestion/
├── __init__.py
├── adapter.py
├── client.py
└── service.py

tests/
├── test_ingestion_adapter.py
├── test_ingestion_client.py
├── test_ingestion_service.py
├── test_ingestion_integration.py
└── test_rcrc_ingestion.py          RCRC client, adapter, and the RCRC traffic feed through ingestion
```

HTTP uses `httpx2`. Ingestion is synchronous, which is enough for batches of a few intervals rather than high-frequency concurrent polling.

## Limitations and open points

- **The RCRC time-stamp convention is unconfirmed.** Time stamps are read as interval ends, as above.
- **New sources need their own adapter.** Each provider gets a client and an adapter that end in `TrafficObservation`, so the rest of Jaadah keeps consuming canonical structures.
