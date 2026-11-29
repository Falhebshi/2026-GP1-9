# KPI engine

## Overview

The KPI engine calculates Jaadah's traffic performance indicators for the case-study intersection of Prince Turki Al-Awwal Road and Imam Saud Road: control delay, level of service, volume-to-capacity ratio, capacity, saturation flow, queue length, queue duration, queue storage ratio and throughput.

It works on the canonical models described in [Data models](data_models.md): its inputs are standardized simulation outputs and network models, and its outputs are `KpiResult` and `KpiComparison` records.

Three rules shape the engine:

> **1. Pure calculation.** Every engine function takes canonical models and numbers as input and returns numbers or `KpiResult` records. The engine does not read files, run SUMO or access the database; the simulation pipeline prepares its inputs and the backend stores and serves its outputs. Every function can therefore be tested with values worked out by hand.

> **2. One place for every constant.** Values taken from the Highway Capacity Manual (HCM) 7th edition or chosen for Jaadah are defined once, in `parameters.py`. No other file writes these numbers directly.

> **3. Missing values are never zero.** When a KPI cannot be calculated, its result has status `unavailable` or `not_applicable` and a reason, never a value of 0. A value that is known to be too low, such as a queue longer than the stretch measured, is not reported as a minimum: it is `unavailable`, with the reason. Every result is therefore either valid or `unavailable`.

## Package structure

The engine is implemented under:

```text
backend/
├── __init__.py
└── analytics/
    ├── __init__.py
    ├── service.py          the KPIs of one finished run, written to kpis.json (section 16)
    ├── history.py          the stored days of the historical analysis (section 17)
    ├── trends.py           KPI values over many stored days (section 17)
    ├── trends_page.py      the data files of Traffic Patterns & Trends (section 17)
    └── kpi/
        ├── __init__.py
        ├── parameters.py   constants and the level-of-service function
        ├── intervals.py    the 15-minute analysis intervals
        ├── throughput.py   vehicles served per movement
        ├── queue.py        queue length and queue storage ratio per lane and approach
        ├── delay.py        control delay and queue duration per movement
        ├── lane_groups.py  HCM lane groups derived from the approach lanes
        ├── capacity.py     HCM saturation flow, capacity, v/c and critical v/c
        ├── hcm_delay.py    HCM control delay and level of service
        ├── rollup.py       approach and intersection values
        ├── comparison.py   combining runs and comparing scenarios
        └── kpi_tests/
            ├── __init__.py
            ├── test_parameters.py
            ├── test_intervals.py
            ├── test_throughput.py
            ├── test_queue.py
            ├── test_delay.py
            ├── test_lane_groups.py
            ├── test_capacity.py
            ├── test_hcm_delay.py
            ├── test_rollup.py
            ├── test_comparison.py
            └── test_study_area_inputs.py
```

Each engine file's tests are kept with the engine, in `backend/analytics/kpi/kpi_tests/`. `service.py` sits outside the engine because it reads and writes files; its tests are in `tests/test_kpi_service.py`. The historical analysis, `history.py`, `trends.py`, `trends_page.py` and the day runner `simulation/scripts/run_history.py`, is tested in `tests/test_history.py`, `tests/test_trends.py`, `tests/test_trends_page.py` and `tests/test_run_history.py`. `test_study_area_inputs.py` runs the engine on the study area's real network inputs and signal program, prepared by `jaadah/kpi_inputs/` as [KPI measurements](kpi_measurements.md) describes.

## 1. Scope of the analysis

### 1.1 Analysis intervals

KPIs are calculated per **15-minute interval**, the HCM analysis period.

Each simulation run has three parts, each occurring once: a **warm-up** at the start, while the network fills with vehicles; the **analysis period**; and a **clearance** at the end, which lets vehicles already in the network finish their passage. The 15-minute intervals lie back to back inside the analysis period; nothing is reported for the warm-up or the clearance (see section 4).

```text
| warm-up |  08:00–08:15 | 08:15–08:30 | 08:30–08:45 | 08:45–09:00 | clearance |
          |<------------------ analysis period ------------------>|
```

### 1.2 Movements analyzed

The analysis covers the movements at the case-study intersection's stop lines that have `MovementAttributes`: East through and left, West through and left, North left and South left (`MOV_S_W`), plus the right-turn slip roads South→East, West→South and North→West. `MOV_S_W` is classified as a protected left turn: vehicles make a gentle left, although SUMO labels the connection straight (`dir="s"`) because of the skewed geometry (section 13.3).

Right-turn slip roads are unsignalized. They receive simulation delay, queue length, queue duration, queue storage ratio and throughput. Level of service, volume-to-capacity ratio and capacity are reported as `not_applicable`, because these are signalized-intersection measures.

### 1.3 Measurement zones

Each approach has its own measurement zone, measured from the stop line:

| Approach | Upstream | Downstream | Speed limit |
| --- | --- | --- | --- |
| East | 0–388 m | ≈155 m | 90 km/h |
| West | 0–450 m | ≈105 m | 70 km/h |
| North | 0–500 m | ≈65 m | 50 km/h |
| South | 0–500 m | ≈65 m | 50 km/h |

The zones replace an earlier fixed 250 m; why each distance was chosen is in [KPI measurements](kpi_measurements.md), section 1.

Delay is measured per vehicle over the whole zone. Per-lane queues are measured over each lane's own section, its lane chain, and the full queue of an approach over the whole upstream zone (section 13.1).

Lane numbers in Jaadah count from the median (`ApproachLane.lane_index` 1 is the lane next to the median). Field references that count from the curb are converted before use.

## 2. Reporting rules

### 2.1 Shared lanes

Some KPIs are measured per vehicle and split cleanly by movement: simulation delay, simulation-based level of service, queue duration and throughput. Others are measured per lane, as queue length and queue storage ratio are, or per lane group, as HCM saturation flow, capacity, volume-to-capacity ratio, HCM delay and level of service are, and cannot be divided between the movements of a shared lane.

These lane and lane-group KPIs are reported on the lane or lane group where they were measured. Each movement that uses a shared lane also shows that value, marked with `measured_on_lane_id` or `measured_on_lane_group_id`; the dashboard displays it with a "Shared lane" tag.

### 2.2 Lane groups

Lane groups follow HCM 7th edition (Chapter 19, page 19-43): adjacent lanes serving the same movements form one group, and a shared lane is always its own group. Lane groups are derived from the `ApproachLane` records each time they are needed, rather than stored, and receive stable identifiers such as `APP_E_L`, `APP_E_LT` and `APP_E_T` (section 8.2).

### 2.3 Queue duration

Queue duration is measured per vehicle as the time it stood still inside the zone, `VehicleDelayRecord.halted_time_s`, so it is reported per movement like delay.

### 2.4 Roll-up

Results are combined from lane and movement level up to approach and intersection level: delays are averaged, counts and capacities are added, and volume-to-capacity ratios, queue lengths and storage ratios take the worst value. An approach's queue length is its full queue over the whole zone (section 13.1). The full rules are in section 11.

## 3. Parameters and level of service

Implemented in `backend/analytics/kpi/parameters.py`.

### 3.1 Base saturation flow

The base saturation flow s₀ is **1,900 passenger cars per hour per lane**.

This is the HCM 7th edition value (Exhibit 19-11) for metropolitan areas with a population of 250,000 or more; 1,750 pc/h/ln applies to smaller areas. Riyadh is far above this limit. It is the starting point of the HCM saturation-flow calculation (s = s₀ × N × adjustment factors) and can later be compared with the saturation flow measured in SUMO on single-movement lanes.

### 3.2 Level-of-service thresholds

Level of service is assigned from control delay in seconds per vehicle, using the HCM 7th edition thresholds for signalized intersections (Exhibit 19-8):

| LOS | Control delay (s/veh) |
| --- | --- |
| A | ≤ 10 |
| B | > 10 and ≤ 20 |
| C | > 20 and ≤ 35 |
| D | > 35 and ≤ 55 |
| E | > 55 and ≤ 80 |
| F | > 80 |

A delay exactly on a threshold receives the better grade: 10.0 s/veh, for example, is LOS A.

### 3.3 Volume-to-capacity override

When a lane group's volume-to-capacity ratio is greater than 1.0, its level of service is F regardless of its delay, because demand exceeds what the lane group can serve.

The override applies only at **lane-group and movement level**. Approach and intersection level of service are determined by control delay alone, as defined in the note to Exhibit 19-8 of the HCM 7th edition: "for approach-based and intersectionwide assessments, LOS is defined solely by control delay".

## 4. Analysis intervals

Implemented in `backend/analytics/kpi/intervals.py`.

### 4.1 Where the intervals come from

The analysis period is taken from the scenario: `Scenario.start_time` and `Scenario.end_time` are the start and end of the analysis period, the time window shown to the user, such as an AM peak of 08:00–09:00. The warm-up runs before `start_time` and the clearance after `end_time`.

Every KPI file receives the same list of intervals from this module instead of building its own, so all KPIs of a run are reported over exactly the same intervals.

### 4.2 Interval boundaries

An interval includes its start time and excludes its end time. An event at exactly 08:15:00 belongs to 08:15–08:30, never to 08:00–08:15, so no event is counted in two intervals.

### 4.3 Whole intervals only

The analysis period must be a whole number of 15-minute intervals. If it is not, as with 50 minutes, an error is raised: the leftover is neither dropped silently nor reported as a shorter interval, because a KPI over 5 minutes is not comparable with KPIs over 15 minutes.

## 5. Throughput

Implemented in `backend/analytics/kpi/throughput.py`.

Throughput is the number of vehicles a movement served in an interval, reported in vehicles per hour (a count over a 15-minute interval × 4). It is calculated per movement for each run; approach and intersection throughput are the sums of their movements (section 2.4), and the mean and standard deviation across seeds are calculated in the same way as for every other KPI.

### 5.1 When a vehicle is counted

A vehicle is counted in the interval that contains its **stop-line crossing** (`stop_line_time`), the moment the signal serves it. Counting by zone entry would measure arrivals, that is demand, rather than service, and counting by zone exit would depend on the length of the downstream zone, which differs by approach.

A vehicle that arrived during the warm-up but crosses the stop line inside the analysis period is counted; a vehicle that crosses during the clearance is not counted in any interval.

### 5.2 Vehicles still in the zone when the run ends

A vehicle that crossed the stop line but had not left the zone when the run ended has an `IncompletePassage` record with a `stop_line_time` and no `VehicleDelayRecord`. It is counted: it was served, and leaving it out would undercount the last interval.

### 5.3 Intervals with no vehicles

When a run covered an interval and no vehicle of a movement crossed the stop line, throughput is reported as **0 veh/h** with status `ok`. This is a measured zero, not a missing value.

### 5.4 Vehicles that could not enter the network

When vehicles of an approach could not enter the network before the run ended, they were never served, so the count would understate what the movement could serve. The throughput of that approach's movements in the interval of their planned stop-line time is `unavailable` (section 13.7).

### 5.5 Input checks

An error is raised when a record belongs to a different run, uses a movement that is not analyzed, or when the same vehicle appears more than once. These indicate a problem in the simulation output and are never silently ignored.

## 6. Queue length and queue storage ratio

Implemented in `backend/analytics/kpi/queue.py`.

### 6.1 Source

Queue length is measured per signal cycle, aligned with the cycle start, from vehicle positions ([KPI measurements](kpi_measurements.md), section 5), at two levels:

- each `CycleQueueRecord` gives the longest queue on one lane's section in one cycle;
- each `ApproachCycleQueueRecord` gives the longest full queue of one approach over its whole upstream zone in one cycle.

Queue length is reported **in both units**, as two results: meters are used for the storage ratio, and vehicles are easier to read on the dashboard.

Lanes and movements report the lane queues; shared lanes are reported as described in section 2.1. Approaches report their full-zone queue, and the intersection its longest approach (section 13.1). Queue duration is measured per vehicle and is calculated with delay (section 2.3).

### 6.2 Cycles that span an interval boundary

The cycle need not divide the interval: with a 120 s cycle, for example, a 15-minute interval holds 7.5 cycles, so every second interval boundary falls inside a cycle. A cycle belongs to the interval that **contains its `cycle_start`**, giving 7 or 8 cycles per interval in that case. The current 225 s cycle divides 900 s and starts at the run's warm-up start, a 15-minute boundary, so each interval holds exactly 4 cycles. A cycle that starts during the warm-up or clearance is not used, even if it ends inside the analysis period.

### 6.3 Queue per interval

For each lane and approach and each interval, the reported queue is the **largest cycle queue** in that interval. Meters and vehicles are each the largest value of the interval's cycles.

### 6.4 95th-percentile queue over the analysis period

For the analysis page, each lane and approach also receives the **95th-percentile cycle queue** over all cycles of the analysis period, calculated with the **nearest-rank method**: the cycle queues are sorted and the value at rank ⌈0.95 × n⌉ is taken. For example, with 20 cycles the 19th smallest queue is reported.

A record is written for every lane and cycle, even when there is no queue, which is then a queue of 0, so an interval without records is missing data. If any interval of the period has no records for a lane, that lane's period value is `unavailable`, with the reason "no cycle records in at least one interval of the analysis period": the percentile of the remaining intervals would look like a whole-period value while missing part of the time, possibly the peak. Its approach, movements and the intersection follow through the roll-up (section 11.4).

The HCM 7th edition calculates its percentile back of queue analytically and does not prescribe a method for taking a percentile from measured cycles. The nearest-rank method was chosen because the result is always a queue that actually occurred, in whole vehicles, and is simple to explain and to check by hand.

### 6.5 Queue storage ratio

The queue storage ratio is a queue divided by the lane's storage length (`ApproachLane.storage_length_m`). A ratio above 1 means the queue was longer than the storage available, so it spilled back. "Spillback" is used only for this, or for other evidence that a queue blocked an upstream junction or traffic stream; a queue near the measurement limit (section 6.8) is not called spillback. It is reported:

- **per interval**: the interval's largest cycle queue ÷ storage length;
- **over the analysis period**: the 95th-percentile queue ÷ storage length.

When the storage length of a lane is not known, the queue length is still reported and only the storage ratio is `unavailable`, with the reason "the lane has no storage length". When the lane's queue was near the end of its section (section 6.8), the storage ratio is `unavailable` too.

**Which lanes get a storage length.** Storage lengths are not set in `network_mappings.json`, so every storage ratio is `unavailable`. When they are added, a storage length is given only to a lane that really ends near the stop line: a turn bay, a lane that begins where the road splits, or a slip road. Example: South lanes 1 and 2 (`MOV_S_W`) begin where the road splits into these lanes and the slip road, 86.3 m before the stop line, so a queue longer than 86.3 m would block the split. A lane that continues upstream beyond its section (section 6.8) has no storage length: the end of its section is only where the network edge was cut, not a limit on the queue. North left lane 1, for example, has an 82 m section but continues about 625 m upstream; a storage length of 82 m would turn a 70 m queue into a misleading ratio of 0.85. Such a lane's queue reaching its section end is reported through the section rule (section 6.8) and the approach's full-zone queue.

**Where the storage ratio is shown.** Every approach has at least one continuous lane, so approach and intersection storage ratios stay `unavailable` even once storage lengths are added (section 11). The storage ratio is therefore kept in `kpis_all.json`, for analysis and before-and-after comparisons, and left out of the current-traffic page (`kpis.json`, section 16.4).

### 6.6 Missing records are not zero queues

A record is written for every cycle, including cycles with no queue, which are recorded as 0 m. A reported 0 m is a measured zero and is reported as `ok` with a value of 0. When a lane has **no** cycle record in an interval, its data is missing, and its queue is `unavailable` with the reason "no cycle records for this lane in this interval"; it is never reported as 0.

### 6.7 Input checks

An error is raised when a record belongs to a different run, to a lane or approach that is not analyzed, or when a lane or approach has two records for the same cycle.

### 6.8 Queues longer than the stretch measured

A cycle record is marked when the back of its queue came within 10 m of the end of what was measured: `reaches_section_end` for a lane, `reaches_zone_end` for an approach. The queue may then continue beyond the boundary, so the recorded length may be shorter than the real queue. The flag shows that the queue is near the measurement limit, not that it went past it.

- **Per interval:** when any cycle of the interval was near the limit, the interval's queue is `unavailable`. For a lane the reason is "the queue is near the end of this lane's section and may continue beyond it; see the approach queue"; the approach's full-zone queue gives its length. For an approach it is "the queue is near the end of the measurement zone and may continue beyond it; delay before the zone is not measured", and the approach's delay and queue duration are `unavailable` too (section 13.7).
- **Over the analysis period:** cut-off cycles hold the longest queues, so they sort to the top, above an uncut cycle of the same recorded value. The 95th percentile is `unavailable` only when the cycle at its rank was cut off; cut-off cycles above the rank do not change it. Example: with 20 cycles, one cut-off cycle leaves the 19th smallest queue valid; two make it `unavailable`.
- A lane cut off at its section does not affect its approach, whose full-zone queue is measured further back.

## 7. Control delay and queue duration

Implemented in `backend/analytics/kpi/delay.py`.

### 7.1 Source

Each `VehicleDelayRecord` describes one vehicle's passage through the measurement zone of its approach (section 1.3). The simulation pipeline provides its zone times, its free-flow travel time and the time it stood still; the record calculates its **time loss** (time in the zone − free-flow travel time). How the zone end and the free-flow speed are defined is decided in the simulation pipeline; the engine uses the finished time loss and does not depend on that definition.

For each movement and interval:

- **control delay**, in s/veh, is the mean time loss of the vehicles that arrived in the interval;
- **queue duration**, in s, is the mean time stopped, `halted_time_s`, of the same vehicles.

Approach and intersection values are vehicle-weighted means of their movements (section 2.4).

### 7.2 Which interval a vehicle's delay belongs to

A vehicle's delay belongs to the interval that contains its **zone entry**, its arrival. This is how the HCM assigns delay, to the demand that arrived in the period, and it matches the rule that vehicles are counted when they enter the zone during the analysis period. A vehicle arriving at 08:14:50 and served at 08:16 has its delay in 08:00–08:15.

This differs on purpose from throughput, which counts a vehicle when it is served (section 5.1). Vehicles that arrive during the warm-up or clearance are not counted.

### 7.3 Queue duration is averaged over all vehicles

Vehicles that did not stop count with 0 s. The value therefore answers "how long does a vehicle on this movement stand still, on average?" and is labeled "average time stopped per vehicle".

Averaging only over vehicles that stopped was not chosen: if an intervention let more vehicles through without stopping, that average could rise although traffic improved, which would make baseline and intervention comparisons misleading.

### 7.4 Vehicles that had not finished when the run ended

A vehicle that entered the zone but was still in it when the run ended has an `IncompletePassage` record and no time loss. Its delay is unknown and probably large. When any vehicle that arrived in an interval is incomplete, that interval's control delay and queue duration for the movement are `unavailable`, with the reason "N vehicle(s) had not finished their passage when the run ended; increase the clearance duration".

Reporting the mean of the completed vehicles instead would understate the delay of exactly the most congested intervals. With a sufficient clearance duration (`SimulationConfig.clearance_duration_s`) no vehicle is left unfinished.

### 7.5 Intervals with no arrivals

When no vehicle of a movement arrived in an interval, a mean delay does not exist. Control delay and queue duration are `not_applicable`, with the reason "no vehicles arrived in this interval". They are not reported as 0, which would mean that vehicles passed without delay. This differs from throughput, where an interval without vehicles is a measured 0 veh/h (section 5.3).

### 7.6 Level of service

Simulation-based level of service is graded from the control delay with the thresholds of section 3.2. Simulation provides no volume-to-capacity ratio, so the grade comes from delay alone. It is graded from the **mean delay across seeds**, after the runs are combined, not from each run separately.

### 7.7 Input checks

An error is raised when a record belongs to a different run, uses a movement that is not analyzed, or when the same vehicle appears more than once in the completed and incomplete records together.

### 7.8 Approaches whose delay is not fully measured

Two conditions make the control delay and queue duration of every movement of an approach `unavailable` in an interval (section 13.7):

- the approach's queue was near the end of its measurement zone (section 6.8), so vehicles may have been delayed before they entered the zone;
- vehicles of the approach could not enter the network before the run ended, so their delay was never measured.

The completed and incomplete vehicle counts are still reported with the result.

## 8. Lane groups

Implemented in `backend/analytics/kpi/lane_groups.py`.

### 8.1 How lane groups are formed

Lane groups follow HCM 7th edition (section 2.2; Chapter 19, page 19-43, Exhibit 19-19). On each approach, the lanes are taken in order from the median outwards (`ApproachLane.lane_index`):

- adjacent lanes that serve exactly the same single movement form one lane group, such as three through lanes;
- a lane shared by several movements is always its own lane group.

Lane groups are derived from the `ApproachLane` records each time they are needed and are not stored.

| East lanes (from the median) | Serve | Lane group |
| --- | --- | --- |
| 1 | left | `APP_E_L` |
| 2 | left + through (shared) | `APP_E_LT` |
| 3, 4 | through | `APP_E_T` (2 lanes) |

### 8.2 Lane group identifiers

A lane group's ID is its approach's ID, an underscore, and the letters of the movements it serves, **L** for left, **T** for through and **R** for right, always in the order L, T, R; the movement types come from `MovementAttributes`. The ID depends only on which movements the group serves, not on lane numbers, so it stays the same if a lane is added, and it can never disagree with the approach ID.

### 8.3 Uncontrolled lanes

Lanes whose movements are uncontrolled, the right-turn slip lanes, belong to **no lane group**: capacity, volume-to-capacity ratio and HCM level of service do not apply to them (section 1.2). Their lane-level KPIs, queue length and storage ratio, do not need lane groups.

### 8.4 Input checks

An error is raised, naming the lane or approach, when:

- a lane serves a movement that has no `MovementAttributes`;
- a lane serves both signalized and uncontrolled movements, which indicates wrong lane data, since a slip lane only serves its right turn;
- two lanes of an approach have the same `lane_index`;
- two lane groups of an approach would get the same ID, as in an unusual layout such as through, left, through.

## 9. Saturation flow, capacity and volume-to-capacity ratio

Implemented in `backend/analytics/kpi/capacity.py`.

These KPIs are **calculated with the HCM method**, independently of the simulation: they describe how many vehicles each lane group could serve with the given lanes and signal timing, and how that compares with the demand. Saturation flow measured in SUMO is used only as a calibration check.

All HCM values in this section were checked against the **HCM 7th edition, Chapter 19, Signalized Intersections**; the exhibit or equation is given for each.

### 9.1 Steps

For each lane group (section 8) and interval:

1. **Saturation flow:** s = N × s₀ × f_w × f_HVg × f_p × f_bb × f_a × f_LU × f_LT × f_Lpb × f_Rpb × f_wz × f_ms × f_sp × f_CAV, in veh/h: N times the adjusted saturation flow per lane of Equation 19-8, with s₀ = 1,900 pc/h/ln (section 3.1) and N the number of lanes in the group.
2. **Capacity:** c = s × g / C (Equation 19-16), with g the effective green of the group and C the cycle length, both from the scenario's `SignalProgram`. Effective green g = G + Y + Rc − l₁ − l₂ (Equation 19-3), with start-up lost time l₁ = 2.0 s, clearance lost time l₂ = Y + Rc − e and extension of effective green e = 2.0 s; so g = G − l₁ + e, which equals the displayed green G.
3. **Volume-to-capacity ratio:** X = v / c (Equation 19-17), with v the demand flow assigned to the group (section 9.4).
4. **Critical volume-to-capacity ratio of the intersection:** Xc = Σ(v/s)crit × C / (C − L) (Equation 19-30), where (v/s)crit is the highest flow ratio among the lane groups served in each phase and L is the total lost time of the critical phases, each phase losing l₁ + l₂, which is 5 s with 3 s yellow and 2 s all-red. Jaadah's phases run in sequence, so every phase is critical.

### 9.2 Adjustment factors

| Factor | Value | Reason |
| --- | --- | --- |
| Lane width f_w | 0.96 below 3.05 m (10.0 ft); 1.00 from 3.05 m to 3.93 m (12.9 ft); 1.04 above 3.93 m | Exhibit 19-20, applied to the **average width** of the group's lanes (`ApproachLane.lane_width_m`). The factor may not be used for an average width below 2.44 m (8.0 ft); such a lane group raises an error |
| Heavy vehicles and grade f_HVg | 1.0 | Equations 19-9 and 19-10 give 1.0 for 0 % heavy vehicles and 0 % grade. Jaadah simulates passenger cars only (`VehicleType` = `car`), and the HCM side must assume the same traffic as the simulation (see 9.9); no grade data, so 0 % is assumed |
| Parking f_p | 1.0 | 1.00 when no parking is present (page 19-46); no on-street parking at the stop lines |
| Bus blockage f_bb | 1.0 | Equation 19-12 applies only when stopping buses block the lane group; buses are outside Jaadah's scope |
| Area type f_a | 1.0 | 0.90 is used only where geometry and traffic or pedestrian flows significantly increase headways, as in CBDs (page 19-47); not the case here |
| Lane utilization f_LU | exclusive through: 1.000 / 0.952 / 0.908 for 1 / 2 / 3 lanes; exclusive left: 1.000 / 0.971 for 1 / 2 lanes; exclusive right: 1.000 / 0.885 for 1 / 2 lanes | Exhibit 19-15 default values. For more lanes than listed, the smallest value of the same type is used (note to Exhibit 19-15), so the North approach's three exclusive left-turn lanes use 0.971. A lane group with one lane, exclusive or shared, has 1.0 |
| Left turns f_LT | 1 / (1 + P_LT × (E_L − 1)), E_L = 1.05 | Equation 19-14 gives f_LT = 1 / E_L = 0.952 for an exclusive protected left-turn lane. For the shared lane, P_LT is the share of left-turning vehicles in the group; see 9.4 for how this relates to the HCM shared-lane procedure (Chapter 31). Protected left turns only (9.3) |
| Pedestrians and bicycles f_Lpb, f_Rpb | 1.0 | 1.0 when no pedestrians or bicycles are present (page 19-48); few pedestrians cross these approaches |
| Work zone f_wz, downstream lane blockage f_ms, sustained spillback f_sp | 1.0 | each is 1.0 when the condition is absent (page 19-49) |
| Connected and automated vehicles f_CAV | 1.0 | HCM 7th edition adjustment (Chapter 31); the simulation contains no such vehicles |

Signalized right turns are not in the analysis, because right turns use uncontrolled slip lanes, so no right-turn factor is applied. Every factor that is not calculated from Jaadah data is labeled `modelled_assumption` in `input_origins`.

### 9.3 Left-turn phasing

A left turn is treated as **protected** when no phase that serves it also serves a through movement of another approach, the opposing traffic it would have to cross; this is read from `SignalPhase.served_movement_ids` and `Movement.approach_id`. Protected left turns use the left-turn factor above.

**Permitted** left turns, served together with opposing traffic and turning through gaps, are not supported: the capacity, volume-to-capacity ratio and HCM delay of their lane groups are `unavailable`, with the reason "permitted left turns are not supported".

### 9.4 Distributing a movement's demand over its lane groups

`SimulationDemand` gives demand per movement, but a movement can use more than one lane group: East-left, for example, uses `APP_E_L` and the shared `APP_E_LT`. The demand is distributed with the HCM procedure for lane group flow rates on approaches with shared lanes (HCM 7th edition, Chapter 31, Section 2, "Lane Group Flow Rate on Multiple-Lane Approaches", Steps A to H, pages 31-23 to 31-30). It is based on the principle that drivers "choose the lane that minimizes their service time at the intersection, where the lane volume-to-saturation flow ratio is used to estimate relative differences in this time among lanes" (Chapter 19, page 19-44): the flow ratios v/s of the lanes are equalized (Equation 31-46).

The calculation, per approach and interval:

1. **Modified left-turn equivalent (Step A).** The average flow per lane that can serve through traffic is v_app = (sum of the approach's demand) / (number of shared and exclusive through lanes) (Equation 31-51). The probability of a lane change is P_lc = 1 − (2 v_app / s_lc − 1)², at least 0, with s_lc = 3,600 / 3.7 s = 973 veh/h/ln (Equation 31-50). The left-turn equivalent used in shared lanes is E_L,m = (E_L − 1) × P_lc + 1 (Equation 31-47). HCM introduced this because pure equalization overestimates the effect of turning vehicles in shared lanes at very low flows, where through drivers are not motivated to change lanes, and at very high flows, where there are no gaps to change lanes.
2. **Per-lane saturation flows (Step E).** Exclusive through lanes: s_th, the base saturation flow adjusted for all factors of section 9.2 except lane utilization and turns. Exclusive left-turn lanes: s_th / E_L (Equation 19-14). Shared left-turn and through lane: s_th / (1 + P_L × (E_L,m − 1)), with P_L its share of left-turning vehicles. This is the form of Equation 31-63; the left turns are protected, as section 9.3 describes.
3. **Equalize the flow ratios (Steps F to H).** Each movement's demand is distributed over the lane groups it may use so that they all reach one common flow ratio y* (Equations 31-64 and 31-65), starting from an equal split. Because P_L, and with it the shared lane's saturation flow, depends on the distribution, the calculation is repeated until no lane group's flow changes by more than **0.1 veh/h** (Step H); it stops with an error if this has not happened after 100 rounds.

**Physical limit added by Jaadah.** In Step G, HCM assigns every lane the common flow ratio. When few vehicles turn left, this can assign an exclusive left-turn lane more vehicles than the left-turn demand, for example about 490 veh/h for 300 left-turners, which is not physically possible; HCM does not state how to handle this case. Jaadah adds the rule that **a lane group never carries more of a movement than that movement's demand, nor less than zero**: the common flow ratio is reached by the lane groups that can reach it, and an exclusive left-turn lane with little demand carries all of it at a lower flow ratio. Whenever HCM's distribution is physically possible, both give the same result.

As a consequence, when few vehicles turn left, they all use the exclusive left-turn lane and the shared lane carries only through traffic; when many turn left, the left-turn lane reaches the common flow ratio and the remaining left-turners use the shared lane.

**Lane utilization.** The lane-choice calculation uses per-lane saturation flows without the lane-utilization factor, as Chapter 31 defines them as s_th on page 31-25. The capacity of an exclusive lane group with more than one lane (section 9.1) does include f_LU (Equation 19-8). As a result, the volume-to-capacity ratios of the lane groups of one approach can differ slightly even though their lane-choice flow ratios are equal.

**Limitations.** The procedure assumes that drivers balance the lanes as described, which real drivers do only approximately. It does not model left-turning vehicles blocking the shared lane while they wait for gaps, which are permitted left turns and not supported, as section 9.3 says, or a short left-turn lane overflowing into the adjacent lane; queue overflow is still visible in the measured queue storage ratio (section 6.5). The distribution is labeled `modelled_assumption`.

A fixed split such as 50/50 or 60/40 was not used, because it would not respond to the demand and could not be justified.

### 9.5 Green time of a lane group

A lane group's effective green g is the total effective green of the phases that serve **all** of its movements. The case-study intersection uses one phase per approach, so every movement of an approach, including both movements of a shared lane, moves in one phase, once per cycle. A signal plan can do otherwise, for example in an intervention; the engine supports one green per cycle and reports the rest as follows.

| Signal pattern | Example | Capacity, v/c | HCM delay | Critical v/c (Xc) |
| --- | --- | --- | --- | --- |
| A movement is served in more than one phase | North left gets 5 s in phase 2 and 5 s in phase 5 | `ok`: g is the sum of the greens (c = s × (g₁ + g₂) / C is correct for capacity) | `unavailable`: "movement served in more than one phase: HCM delay not supported yet" (uniform delay assumes one green per cycle) | `unavailable`: "a movement served in more than one phase would be counted once per phase: not supported yet" |
| A shared lane group whose movements are served in different phases, or with a phase that serves only some of them | East left + through in one phase, then East through alone | `unavailable`: "shared lane whose movements are served in different phases is not supported" (its through vehicles also move in the through-only phase, which g would leave out) | `unavailable` (no capacity) | `unavailable` (a lane group has no result) |

Other lane groups are calculated normally. `LaneGroupCapacity.green_periods` gives the number of phases serving a lane group. Supporting several greens per cycle, with uniform delay from the queue accumulation polygon and such a movement counted once in Xc, is future work.

### 9.6 Values reported for movements

Lane-group results are reported on their lane groups. Each movement also receives its own values, derived from the lane groups it actually uses, those that carry part of its demand as section 9.4 describes:

- **volume-to-capacity ratio**: the ratio of those lane groups. The lane groups of an approach share one green and have equal lane-choice flow ratios (9.4), so their ratios are close; they can differ slightly because capacity includes lane utilization, and the **highest** ratio is reported;
- **capacity**: the movement's demand divided by its volume-to-capacity ratio;
- **saturation flow**: the movement's demand divided by its flow ratio v/s.

When any lane group the movement uses is shared, the movement's values carry the "Shared lane" tag (section 2.1), with `measured_on_lane_group_id` naming the shared lane group.

When any lane group of the movement has no capacity result (9.3, 9.5, 9.7), the movement's values are `unavailable`. When the movement has no demand in the interval, it uses no lane group, so its values are `not_applicable`, with the reason "no demand in this interval".

The intersection's critical volume-to-capacity ratio Xc is `unavailable` when any lane group has no capacity result. A lane group belongs to a phase's critical-ratio calculation when that phase serves all of its movements.

### 9.7 Demand

The demand v of a movement in an interval is its `SimulationDemand` vehicle count for that interval converted to vehicles per hour (× 4 for 15 minutes). When a movement has no demand record for an interval, the capacity results that depend on it are `unavailable`, never calculated with zero demand.

### 9.8 Origin of the signal timing

The `input_origins` of capacity and volume-to-capacity results follow `SignalProgram.source`: a program with source `observed` is labeled `observed`; `baseline_model` and `intervention` are labeled `modelled_assumption`.

The baseline signal program, embedded in `data/processed/road_network/jaadah_study_area.net.xml` with four phases, greens of 90, 27, 41 and 47 s and a 225 s cycle, was derived from the RCRC site 1444 counts with Webster's method, as [SUMO network](sumo_network.md#signal-program) describes; its timings were not taken from the intersection's controller. Its source is therefore `baseline_model`, and every capacity, volume-to-capacity and HCM delay result is labeled `modelled_assumption`. When the intersection's actual timing plan is available, the program's phases and timings are replaced with it and its source becomes `observed`; nothing else in the engine changes.

**On the website.** The pages that show the signal type, the Location card on Current Traffic and Traffic Patterns & Trends, read it from `frontend/public/data/<intersection>/signal_program.json`, written from the network with the same reader the engine uses, `python -m backend.outputs.signal_program`, so a page always describes the plan SUMO runs: "Fixed-time, 225 s cycle (modelled)", the note following the program's source. After any change to the plan in the network, the file is written again; a test fails while it does not match the network.

### 9.9 Scope limitation: passenger cars only

Because heavy vehicles and buses are outside Jaadah's scope, both the simulation and the HCM calculation describe traffic made of passenger cars only. Real capacity, with trucks and buses present, would be somewhat lower.

## 10. HCM control delay and level of service

Implemented in `backend/analytics/kpi/hcm_delay.py`.

The HCM control delay is a **prediction** from the HCM formulas, calculated from the capacity results of section 9. It is a cross-check of the control delay **measured** in the simulation (section 7): similar values indicate that both are plausible, large differences point to something to check. The HCM notes that simulation tools often define delay differently, especially for oversaturated movements (Chapter 19, page 19-111), so some difference is expected.

### 10.1 The three delay terms

Control delay d = d1 + d2 + d3 (Equation 19-18), per lane group and interval:

- **Uniform delay d1** (Equations 19-19 to 19-21): the delay if vehicles arrived evenly; vehicles arriving on red wait for green. d1 = PF × 0.5 C (1 − g/C)² / (1 − min(1, X) g/C).
- **Progression factor PF** (Equation 19-20): calculated with the platoon ratio 1.0 of arrival type 3, random arrivals (Exhibit 19-13). Arrival type 3 applies to isolated signals or signals more than 3,200 ft apart (Exhibit 19-14); the nearest other signals are 1.3–2.1 km away. With a platoon ratio of 1.0 the equation gives PF = 1 exactly.
- **Incremental delay d2** (Equations 19-26 and 19-27): the extra delay from random cycle-to-cycle variation and from demand exceeding capacity. d2 = 900 T [(X − 1) + √((X − 1)² + 8 k I X / (c T))], with T = 0.25 h, k = 0.50 for pretimed phases (page 19-51) and I = 1.0 for an isolated intersection (Exhibit 19-11).
- **Initial queue delay d3** (Equations 19-44 to 19-49): the extra delay caused by a queue left over from the previous interval (section 10.2).

**Green for the whole cycle.** A lane group whose effective green equals the cycle, one phase with no yellow or all-red, never has red, so it is not signal-controlled, and Equation 19-19 would divide by zero. Its capacity and volume-to-capacity ratio are kept (c = s × g / C = s); its HCM delay is `unavailable`, with the reason "green for the whole cycle: not a signal-controlled movement". The simulation-based delay is still reported.

### 10.2 Queues carried from one interval to the next

The intervals of the analysis period are calculated **in order**: a multiple-period analysis, as the HCM advises when the volume-to-capacity ratio exceeds 1.0, in Chapter 19, "Interpretation of Results". For each lane group:

1. The chain starts at the **start of the warm-up** with no initial queue (Q_b = 0), when the simulated network is also empty, and runs through the warm-up intervals with their demand; only the analysis intervals are reported. HCM and simulation therefore start from the same condition, and the first HCM period is one without a residual queue, as the HCM's guidance for multiple-period analyses requires. The warm-up must therefore be a whole number of 15-minute intervals.
2. The queue left at the end of each interval, the **residual queue** Q_e = Q_b + t_A (v − c_A) (Equation 19-45), is the **initial queue** of the next interval.
3. With an initial queue, the uniform delay is adjusted: for the part of the interval during which the initial queue is still being served (t, Equations 19-37 and 19-38), the lane group operates saturated, and d1 = d_s × t / T + d1,baseline × (T − t) / T (Equation 19-40), where d_s is the uniform delay at X = 1.
4. d3 follows from Equation 19-44. It is 0 when there is no initial queue.

With pretimed control and no permitted left turns, the saturated capacity of a lane group equals its capacity, so the average capacity c_A equals c (Equations 19-42 and 19-43), and the uniform delay of a lane group without an initial queue is its baseline d1 (Equation 19-41).

When a lane group has no demand in an interval, its delay is `not_applicable`, with the reason "no demand in this interval", but its queue still drains at capacity, so the next interval starts with the correct initial queue. When a lane group has no capacity result in an interval (section 9), its HCM delay is `unavailable`, and so is every later interval of that lane group, because its initial queue is then unknown.

### 10.3 Shared lanes

The HCM notes that Equation 19-19 does not give an accurate uniform delay for a shared-lane lane group or a lane group with permitted operation, and refers to the queue accumulation polygon (Chapter 19, page 19-51). That method is needed when the discharge rate changes during the green, as when left-turning vehicles in a shared lane wait for gaps in opposing traffic. At the case-study intersection each approach has its own phase, so left turns are protected and a shared lane discharges at one saturation flow during its green; the queue accumulation polygon is then a single triangle and gives the same uniform delay as Equation 19-19. Equation 19-19 is therefore used for the shared lanes, with their saturation flow from section 9.4. Permitted left turns, for which this would not hold, have no capacity result (section 9.3) and so never reach this calculation.

### 10.4 Level of service and movement values

Each lane group's HCM level of service is graded from its control delay and its volume-to-capacity ratio with the thresholds of section 3.2, including the override of section 3.3: LOS F when v/c > 1.0.

A movement's HCM delay is the average of the delays of the lane groups it uses, weighted by the movement's flow in each, the weighting of Equation 19-28. Its level of service is graded from that delay and the movement's volume-to-capacity ratio (section 9.6). Approach and intersection HCM delays and levels of service are combined in the roll-up (section 2.4), from delay alone (section 3.3).

## 11. Roll-up to approach and intersection

Implemented in `backend/analytics/kpi/rollup.py`. The roll-up combines the results of one interval of one run; results of several runs are combined afterwards.

### 11.1 Rules

| KPI | Movement | Approach | Intersection |
|---|---|---|---|
| Measured control delay | section 7 | mean of its movements, weighted by completed vehicles | mean of all movements, weighted by completed vehicles |
| Queue duration | section 7 | as measured control delay | as measured control delay |
| Throughput | section 5 | sum of its movements | sum of all movements |
| Queue length (m and veh) | longest of the lanes it uses | its full-zone queue (signal and slip queues, to the zone end) | longest approach |
| Queue storage ratio | highest of the lanes it uses | highest of its lanes | highest of all lanes |
| HCM control delay | section 10.4 | mean of its lane groups, weighted by lane-group demand (Equation 19-28) | mean of all lane groups, weighted by demand (Equation 19-29) |
| HCM level of service | section 10.4 | from the approach delay alone | from the intersection delay alone |
| Volume-to-capacity ratio | section 9.6 | highest of its lane groups | critical v/c ratio Xc (section 9) |
| Capacity | section 9.6 | sum of its lane groups | not reported |

Averages are weighted so that a busy movement counts more than a quiet one: an approach where 300 vehicles waited 10 s and 100 vehicles waited 50 s has a mean delay of (300 × 10 + 100 × 50) / 400 = 20 s, the delay of the average vehicle, not 30 s. Ratios and queues are never averaged, because an average would hide the lane that overflows.

Measured levels of service are graded after the runs are combined (section 7.6).

### 11.2 Queue values and the lane they come from

A queue length or storage ratio names the lane it was measured on (`measured_on_lane_id`). For a movement this is the longest of the lanes that serve it; the result is tagged **Shared lane** only when that lane is shared with another movement. Meters and vehicles are each the longest separately, so they can come from different lanes. When two lanes are equal, the first in lane order is named.

An approach's queue length is its full-zone queue: the longest of its signal queue and its slips' queues, each followed back to the zone end, as [KPI measurements](kpi_measurements.md) section 5.6 describes. It names no lane. A slip queue that fills its lane continues onto the shared approach road and stays part of the approach queue, so a slip lane near its section end does not make the approach unavailable. The intersection takes its longest approach.

### 11.3 Uncontrolled right turns

The uncontrolled right-turn slips (section 1) are **included** in the measured delay, queue duration, throughput, queue length and storage ratio of their approach and of the intersection; these results carry `uncontrolled_movements = included`, shown on the dashboard as "includes uncontrolled right turns". They are **excluded** from the HCM delay, because they have no lane group (section 8.3); the HCM delays of an approach with a slip, and of the intersection, carry `uncontrolled_movements = excluded`, shown as "excludes uncontrolled right turns". The model accepts only `included` on simulation results and only `excluded` on HCM results. A slip has no volume-to-capacity ratio or capacity.

### 11.4 Missing and not-applicable parts

- If **any** part of an approach or the intersection is `unavailable`, the combined value is `unavailable`. A partial value would look complete but leave out the missing part. When all the unavailable parts give the same reason, the combined value keeps it, so the cause is visible at every level, for example "the queue is near the end of the measurement zone and may continue beyond it; delay before the zone is not measured" on the approach and the intersection; otherwise the reason is "a part of this element has no result".
- Parts that are `not_applicable`, such as a movement with no arrivals, are left out. If no part is left, the combined value is `not_applicable`.
- A lane with no cycle records, or whose queue was near its section end, makes the queue of its movements `unavailable`; the approach queue comes from the full-zone queue and is not affected. A lane with no known storage length makes the storage ratio of its movements, its approach and the intersection `unavailable`.
- An approach whose queue was near its zone end, or with vehicles that could not enter the network, makes its own and the intersection's values `unavailable` as described in section 13.7.
- All movements must belong to one intersection; otherwise the roll-up raises an error.

## 12. Combining runs and comparing scenarios

Implemented in `backend/analytics/kpi/comparison.py`. The results are the models `KpiResult` and `KpiComparison` (`data_models.md` section 6).

### 12.1 Combining the runs of one scenario

Each seed is one repetition of the experiment and counts once. For each KPI, element and interval:

- **Value:** the mean over the runs that have a value.
- **Spread:** the sample standard deviation (divided by n − 1) when two or more runs have a value; none with one run. Example: 30, 34 and 38 s give 34 ± 4.0 s.
- **A run without a result:** if any run is `unavailable`, the combined result is `unavailable`, with a reason such as "unavailable in 1 of 10 runs", preceded by the runs' reason when they all give the same one: "the queue is near the end of the measurement zone and may continue beyond it; delay before the zone is not measured; unavailable in 2 of 10 runs". The missing run is usually the most congested one, with vehicles still queued at the end of the run, so averaging the others would make the result look better than it was. The remedy is a longer clearance.
- **A run with nothing to measure:** runs that are `not_applicable`, for example because no vehicles arrived, are left out, not counted as zero: a mean over no vehicles does not exist, and a zero would pull the mean down and widen the spread. The result is `not_applicable` only if no run has a value.
- `run_ids` lists the runs behind the value; a result without a value lists every run that was looked at.
- A movement value taken from a shared lane carries `measured_on_lane_id`, for queues as section 12.3 describes, and one taken from a shared lane group carries `measured_on_lane_group_id`, for HCM values as section 9.6 describes; both are set on the `KpiSpec` and kept only on results with a value.

Simulation-based level of service is graded from the combined delay (section 7.6). HCM results have no runs and need no combining.

### 12.2 Order: roll up per run, or combine per lane

Delay, queue duration and throughput are rolled up to approaches and the intersection within each run (section 11), and the runs are then combined.

### 12.3 Queues: lanes first

Queue length and storage ratio are combined over the runs **per lane first**, and the approaches' full-zone queues per approach; a movement then takes its longest, highest lane, an approach its full-zone queue or, for the storage ratio, its highest lane, and the intersection its longest approach, each with its source's mean, standard deviation and runs. Example, East through over three runs: lane 3 has 80, 50 and 70 m, a mean of 66.7 m, and lane 4 has 60, 90 and 60 m, a mean of 70 m, so East through is 70 m, measured on lane 4. Taking each run's longest lane first would give 80 m, a value no lane has. Combining per lane keeps the movement value equal to one lane result, so there is one value in every view, and names one real lane for the "Shared lane" tag, which appears only when that lane is shared.

### 12.4 Comparing a baseline and an intervention

Simulation comparisons use the matched pairs of a `ReplicationSet`, with common random numbers:

1. For each pair, **difference = intervention − baseline**. A negative change in delay or queue is an improvement.
2. **Change** = mean of the differences, with their sample standard deviation.
3. **Percentage change** = change ÷ baseline mean over the same pairs; empty when the baseline mean is 0.

Example for East delay: baseline 40, 50, 60 s; intervention 35, 44, 56 s; differences −5, −6, −4, so the change is −5 ± 1 s, or −10 %. Comparing the two means instead, 50 ± 10 against 45 ± 10.5, would hide the effect behind the variation between seeds, which is the same in both scenarios of a pair and cancels in the difference.

- If either run of any pair is `unavailable`, the comparison is `unavailable`, with the reason "unavailable in 1 of 10 pairs".
- Pairs in which a side is `not_applicable` are left out; `used_pairs` lists the pairs used. With no pair left, the comparison is `not_applicable`.
- For a queue, each side uses the runs of the lane its reported value comes from (section 12.3), so the change equals the difference between the two reported values.
- **Level of service** is a letter: the comparison shows both grades, such as D → C. For simulation results both grades are graded from the **delay comparison** of the same element and interval: the baseline grade from its baseline mean, the intervention grade from baseline mean + change. They come from the same matched pairs as the delay change, so they never contradict it. Example: baseline delays 10, 100 s and no value; intervention 20 s and two without value. Only pair 1 is matched: the delay goes 10 → 20 s and the LOS A → B. Grading the baseline from all its runs, a mean of 55 s and LOS D, would have shown D → B, an apparent improvement while delay got worse. HCM level-of-service comparisons keep the two HCM grades, which include the v/c override (section 3.3); HCM results have no runs, so no pair is ever left out. Each HCM result must match the comparison's scenario, KPI, method, reporting level, element, interval and unit, even when unavailable.
- **Partial sample:** when pairs were left out, the comparison's baseline values, `baseline_mean` and the baseline grade, can differ from the baseline scenario's own results, which use all its runs: in the example, 10 s and A against 55 s and D. Such comparisons carry `is_partial_sample`, shown as the tag "Based on 1 of 3 matched runs: may differ from the scenario's own values"; `pair_count` holds the number of pairs in the set. When every pair is used, the values are identical and there is no tag.
- **HCM results** have no runs: the change is the plain difference, with no pairs and no standard deviation.

### 12.5 Input origins

`input_origins` are read from the inputs, not supplied by hand:

| Input | Origin |
| --- | --- |
| Demand | `SimulationDemand.source`: `rcrc` → observed; `synthetic`, `forecast` → `modelled_assumption`. Demand that is **allocated** (`is_allocated`: part of a shared-lane detector count, split between movements) or **imputed** (`is_imputed`: an estimated count for a detector that did not report) or **share-estimated** (`is_share_estimated`: a movement no detector counts) also adds `modelled_assumption`, whatever its source |
| Signal timing | `SignalProgram.source`: `observed` → observed; otherwise `modelled_assumption` (section 9.8) |
| Lane geometry | `modelled_assumption` (`GEOMETRY_INPUT_ORIGIN`): widths and storage lengths are SUMO defaults or modeled values |

Simulation results add `simulated`; HCM results add `modelled_assumption` for the HCM default factors (`HCM_DEFAULTS_INPUT_ORIGIN`). A comparison carries the origins of both scenarios.

**Which demand records a result uses:** those of its own approach whose interval overlaps the result's interval. A lane, lane-group, movement or approach result uses its approach's records; an intersection result uses every approach's. Example: in 08:00–08:15 the East shared-lane count was split and North was measured in full, so East's results carry `modelled_assumption` from the demand and North's do not. The approach is the unit because a split changes how traffic spreads over all the lanes of that approach. A whole-period result uses every interval it covers. An approach without demand records in an interval adds no demand origin. A demand record whose movement is unknown is rejected.

While lane geometry is a `modelled_assumption`, every result already carries `modelled_assumption`, so the demand markers change the label only once surveyed geometry is used.

### 12.6 Checking the runs of a comparison

Before comparing, the engine checks the `ReplicationSet` against its `SimulationRun` and `Scenario` records and stops with an error if:

- the two runs of a pair used different seeds, or two pairs used the same seed;
- a run is not `completed`, or belongs to the wrong scenario;
- the intervention scenario does not reference the baseline (`reference_scenario_id`);
- the runs differ in network version, SUMO version, step length, mapping version (`mapping_version`) or demand (`demand_sha256`);
- the two runs of a pair used different route files (`route_file_sha256`): with the same seed and demand, both scenarios of a pair plan exactly the same departures; route files differ only between pairs, which use different seeds;
- the two scenarios cover different time windows (`start_time`, `end_time`, `time_context`);
- the comparison's labels, meaning the baseline scenario, intervention scenario and replication set, differ from those of the `ReplicationSet` it is calculated from, or, for a simulation level-of-service comparison, from those of its delay comparison;

A wrong pairing would produce a convincing but false comparison.

## 13. Input and measurement contracts

What the engine expects from the components that prepare its inputs: network mapping, demand transformation, SUMO runs and output adapters. Items marked *to be built* are agreed but not implemented, because their inputs do not exist.

### 13.1 Queue length: lanes and approaches

- **Lanes and movements** report the queue of each lane over the lane's own section, its lane chain `LaneMapping.sumo_lane_ids`: which lane is full, turn-bay and slip queues, storage ratio.
- **Approaches and the intersection** report the **full queue over the whole upstream zone** (section 1.3): how far back the queue reaches. Beyond a lane chain several lanes merge, so a vehicle queued there belongs to the approach but to no single Jaadah lane. Example: on West the lane sections are 95 m long while the zone is 450 m; a queue reaching 250 m back is reported as 250 m on the approach.
- A lane whose queue is near the end of its section is `unavailable`, with the reason "the queue is near the end of this lane's section and may continue beyond it; see the approach queue"; so is its storage ratio (section 6.8).
- An approach whose queue is near the end of its zone is `unavailable`, with its delay and queue duration (section 13.7). The approach's slips are measured to the zone end too, so a slip queue that fills its lane does not make the approach unavailable on its own.
- Each lane's section, its queue and whether the queue came near the section end are measured from vehicle positions, as [KPI measurements](kpi_measurements.md) section 5 describes.
- The full-zone queue per approach and cycle is measured from vehicle positions (`ApproachCycleQueueRecord`, [KPI measurements](kpi_measurements.md), section 5.6).

### 13.2 Uncontrolled right-turn slips

All three slips, S→E `MOV_S_E_BYPASS`, W→S `MOV_W_S_SLIP` and N→W `MOV_N_W_SLIP`, are in the KPIs, as sections 1.2 and 11.3 describe.

### 13.3 Movement attributes

- The authoritative `MovementAttributes` of the nine KPI movements are stored in `network_mappings.json`, next to the movements and lanes, and checked by the mapping validator; U-turn, tunnel and ramp movements have none.
- `MOV_S_W` is a **left** turn, signalized and protected, since South's phase serves no opposing traffic. The SUMO connection's direction, `dir="s"`, is a label derived from the angle; it does not change how SUMO moves vehicles and is not changed. As a left turn, South's HCM saturation flow is about 3 % lower than as a through movement: a left-turn factor of 1/1.05, and a lane utilization of 0.971 instead of 0.952 for two lanes. The classification is to be checked against the measured saturation flow of those lanes once that calibration KPI exists.

### 13.4 Initial HCM queue

The HCM delay chain starts at the start of the warm-up with no initial queue and reports only the analysis intervals (section 10.2). The warm-up is a whole number of 15-minute intervals, and demand records cover the warm-up as well as the analysis period.

### 13.5 Equivalent inputs between compared scenarios

A comparison is valid only when baseline and intervention differ in the intervention alone. Besides the checks of section 12.6:

- the two scenarios cover the same time window (`start_time`, `end_time`, `time_context`);
- every run records the mapping version, the demand fingerprint and the route-file fingerprint it used (`SimulationRun`); mapping and demand are the same for every run of a replication set, and the route file is the same within each pair;
- baseline and intervention therefore use **one demand file, generated once and reused**: a demand file regenerated for each scenario with different demand IDs has a different fingerprint, even when the counts are identical.

These are checked by `check_replication_set` (section 12.6).

### 13.6 Vehicles, demand and signal timing

- **A vehicle's movement** is found through the SUMO demand manifest (`vehicle_id` → `demand_id`) and the demand file (`demand_id` → `SimulationDemand`), never by parsing vehicle IDs. The same lookup gives `is_allocated` and `is_imputed` for every vehicle (section 12.5).
- **Demand for capacity equals simulated demand:** each movement's demand is simulated on its main route; through counts are not split into ramp or U-turn routes, so the demand v of section 9.7 is exactly what is simulated at each stop line. For the same reason no vehicle crosses the intersection twice in the current demand.
- **Signal timing has one source:** the `SignalProgram` of a run is built from the signal program in the SUMO network file, so that SUMO and the HCM calculation use the same greens.
- **Incomplete passages are found from zone entry:** the output adapter records an `IncompletePassage` for every vehicle that entered the measurement zone during the analysis period and had not left it when the run ended (section 7.4). Selecting vehicles by their planned stop-line time is not equivalent: a vehicle can enter the zone before the end of the analysis period but be planned to reach the stop line after it.

### 13.7 Approaches whose traffic is not fully measured

SUMO creates a vehicle at the network edge only when there is a safe gap; otherwise the vehicle waits outside the network, which is insertion delay. That waiting is not control delay, since it happens before the vehicle exists in the simulation, and is not added to it. Measured values of an approach are not valid when its traffic was held back before the zone, which the measurements show in two ways:

| Condition | Measured by | Unavailable for the approach, its movements and lanes, in that interval | Reason |
| --- | --- | --- | --- |
| The queue was near the end of the measurement zone | `ApproachCycleQueueRecord.reaches_zone_end` | measured control delay, queue duration, queue length | "the queue is near the end of the measurement zone and may continue beyond it; delay before the zone is not measured" |
| Vehicles could not enter the network before the run ended | `UninsertedVehicle`, by the interval of its planned stop-line time | measured control delay, queue duration, queue length, throughput | "N vehicle(s) could not enter the network before the run ended" |

- Every route starts before its zone, so a queue reaching the edge of the modeled network passes the zone end first; the zone-end flag covers the case without a separate insertion-delay threshold.
- Throughput is not affected by the zone end: the vehicles served at the stop line are still counted correctly. It is affected by vehicles that never entered, which were never served.
- When both conditions apply to one approach and interval, the reason gives both, never-entered first: "3 vehicle(s) could not enter the network before the run ended; the queue is near the end of the measurement zone and may continue beyond it; delay before the zone is not measured".
- The intersection follows through the roll-up (section 11.4); other approaches and the HCM results are not affected.
- The measurements are described in [KPI measurements](kpi_measurements.md), sections 2.7 and 5.6.

### 13.8 Demand close to capacity

Stop-line counts count vehicles as they are served: in an overloaded interval fewer vehicles are counted than arrived, so a demand built from them is too low near capacity. This applies to the RCRC demand: calibration found that at the West approach's busiest hours the counted traffic exceeds the fixed plan's capacity (`calibration.md`, limitation 1). It is not corrected; recorded as a limitation (section 14) and as an open issue.

## 14. Limitations

- **Served volume:** stop-line counts are vehicles served, not vehicles arriving, so in oversaturated periods the RCRC demand is underestimated and simulated queues, delays and v/c ratios are lower than real ones (section 13.8).
- **Random arrivals:** platoons from upstream signals are not represented, consistent with arrival type 3 in the HCM delay (section 10.1). The nearest signals are 1.3–2.1 km away.
- **Driving behavior:** SUMO's default driver settings, accepted by calibration against the RCRC counts at site 1444 (`calibration.md`); delays and queues themselves were not observed, so they are simulation outputs, not validated measurements.
- **Instantaneous lane changes:** no lane-change duration is set, so a vehicle never blocks two lanes while changing lanes.
- **Passenger cars only:** no heavy vehicles or buses (section 9.9).
- **Signal patterns:** one green per movement and cycle; permitted left turns, several greens per cycle and greens lasting the whole cycle have no HCM delay, as sections 9.3, 9.5 and 10.1 describe. Plans with overlapping phases, where a movement stays green from one phase into the next, are rejected when the signal program is built, as [KPI measurements](kpi_measurements.md) section 3.1 describes.
- **Modeled geometry:** lane widths are SUMO's 3.2 m default and storage lengths are not known, so every result carries `modelled_assumption` and storage ratios are `unavailable`. When storage lengths are added, only lanes that end near the stop line get one (section 6.5); approach and intersection storage ratios stay `unavailable`.
- **Modeled signal timing:** the baseline signal program was built for the simulation, not taken from the controller (section 9.8).
- **Demand assumptions:** demand comes from the RCRC detector counts; shared-lane counts are split by an assumed method (`is_allocated`), movements no detector counts use assumed shares (`is_share_estimated`), and missing counts are estimated (`is_imputed`). All three are labeled `modelled_assumption`, as section 12.5 describes.
- **Historical analysis** (section 17): public holidays count as ordinary days of their weekday; only the last 7, 30 or 90 days can be chosen, because the page reads files made in advance and a free date range would need the results calculated on request; all stored days are held in memory while the page files are built, about 51 MB a day, as 17.10 notes; days whose missing counts cannot be estimated are not stored, as 17.1 notes; anomaly days are not marked.

## 15. Difficulties

The decisions that were hardest to make, what made each difficult, and what was decided.

| Topic | Difficulty | Decision |
| --- | --- | --- |
| Shared left-through lanes | A shared lane's demand cannot be split between its movements by measurement, yet capacity depends on it. Equal flow ratios across lanes put too many left turners in the shared lane when they are few | HCM 7th Chapter 31 lane-choice procedure, plus a physical rule: no lane group carries more of a movement than its demand (section 9.4) |
| Residual queues between intervals | Each 15-minute interval could be treated alone (simple) or as a chain carrying leftover queues (correct when overloaded, more complex) | Full multiple-period analysis with d3 and initial-queue d1 (section 10.2) |
| HCM 6th to 7th edition | The switch after most values were chosen required re-checking every factor | All values verified against the 7th edition; North's three-lane left utilization became 0.971, and groups with more lanes than listed take the smallest value |
| Combining queues over runs | Taking each run's longest lane gives a higher value that no lane has; averaging each lane first names one real lane | Lanes first, then the longest lane (section 12.3) |
| Baseline versus intervention | Comparing the two means hides the effect behind the variation between seeds | Paired differences over matched seeds, with LOS graded from the same pairs and a partial-sample tag (section 12.4) |
| Runs without vehicles | Counting them as zero delay seemed natural but would lower the mean and widen the spread | Left out; a mean over no vehicles does not exist (section 12.1) |
| Unsupported signal patterns | Several greens per cycle are a normal intervention design, but the HCM delay used here assumes one | Capacity kept, HCM delay and Xc `unavailable` until supported (section 9.5) |
| Queue measurement area | Lane sections are 85–395 m long (85–119 m except on East), the zones 388–500 m; a lane's queue cannot be followed beyond the point where lanes merge | Full-zone queue per approach, per-lane queues on the chains (section 13.1) |
| Queues longer than measured | A value known to be too low could be shown as a minimum, but a minimum looks like a result and is easily compared as one | Every result is valid or `unavailable` with its reason; no minimum values (sections 6.8 and 13.7) |
| Vehicles waiting to enter | Their waiting is real but happens outside the simulation and is not control delay | Not added to delay; the approach is `unavailable` when its queue is near the zone end or vehicles never entered (section 13.7) |

## 16. The KPIs of one run

Implemented in `backend/analytics/service.py`, outside the engine: it reads the files of one finished run, calls `jaadah/kpi_inputs/` and the engine, and writes the results.

From the repository root, after a run of `simulation/scripts/run_baseline.py`:

```powershell
python -m backend.analytics.service simulation/outputs/baseline_runs/<run-id>
```

| Option | Meaning |
| --- | --- |
| `--scenario` | Folder name of the scenario in the frontend data; default `baseline`, as for the playback files |
| `--out` | The folder to write the results to; default `frontend/public/data/<intersection>/<scenario>/`, next to the run's playback files (`run.json`) |
| `--from`, `--to` | A time window: only its 15-minute intervals are calculated (section 16.5); for example `--from 2026-10-27T10:00:00+03:00 --to 2026-10-27T10:15:00+03:00` |
| `--provisional` | The window's last interval leaves out vehicles still in their zone (section 16.5) |

With `--from` and `--to`, the results are merged into the folder's existing files of the same run (section 16.4).

### 16.1 Inputs

The run folder written by `run_baseline.py`, described in [Simulation integration](simulation_integration.md):

| File | Used for |
| --- | --- |
| `summary.json` | the `SimulationRun` (run, scenario, seed, step length, mapping version, status) and the run window |
| `run/raw/fcd.xml`, `run/raw/tripinfo.xml` | the measurement records ([KPI measurements](kpi_measurements.md)) |
| `demand/demand_manifest.json`, `demand/demand_demand.json` | each vehicle's movement, and the demand of the HCM results |

The network and its mapping are the repository's (`data/processed/road_network/`). The FCD spacing given to the measurements is the run's `step_length_s`, because the runner writes FCD at every simulation step.

### 16.2 Checks

- Only a run with status `completed` gives KPIs. A failed run gives none, and the error says so, so a failed run is never shown with values.
- The run's `mapping_version` must equal the repository mapping's: zones, lanes and routes must be the ones the run was made with.

### 16.3 Results

One `KpiResult` per KPI, element and 15-minute interval of the analysis period, and the queue length and storage ratio also over the whole analysis period, as the 95th-percentile cycle queue of section 6.4:

| Method | KPI | Levels |
| --- | --- | --- |
| Simulation | control delay, level of service, queue duration, throughput | movement, approach, intersection |
| Simulation | queue length (m and veh), queue storage ratio | lane, movement, approach, intersection |
| HCM | control delay, level of service, volume-to-capacity ratio | movement, approach, intersection (Xc for the intersection) |
| HCM | capacity | movement, approach |
| HCM | saturation flow rate | movement |

- **Whole-period results** have the whole analysis period as their interval, for example 08:00–09:00, so a view of 15-minute values must select results by their interval. When the analysis period is a single interval, the whole-period values are not reported separately: that interval's results already cover it.
- The blocked approaches of section 13.7 are built from the run's records and passed to delay, throughput and queues; over the whole period, an approach blocked in any interval is blocked.
- The HCM delay chain starts at the start of the warm-up (section 13.4); only the analysis intervals are reported.
- The uncontrolled slips have no HCM results: their HCM KPIs are `not_applicable`.
- A movement value taken from a shared lane or lane group names it (`measured_on_lane_id`, `measured_on_lane_group_id`).
- The results of one run are combined as a set of one run (section 12.1): `run_ids` lists the run for simulation results and is empty for HCM results.

### 16.4 Output

Two files, each holding the run it belongs to and results in the dashboard form of `data_models.md` section 6.8, with the computed fields:

| File | Results |
| --- | --- |
| `kpis.json` | What the current-traffic page shows: one result per KPI, element and 15-minute interval, for movements, approaches and the intersection. Control delay and level of service are the measured ones; queue length is in meters; queue storage ratio is left out (section 6.5) |
| `kpis_all.json` | Every result of section 16.3, including the HCM delay and level of service, queues in vehicles, queue storage ratio, lane results and whole-period queues |

The page looks results up by KPI name and interval start, so `kpis.json` must not hold two results with the same KPI, element and interval start: the HCM delay would replace the measured one, a queue in vehicles one in meters, and a whole-period queue the first interval's.

```json
{
  "run_id": "RUN_BASELINE_20261027T0800-0900_S42",
  "scenario_id": "SCN_BASELINE_20261027T0800",
  "provisional_interval_start": null,
  "results": [ { "kpi": "control_delay", "level": "movement", "movement_id": "MOV_S_W", "...": "..." } ]
}
```

`run_id` matches the `run_id` of `run.json` in the same folder, so the frontend can check that the KPIs and the playback belong to the same run. `provisional_interval_start` is the start of the interval whose values are provisional (section 16.5), or `null` when none is; the page marks that interval's results.

**Merging.** `write_kpis(..., merge=True)` adds a time window's results to the files of the same run instead of replacing them, so a live update keeps the earlier part of the day: a result with the same KPI, method, unit, element and interval replaces the old one, and the others are kept. Files of another run are replaced. Without `merge`, the files hold exactly the results given. Results use canonical identifiers only (`INT_001`, `APP_S`, `MOV_S_W`, `LANE_S_1`), never SUMO lane or edge IDs.

### 16.5 A time window and the provisional interval

The live update loop simulates 15 minutes at a time and needs only the newest intervals, not the whole day again. `calculate_kpis` and `calculate_run_kpis` therefore take an optional **time window** (`time_window`, an `AnalysisInterval`):

- The window starts and ends on the analysis period's 15-minute boundaries; any other window is refused.
- Only the window's intervals get results, and each is **the same as in a calculation of the whole period**, from the same measurements. The tests check this on hand-made measurements and on a SUMO run.
- The HCM delay chain still starts at the warm-up start, so the window's first interval keeps the initial queue it inherits (section 13.4); only the window's intervals are reported.
- The whole-period queues (section 6.4) are given only when the window covers the whole analysis period: a percentile over part of a day is not the period's value.
- Without a window, the results are those of sections 16.3 and 17, unchanged.

**The provisional interval.** At an update, vehicles that entered their zone in the newest interval are still driving, so under section 7.4 its delay and queue duration would always be unavailable. With `provisional`, the window's last interval leaves those vehicles out:

- its delay and queue duration come from the vehicles that have finished. They tend to be **low**: the vehicles that finish first are the least delayed, and those still waiting are the most delayed. The values become final at the next update;
- when none has finished, they are `unavailable`: "no vehicle that arrived in this interval has finished its passage yet";
- a vehicle due to depart in the last 60 s before the simulation stopped, `RECENT_DEPARTURE_S` before `simulated_until`, the live loop's segment end, and not yet in the network does not block its approach (section 13.7): it has not entered *yet*, and may enter at the next update. A vehicle that has waited longer was held back by traffic, for example by a queue that reached the network's edge, so its approach stays blocked: its delay cannot be measured, and leaving it out would show a value that misses it. When the interval is calculated again as final, any vehicle that still has not entered blocks it, as in every interval;
- blocked approaches (section 13.7) otherwise stay unavailable, as in every interval;
- every earlier interval keeps the rule of section 7.4.

**FCD of the end of a run.** The live loop measures only the last 45 minutes of its chain, through `RunFiles.fcd_start_s`, as [Live update loop](live_update_loop.md) section 4 describes. A vehicle already inside its zone in that FCD's first timestep entered before it and belongs to an earlier interval, so it is left out instead of being an error; anywhere else, a vehicle first seen inside its zone is still an error. Cycles that start before the FCD does get no cycle queue record, because they were not watched whole, so an interval before the FCD has unavailable queues rather than measured zeros. With 45 minutes for the two intervals reported, the results are the same as from the whole chain's FCD.

The loop asks for the previous and the newest interval at each update, so a provisional interval is calculated again once its vehicles have finished, and its values become final. `write_kpis` names the newest interval in `provisional_interval_start`, merges the window's results into the day's files (section 16.4), and the page marks that interval as provisional. Example: at 10:30 the window is 10:00–10:30; 10:00–10:15 is final and 10:15–10:30 provisional.

## 17. Historical performance analysis

The Traffic Patterns & Trends page shows how the intersection performed over the last 7, 30 or 90 days, for all days, weekdays or weekends. Its values come from simulating whole days and combining their measurements with the engine's own rules, so a day, a week and a 15-minute interval follow the same definitions.

```text
RCRC traffic feed (site 1444)
   │  simulation/scripts/run_history.py   one SUMO run per day, 00:00–24:00
   ▼
data/history/<date>.json.gz               the day's measurements (17.3); the 4 GB FCD is deleted
   │  backend/analytics/trends.py         combine any days and times of day (17.4–17.7)
   ▼
backend/analytics/trends_page.py          the page's parts (17.8)
   ▼
frontend/public/data/INT_001/history/trends_<days>d_<day type>.json   9 files (17.10)
```

Commands, from the repository root:

```powershell
python -m uvicorn traffic_source.rcrc_replay.server:app --port 8002     # the RCRC traffic feed, in one terminal
python simulation/scripts/run_history.py --first-day 2026-07-14  # the days, in another
python -m backend.analytics.trends_page                       # the 9 page files
```

Each night the same two commands store the day that has just finished and rebuild the files (17.11).

### 17.1 Which days are simulated

- **Whole days**, 00:00–24:00 Riyadh time, each as one continuous run with 15 minutes of warm-up before and clearance after, from 23:45 to 00:15 the next day. A period and a day type are made of calendar days, and the heatmap needs every hour.
- **One fixed seed for every day,** 42. Like current and forecast simulations, historical ones use one fixed seed; several matched seeds are used only to compare scenarios (section 12). A stored day can therefore always be rebuilt identically.
- **Every day the source has released, and no later day.** The history starts on 14 Jul 2026, the first day whose warm-up, from 23:45 the day before, is inside the RCRC report, and ends on the last day whose whole run window, to 00:15 the next day, the source has delivered. For the RCRC source, "delivered" is also capped at the demo clock, the real time minus the replay offset of 13 weeks in `ReplayConfig`, so the last day is the day before the demo's current day even when the feed was started with another offset, as for calibration; the runner then says so in its output. The current day and later ones are never run, and a later day asked for is reported as not released, not as a failure. The history then grows by one day each night, as 17.11 describes.
- **One demand source per history.** The history uses the RCRC source and never mixes sources: a trend that switched from synthetic to observed days would show a change caused by the data, not by the traffic. The runner refuses to add days of another source to the folder, and the page builder refuses stored days from more than one source (`source_of` in `history.py`).
- **Missing counts are estimated with the demand transformation's existing rules** of [Traffic demand transformation](traffic_demand_transformation.md): from a neighboring detector, else from the same time slot and day type on earlier days, adjusted to the hour before the gap, for gaps up to 75 minutes, `MAX_GAP_INTERVALS`, the limit of every run other than the live loop. Results built on estimated demand are labeled `modelled_assumption`, as section 12.5 describes. A day these rules cannot complete fails and is reported: a gap longer than 75 minutes, or a time slot with fewer than 3 earlier values of its day type, as in the report's first weeks and on the Friday and Saturday afternoons when the site's detectors are often silent. The live loop's estimate of longer gaps is not used: the live page shows those intervals as "No detector data" and uses the estimate only to keep its queues right after an outage, while Traffic Patterns & Trends would show them as traffic.
- **Cost of one day**, measured on 19 Aug 2026 with a full day of RCRC demand: 37.7 minutes for the SUMO run and reading its FCD. The 44 days from 14 Jul to 26 Aug take about 28 hours; a batch can be stopped and started again, as below.
- A day already stored is skipped, so a batch can be restarted with the same dates; a finished run whose day was not stored is read again instead of simulated again; a day that fails is reported and the batch continues, and nothing partial is stored.

### 17.2 Measurements first, KPIs later

Reading a day's FCD takes a large part of a day's run; calculating the KPIs from what it produces takes seconds. `service.py` therefore has two steps: `collect_measurements`, from FCD to measurement records, and `calculate_kpis`, from records to results. `calculate_run_kpis` still does both, and gives the same results as before the split. Both steps refuse a run that did not complete: stored or supplied measurements reach `calculate_kpis` and `prepare_day` without the first step, so the rule "only a completed run has KPIs" is checked again where the calculation starts.

`RunCalculation.parts()` returns the measured building blocks of every 15-minute interval before they become results: each movement's delays **with the number of vehicles behind each mean**, its throughput, each lane's and approach's largest cycle queue, and the blocked approaches (section 13.7). The published results and the historical analysis start from this one calculation, so their rules cannot drift apart.

### 17.3 The measurement store

`backend/analytics/history.py` keeps one compressed file per day in `data/history/` (4.0 MB for 19 Aug 2026 with RCRC demand, so about 175 MB for 44 days; ignored by git):

- **Only measurements** are stored: vehicle passages, incomplete passages, vehicles not entered, lane and approach cycle queues, demand and the run's record. KPI results are never stored: they are calculated from these, and storing both would keep two copies of the same facts.
- **Whole days only**: a run whose analysis period is not exactly 00:00–24:00 Riyadh time is refused.
- A file is written under a temporary name and renamed when complete, so a stopped run never leaves half a day; a stored day is never overwritten.
- Every file carries a format version; a file of another version is refused rather than read wrongly. A day measured with another network-mapping version is refused when its KPIs are calculated, as for a run folder.
- The computed demand fields `is_allocated`, `is_imputed` and `is_share_estimated` are not saved; they are recalculated when a day is loaded.

### 17.4 Combining days and times of day

`period_values(days, slots)` in `trends.py` combines any selection: a set of days, and a set of the day's 96 fifteen-minute slots: all of them, one hour such as 17:00–18:00, or one slot such as 07:30–07:45. Each KPI keeps the rule it has for approaches (section 11), so a day is combined the way an approach is:

| KPI | Over a selection | Why |
| --- | --- | --- |
| Control delay, queue duration | Mean over every vehicle that arrived: the interval means weighted by their vehicles | A plain mean of intervals lets a quiet interval count as much as a busy one |
| Level of service | Graded from the combined delay | Letters are never averaged |
| Throughput | Mean hourly flow of the selected intervals | All intervals are 15 minutes long |
| Queue length, storage ratio | 95th-percentile cycle queue of all the selected cycles pooled (section 6.4) | The same rule as the whole-period queue of one run |
| Volume-to-capacity ratio | The highest single 15-minute value, with its interval and, for a movement, the shared lane group that interval was measured on (`data_models.md` section 6.7) | v/c is never averaged; the shared lane group can change from interval to interval with the flow assignment |

Worked example, East through in the 07:30 slot: on day A two cars lose 20 s and 40 s, on day B one car loses 60 s.

| KPI | Result | Not |
| --- | --- | --- |
| Delay | (20 + 40 + 60) / 3 = **40 s**, LOS D | (30 + 60) / 2 = 45 s, the mean of the day means |
| Throughput | (8 + 4) / 2 = **6 veh/h** | |
| v/c, North left (100 vehicles on day A, 200 on day B; capacity 658.9 veh/h) | **1.21 on day B, 07:30–07:45** | the average of 0.61 and 1.21 |

### 17.5 Missing data

A value is shown only when it cannot be wrong. The gaps in a simulation are not random: when the engine cannot measure something, it is usually because traffic was at its worst, with a queue longer than the stretch measured. Leaving such intervals out would make the result look better than it was.

- **Delay, level of service, queue duration and throughput are strict**: one unavailable interval in the selection makes the selection unavailable, with that interval's reason. A missing interval's delay could be anything, so no value without it can be shown, and no "at most X % worse" can be given either: delay has no upper limit.
- **Queues use the percentile rule**, which is exact. A cycle cut off at the end of what was measured is at least as long as the stretch, so cut-off cycles sort to the top; the 95th percentile is unavailable only when the cycle at its rank is one of them. Example: 720 cycles, rank 684. With 30 cut-off cycles, at positions 691–720, cycle 684 is a measured one and its value is exact, because the unknown cycles are certainly longer. With 40, at positions 681–720, cycle 684 is cut off and the queue is unavailable. A day with no cycle record at all for a lane or approach counts as no cycles in its intervals, so the queue is unavailable, as for that day alone.
- **Intervals with no vehicles are left out**: an empty interval is not missing data.
- **Example.** When an approach's queue is near the end of its measurement zone in one interval, that approach's and the intersection's delay are unavailable for the interval, and so for every day, week or time window that includes it; the other approaches are unaffected.

### 17.6 Coverage of a period

A period ends on the latest stored day: "30 days" are the 30 days up to it. Its results are produced only when:

1. at least **80 %** of its days of the selected day type are stored (`HISTORY_MIN_DAY_SHARE`), and
2. every weekday of the selected day type appears at least once.

Otherwise the page receives `available: false` and the reason, such as "not enough data: 14 of 30 days are stored (at least 24 are needed)" or "not enough data: no Thursday is stored in the period".

| View | Rule in practice |
| --- | --- |
| 7 days | Complete: 7 days, one of each weekday (6 of 7 is 86 %, but the weekday rule stops it) |
| 30 days, all days | At least 24 days, every weekday present |
| 30 days, weekends | At least 7 of 8 weekend days, or 8 of 9 (80 % rounded up), Friday and Saturday both present |

Days go missing for reasons unrelated to traffic, such as a run that failed or a day RCRC did not send, so a share of them makes a result less certain but not systematically better. What they can change is the weekday mix, since Thursday evenings and Sunday mornings differ from midweek, which the second rule protects; it also keeps every heatmap column filled. **80 % is a project choice, not a value from a standard**; it is defined once, in `parameters.py`.

**Weekdays are Sunday to Thursday; weekends are Friday and Saturday**, Saudi Arabia's official weekend.

### 17.7 Peaks

| Tile | Definition | Why |
| --- | --- | --- |
| Peak congestion window | The 15-minute slot of the day with the highest delay, each slot combined over all the period's days (vehicle-weighted) | It answers "when is it usually congested?": one bad day does not move it |
| Peak v/c | The highest single 15-minute value, with its date and time | It answers "was capacity exceeded, and when?"; v/c is never averaged |

The two can point to different times; they answer different questions. The peak window is **unavailable when any slot's delay is unavailable**, because that slot could be the peak (17.5).

For an approach that is never congested, delay is almost the same in every slot: at a fixed-time signal a vehicle waits for the red whatever the demand. Its peak window is then the slot with marginally the most delay, which can fall at night, not a congestion period.

### 17.8 The page's parts

`build_trends(stored, days, day_type)` in `trends_page.py` builds the shape agreed in `frontend/src/services/trendsService.js`:

| Part | Content |
| --- | --- |
| `period` | Dates, `daysExpected`, `daysUsed`, `missingDays`, for the "based on 27 of 30 days" label |
| `views` | For the intersection (`all`) and each approach: summary, trend, weekday/weekend pair and heatmap, so the page's approach filter needs no calculation |
| Summary | Delay, LOS, throughput, the worst movement's 95th-percentile queue with its storage ratio, peak v/c and the peak window (17.7). The worst queue is unknown when any movement's queue is unavailable; the reason names those movements in words ("South left, North right (slip lane)") |
| Trend | One value per day for delay, queue, throughput and v/c; a day that is not stored appears as `unavailable` with its reason. Reference lines at the LOS thresholds (section 3.2) and at v/c 1.0 |
| Weekday / weekend | Each KPI over the period's weekdays and over its weekends, each side with its own coverage check |
| Heatmap | LOS and delay per weekday and hour; cells outside the selected day type are `unavailable` ("not part of the selected day type") |
| LOS distribution | The share of 15-minute intervals at each grade, **plus the share whose grade is unavailable** |
| Breakdown | Every KPI for approaches, movements and the intersection, for the whole day and for each of the 24 hours |

- **No comparison with a previous period.** The network and signal timing do not change between periods, so a change would only reflect demand, which the daily trend already shows day by day; and a 30-day comparison would need 60 days of history.
- **The LOS distribution shows unavailable intervals as their own share** rather than leaving them out. On 22 Oct the intersection had 5 unavailable intervals of 96: leaving them out would scale up the known grades, although the missing ones were almost certainly F. Intervals with no vehicles have no grade and are not counted.
- **Not produced here:** recurring alerts and threshold windows, the recurring-problem detection of backlog items 24–25, which can run on the stored measurements; and anomaly days, so `anomalies` is empty.
- **The page opens on 7 days, the most recent week, or on 30 days when that week has a gap.** A 7-day view needs all 7 days, so a single day that could not be estimated, a Friday say, makes it unavailable. A 30-day view still has data when a day is missing: it needs at least 24 of its 30 days, with every weekday present at least once, as 17.6 describes. Only the opening view falls back; a 7-day view chosen later shows its "not enough data" reason. Until 24 days are stored, the 30-day view shows that reason too; the 90-day view needs at least 72 stored days. The recurring-alert and threshold panels say "Not available yet" rather than showing sample values.

### 17.9 Results that combine days

Every value is a `KpiResult` with `run_combination` set to `days`, as in `data_models.md` section 6.6: its runs are different days, one run per day, so it has no standard deviation, because day-to-day variation is not seed uncertainty, and its `replication_count` is 1. All belong to the history scenario `SCN_HISTORY_BASELINE`.

- A period value's interval is the whole period, from the first day's 00:00 to the day after the last; a trend point's is its day.
- A peak v/c result's interval is the 15 minutes the peak was in.
- A heatmap cell's interval runs from its hour on the first of its weekdays to the end of that hour on the last.
- Simulation results list the runs of the days they combine; HCM results have no runs.

### 17.10 Output files

`python -m backend.analytics.trends_page` writes one file per period and day type to `frontend/public/data/<intersection>/history/`:

```text
trends_7d_all.json    trends_7d_weekdays.json    trends_7d_weekends.json
trends_30d_all.json   trends_30d_weekdays.json   trends_30d_weekends.json
trends_90d_all.json   trends_90d_weekdays.json   trends_90d_weekends.json
```

A period without enough days still gets its file, holding `available: false` and the reason.

- **The files are not in git.** They are built from RCRC data, which is never committed, so each computer that runs the history builds them; they stay in the working tree, ignored by git (`.gitignore` excludes `frontend/public/data/*/history/`, as it does `data/history/`). A site without them shows "No traffic history has been built yet." `vite build` copies `frontend/public/` into `dist/`, so a build made on the history computer contains these RCRC-derived files: `dist/` is ignored by git too, but a build that is shared or deployed carries them.
- **Memory.** Building the files keeps every prepared day in memory. A prepared day keeps its per-interval parts but releases its raw vehicle passages, which nothing needs afterwards: 51 MB a day instead of 210 MB on 19 Aug 2026, so 44 days take about 2.2 GB and 90 days about 4.6 GB.

**The files are compact**, so their size does not grow with the number of days. The fields every result shares, `scenario_id`, `run_combination`, and `run_ids`, the runs of every day the period used, are written once, as `resultDefaults`; in each result, a field is left out when it is `null` or equal to its default. A result is unpacked by starting from `resultDefaults` and laying its own fields on top; a field still missing is `null` (`expand_result`). Results with other runs keep their own `run_ids`: a trend point keeps its day, a heatmap cell its weekday's days, and HCM results none, `[]`. For a 7-day period this halves the file, from 3.4 MB to 1.7 MB; the real 7-day files of 3–9 Nov 2026 are 1.6–1.8 MB; without it, each result would repeat the list of every day's run, about 2,500 characters in a 90-day file.

### 17.11 Storing new days

Each night, the day that has just finished is simulated and stored exactly like the past days, and the page files are rebuilt, so Traffic Patterns & Trends gains one day a night without anyone running a command.

- **The same command as the past days.** `run_history.py` with no `--last-day` runs every day up to the last day the source has fully released (17.1) and skips stored days, so the nightly run stores the new day and tries again any earlier day that failed. With the RCRC traffic feed, the last released day is the day before the demo's current day.
- **A whole-day run, not the live loop's day.** The live update loop restarts and warms up after an outage and keeps only its newest output, so its day is not one continuous run. Simulating each stored day the same way keeps a trend from mixing two methods.
- **Run at 03:00.** The day's clearance ends at 00:15 and is released then; 03:00 leaves a margin and is when the live loop starts its day. A day takes about 40 minutes to simulate (37.7 minutes for 19 Aug 2026 with RCRC demand), then the page files are rebuilt.
- **The page files are rebuilt even when a day failed.** A day whose counts cannot be estimated fails every night until the estimate changes; the days that were stored still appear.
- **Nothing is silently skipped.** The task wakes the computer, runs as soon as possible after a missed start, as when the computer was off, and runs on battery. It runs while the user is logged on, and a locked screen is enough; running it logged off would need the user's password stored with the task. If the RCRC traffic feed does not answer with status `ok`, as after a restart or without a report loaded, the script starts it and checks again for up to 60 seconds, and writes a line to the log if it never answers. Windows does not start a second copy of the task while one is running, so a long run and a nightly run never overlap.
- Output, with a line per day, is added to `data/history/nightly.log`, which Git ignores.

`simulation/scripts/nightly_history.cmd` runs both steps. To schedule it on Windows, run this once in PowerShell from the repository root:

```powershell
$action   = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$PWD\simulation\scripts\nightly_history.cmd`""
$trigger  = New-ScheduledTaskTrigger -Daily -At 3am
$settings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries `
            -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Days 3)
Register-ScheduledTask -TaskName "Jaadah trends history" -Action $action -Trigger $trigger -Settings $settings

Start-ScheduledTask -TaskName "Jaadah trends history"        # run it now
Get-Content data\history\nightly.log -Tail 20 -Wait           # follow its output
Unregister-ScheduledTask -TaskName "Jaadah trends history"   # to remove it
```

Waking for the task needs the power plan's *Allow wake timers* to be enabled, under Control Panel → Power Options → Change plan settings → Change advanced power settings → Sleep. The 3-day time limit lets a first run of many days finish. The script is started through `cmd.exe` with its path in quotes, so a repository path that contains a space works.

On macOS or Linux, the same two steps as a cron line (`crontab -e`):

```text
0 3 * * * cd /path/to/2026-GP1-9 && (.venv/bin/python simulation/scripts/run_history.py --first-day 2026-07-14; .venv/bin/python -m backend.analytics.trends_page) >> data/history/nightly.log 2>&1
```
