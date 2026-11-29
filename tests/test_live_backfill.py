"""
Filling in the timeline after a restart (simulation/live/backfill.py):
the stretches no run covers, the filler's run IDs and last interval, the
order of the earlier runs, and moving a filler's runs into live/earlier/.
None of these tests runs SUMO; the filler process is a small stand-in
script. All times are invented.
"""

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

from simulation.live.backfill import (
    DONE_FILE,
    STAGING_DIR,
    CappedSource,
    FillerJob,
    last_step,
)
from simulation.live.chain import run_id_of
from simulation.live.loop import LiveLoop, LoopSettings
from traffic_source.rcrc_replay.config import RIYADH

ROOT = Path(__file__).resolve().parents[1]
NETWORK = ROOT / "data" / "processed" / "road_network" / "jaadah_study_area.net.xml"
MAPPING = ROOT / "data" / "processed" / "road_network" / "network_mappings.json"

STEP = timedelta(minutes=15)
NOON = datetime(2026, 8, 6, 12, 0, tzinfo=RIYADH)
DAY_EPOCH = datetime(2026, 8, 6, 2, 45, tzinfo=RIYADH)


class NoSource:
    """The loop is never asked for data in these tests."""

    def fetch_latest_available_timestamp(self):
        return None


def make_loop(tmp_path, command=None) -> LiveLoop:
    return LiveLoop(NoSource(), LoopSettings(
        source="rcrc", work_root=tmp_path / "work", mapping_path=MAPPING, network_path=NETWORK,
        sumo_version="1.27.1", output_dir=tmp_path / "live", backfill_command=command,
    ))


def write_run(folder: Path, run_id: str, run_start: datetime, first: datetime, last_end: datetime) -> None:
    """A published run showing first to last_end, with a vehicle file per interval."""

    folder.mkdir(parents=True, exist_ok=True)
    analysis_start_s = int((first - run_start).total_seconds())
    analysis_end_s = int((last_end - run_start).total_seconds())
    intervals = [
        {"start_s": s, "end_s": s + 900, "file": f"vehicles_{s:06d}.json"}
        for s in range(0, analysis_end_s, 900)
    ]
    for item in intervals:
        if item["start_s"] >= analysis_start_s:
            (folder / item["file"]).write_text("{}", encoding="utf-8")
    (folder / "kpis.json").write_text(json.dumps({"run_id": run_id}), encoding="utf-8")
    run = {
        "run_id": run_id, "status": "running", "source": "live", "run_start": run_start.isoformat(),
        "analysis_start_s": analysis_start_s, "analysis_end_s": analysis_end_s, "interval_s": 900,
        "intervals": intervals, "live": {"state": "running"},
    }
    (folder / "run.json").write_text(json.dumps(run), encoding="utf-8")


def index(tmp_path):
    return json.loads((tmp_path / "live" / "earlier" / "index.json").read_text(encoding="utf-8"))["runs"]


# ============================================================
# RUN IDS, THE LAST INTERVAL, THE CAPPED SOURCE
# ============================================================

def test_a_filler_s_run_id_carries_its_tag():
    assert run_id_of(DAY_EPOCH, 42, NOON, "_B") == "RUN_LIVE_20260806T0245_R1200_B_S42"
    assert run_id_of(DAY_EPOCH, 42, NOON) == "RUN_LIVE_20260806T0245_R1200_S42"  # the loop's own


def test_a_stretch_is_simulated_one_interval_past_its_end_except_at_03_00():
    assert last_step(NOON) == NOON + STEP  # 11:45-12:00 becomes final
    three = datetime(2026, 8, 7, 3, 0, tzinfo=RIYADH)
    assert last_step(three) == three  # 03:00-03:15 would start the next day's chain


def test_the_capped_source_delivers_nothing_after_its_moment():
    class Client:
        def fetch_observations(self, start, end):
            return (start, end)

    capped = CappedSource(Client(), NOON)
    assert capped.fetch_latest_available_timestamp() == NOON
    assert capped.fetch_observations(NOON - 4 * STEP, NOON + 4 * STEP) == (NOON - 4 * STEP, NOON)


# ============================================================
# THE STRETCHES NO RUN COVERS
# ============================================================

def test_the_stretches_no_run_covers_are_found_newest_first(tmp_path):
    loop = make_loop(tmp_path)
    live = tmp_path / "live"
    yesterday = DAY_EPOCH - timedelta(days=1)
    # the live run: restarted at 12:00, showing 11:45-12:00
    write_run(live, "RUN_LIVE_20260806T0245_R1145_S42", DAY_EPOCH, NOON - STEP, NOON)
    # before it: a chain that showed 05:00-08:00 today, and one of yesterday 14:00-20:00
    write_run(live / "previous", "RUN_LIVE_20260806T0245_R0500_S42", DAY_EPOCH,
              NOON.replace(hour=5), NOON.replace(hour=8))
    write_run(live / "earlier" / "RUN_Y", "RUN_Y", yesterday,
              NOON.replace(hour=14) - timedelta(days=1), NOON.replace(hour=20) - timedelta(days=1))

    ranges = loop.publisher.missing_ranges(NOON)

    three = NOON.replace(hour=3)
    assert ranges == [
        (NOON.replace(hour=8), NOON - STEP),                                       # 08:00-11:45
        (three, NOON.replace(hour=5)),                                             # 03:00-05:00
        (NOON.replace(hour=20) - timedelta(days=1), three),                        # 20:00-03:00, split at 03:00
        (NOON - timedelta(days=1), NOON.replace(hour=14) - timedelta(days=1)),     # 12:00-14:00 yesterday
    ]


def test_nothing_is_missing_when_the_runs_cover_the_last_24_hours(tmp_path):
    loop = make_loop(tmp_path)
    live = tmp_path / "live"
    write_run(live, "RUN_LIVE_20260806T0245_S42", DAY_EPOCH, DAY_EPOCH + STEP, NOON)
    write_run(live / "previous", "RUN_LIVE_20260805T0245_S42", DAY_EPOCH - timedelta(days=1),
              DAY_EPOCH - timedelta(days=1) + STEP, DAY_EPOCH + STEP)

    assert loop.publisher.missing_ranges(NOON) == []


def test_nothing_is_looked_for_before_anything_is_published(tmp_path):
    assert make_loop(tmp_path).publisher.missing_ranges(NOON) == []


# ============================================================
# THE ORDER OF THE EARLIER RUNS, AND MOVING A FILLER'S RUNS IN
# ============================================================

def test_earlier_runs_are_ordered_by_the_moment_they_start_showing(tmp_path):
    loop = make_loop(tmp_path)
    earlier = tmp_path / "live" / "earlier"
    # the same run start (02:45), and names that sort the other way round
    write_run(earlier / "RUN_LIVE_20260806T0245_R1000_S42", "RUN_LIVE_20260806T0245_R1000_S42",
              DAY_EPOCH, NOON.replace(hour=10), NOON.replace(hour=11))
    write_run(earlier / "RUN_LIVE_20260806T0245_S42", "RUN_LIVE_20260806T0245_S42",
              DAY_EPOCH, DAY_EPOCH + STEP, NOON.replace(hour=6))

    assert [folder.name for folder in loop.publisher.earlier_runs()] == [
        "RUN_LIVE_20260806T0245_S42", "RUN_LIVE_20260806T0245_R1000_S42",
    ]


def test_a_filler_s_runs_move_into_earlier_completed_and_listed(tmp_path):
    loop = make_loop(tmp_path)
    live = tmp_path / "live"
    write_run(live, "RUN_LIVE_20260806T0245_R1145_S42", DAY_EPOCH, NOON - STEP, NOON)
    staging = live / STAGING_DIR / "00" / "live"
    # a filler that crossed 03:00: yesterday's part in its previous/, today's in its live/
    write_run(staging / "previous", "RUN_Y_B", DAY_EPOCH - timedelta(days=1),
              NOON.replace(hour=20) - timedelta(days=1), DAY_EPOCH + STEP)
    write_run(staging, "RUN_T_B", DAY_EPOCH, DAY_EPOCH + STEP, NOON - STEP)

    moved = loop.publisher.register_backfill(staging, NOON)

    assert moved == ["RUN_Y_B", "RUN_T_B"]
    assert index(tmp_path) == ["RUN_Y_B", "RUN_T_B"]
    for run_id in moved:
        run = json.loads((live / "earlier" / run_id / "run.json").read_text(encoding="utf-8"))
        assert run["status"] == "completed"
        files = {path.name for path in (live / "earlier" / run_id).iterdir()}
        assert {"run.json", "kpis.json"} <= files and not (live / "earlier" / run_id / "previous").exists()
    assert loop.publisher.missing_ranges(NOON) == [
        (NOON - timedelta(days=1), NOON.replace(hour=20) - timedelta(days=1)),
    ]
    # the live run is untouched
    assert loop.publisher.published_run_id() == "RUN_LIVE_20260806T0245_R1145_S42"


def test_a_filler_s_run_older_than_24_hours_is_trimmed_as_it_moves_in(tmp_path):
    loop = make_loop(tmp_path)
    live = tmp_path / "live"
    write_run(live, "RUN_LIVE_20260806T0245_R1145_S42", DAY_EPOCH, NOON - STEP, NOON)
    staging = live / STAGING_DIR / "00" / "live"
    write_run(staging, "RUN_OLD_B", DAY_EPOCH - timedelta(days=1),
              NOON - timedelta(days=1, hours=2), NOON - timedelta(days=1) + 2 * STEP)

    loop.publisher.register_backfill(staging, NOON)

    run = json.loads((live / "earlier" / "RUN_OLD_B" / "run.json").read_text(encoding="utf-8"))
    first = datetime.fromisoformat(run["run_start"]) + timedelta(seconds=run["analysis_start_s"])
    assert first == NOON - timedelta(days=1)  # only the last 24 hours are kept


# ============================================================
# THE LOOP AND ITS FILLER
# ============================================================

STAND_IN = '''
import json, sys
from pathlib import Path
args = sys.argv[1:]
out = Path(args[args.index("--out") + 1])
ranges = [(args[i + 1], args[i + 2]) for i, a in enumerate(args) if a == "--range"]
(out.parent / "filler_args.json").write_text(json.dumps({"ranges": ranges}))
folder = out / "00" / "live"
folder.mkdir(parents=True)
start, end = ranges[0]
run = {"run_id": "RUN_FILLED_B", "status": "running", "source": "live", "run_start": start,
       "analysis_start_s": 0, "analysis_end_s": 900, "interval_s": 900,
       "intervals": [{"start_s": 0, "end_s": 900, "file": "vehicles_0.json"}], "live": {}}
(folder / "vehicles_0.json").write_text("{}")
(folder / "run.json").write_text(json.dumps(run))
(out / "00" / "done").write_text("{}")
'''


def test_after_a_restart_the_loop_starts_a_filler_and_moves_its_runs_in(tmp_path):
    script = tmp_path / "stand_in.py"
    script.write_text(STAND_IN, encoding="utf-8")
    loop = make_loop(tmp_path, command=[sys.executable, str(script)])
    live = tmp_path / "live"
    write_run(live, "RUN_LIVE_20260806T0245_R1145_S42", DAY_EPOCH, NOON - STEP, NOON)
    from simulation.live.chain import ChainRecord, SegmentRecord

    loop.record = ChainRecord(
        run_id="RUN_LIVE_20260806T0245_R1145_S42", scenario_id="SCN", epoch=DAY_EPOCH.isoformat(), seed=42,
        step_length_s=0.4, sumo_version="1.27.1", network_version="t", mapping_version="t",
        started_at=NOON.isoformat(), warmup_s=(NOON - STEP - DAY_EPOCH).total_seconds(),
        segments=[SegmentRecord(37, NOON.isoformat(), 0, 0, "x")],
    )

    loop._fill_in_gaps()
    assert loop.filler is not None
    loop.filler.process.wait(timeout=30)
    ranges = json.loads((live / "filler_args.json").read_text(encoding="utf-8"))
    three = NOON.replace(hour=3)
    assert ranges["ranges"] == [
        [three.isoformat(), (NOON - STEP).isoformat()],                    # today first
        [(NOON - timedelta(days=1)).isoformat(), three.isoformat()],       # then the day before
    ]

    loop._poll_filler()

    assert loop.filler is None
    assert index(tmp_path) == ["RUN_FILLED_B"]
    assert (live / "earlier" / "RUN_FILLED_B" / "vehicles_0.json").is_file()
    assert not (live / STAGING_DIR).exists()

    # not tried again: the hours it could not fill stay empty until the next new chain
    loop._fill_in_gaps()
    assert loop.filler is None


def test_without_a_filler_command_nothing_is_filled_in(tmp_path):
    loop = make_loop(tmp_path)
    write_run(tmp_path / "live", "RUN_LIVE_20260806T0245_R1145_S42", DAY_EPOCH, NOON - STEP, NOON)

    loop._fill_in_gaps()
    assert loop.filler is None


def test_a_stopped_loop_stops_its_filler_and_removes_its_files(tmp_path):
    loop = make_loop(tmp_path)
    staging, work = tmp_path / "live" / STAGING_DIR, tmp_path / "work" / "backfill"
    staging.mkdir(parents=True)
    work.mkdir(parents=True)
    import subprocess

    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    loop.filler = FillerJob(process, staging, work, [])

    loop.stop()

    assert process.poll() is not None
    assert loop.filler is None and not staging.exists() and not work.exists()


def test_a_finished_stretch_is_listed_once(tmp_path):
    staging = tmp_path / STAGING_DIR
    (staging / "00").mkdir(parents=True)
    (staging / "01").mkdir()
    (staging / "00" / DONE_FILE).write_text("{}", encoding="utf-8")
    import subprocess

    job = FillerJob(subprocess.Popen([sys.executable, "-c", "pass"]), staging, tmp_path / "w", [])
    assert [folder.name for folder in job.finished()] == ["00"]
    job.registered.add("00")
    assert job.finished() == []
    job.process.wait()


# ============================================================
# WITH SUMO: A FILLER FILLS IN THE HOUR BEFORE A RESTART
# ============================================================

import shutil  # noqa: E402

import pytest  # noqa: E402

from test_live_loop import source  # noqa: E402,F401  (the invented site 1444 report)

needs_sumo = pytest.mark.skipif(shutil.which("sumo") is None, reason="SUMO is not installed")


@needs_sumo
def test_a_filler_fills_in_the_hour_before_a_restart(source, tmp_path):  # noqa: F811
    from simulation.live.backfill import fill

    client = source(latest=NOON)
    settings = LoopSettings(
        source="rcrc", work_root=tmp_path / "work", mapping_path=MAPPING, network_path=NETWORK,
        sumo_version="1.27.1", output_dir=tmp_path / "live",
        restart_warmup_intervals=4,  # an hour, so the test stays quick; the loop warms up from 02:45
    )
    loop = LiveLoop(client, settings)
    loop.step()  # a restart at noon: 11:45-12:00 is shown, nothing before it
    assert loop.publisher.missing_ranges(NOON) == [
        (NOON.replace(hour=3), NOON - STEP), (NOON - timedelta(days=1), NOON.replace(hour=3)),
    ]

    # fill in the last hour only, 10:45-11:45, to stay quick
    staging, work = tmp_path / "live" / STAGING_DIR, tmp_path / "work" / "backfill"
    fill(client, settings, [(NOON - 5 * STEP, NOON - STEP)], staging, work)
    assert (staging / "00" / DONE_FILE).is_file() and not (work / "00").exists()

    moved = loop.publisher.register_backfill(staging / "00" / "live", NOON)

    assert len(moved) == 1 and moved[0].endswith("_R1045_B_S42")
    assert index(tmp_path) == moved
    folder = tmp_path / "live" / "earlier" / moved[0]
    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    run_start = datetime.fromisoformat(run["run_start"])
    assert run["status"] == "completed"
    assert run_start + timedelta(seconds=run["analysis_start_s"]) == NOON - 5 * STEP
    # one interval past the stretch, so 11:30-11:45 is final; the page shows the live run from 11:45
    assert run_start + timedelta(seconds=run["analysis_end_s"]) == NOON
    kpis = json.loads((folder / "kpis.json").read_text(encoding="utf-8"))
    assert kpis["run_id"] == moved[0]
    assert kpis["provisional_interval_start"] == (NOON - STEP).isoformat()
    starts = {result["interval_start"] for result in kpis["results"]}
    assert {(NOON - k * STEP).isoformat() for k in range(2, 6)} <= starts
    for item in run["intervals"]:
        if item["start_s"] >= run["analysis_start_s"]:
            assert (folder / item["file"]).is_file()

    assert loop.publisher.missing_ranges(NOON)[0] == (NOON.replace(hour=3), NOON - 5 * STEP)
    assert loop.publisher.published_run_id() == "RUN_LIVE_20260806T1045_R1145_S42"  # untouched


# ============================================================
# A FILE IN USE (WINDOWS) DOES NOT STOP THE LOOP OR ORPHAN THE FILLER
# ============================================================

def test_a_rename_is_tried_again_while_the_file_is_in_use(tmp_path, monkeypatch):
    import os

    from simulation.live import publish

    monkeypatch.setattr(publish, "REPLACE_WAIT_S", 0)
    real, calls = os.replace, []

    def busy_twice(source, target):
        calls.append(target)
        if len(calls) <= 2:
            raise PermissionError(5, "Access is denied")
        real(source, target)

    monkeypatch.setattr(publish.os, "replace", busy_twice)
    publish.write_json_atomic(tmp_path / "run.json", {"run_id": "R"})

    assert len(calls) == 3
    assert json.loads((tmp_path / "run.json").read_text(encoding="utf-8")) == {"run_id": "R"}


def test_a_status_that_cannot_be_written_does_not_stop_the_loop(tmp_path, monkeypatch):
    loop = make_loop(tmp_path)

    def in_use(state):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(loop.publisher, "publish_state", in_use)
    assert loop._publish_state("running", "Up to date.")["state"] == "running"


def test_a_loop_that_ends_on_an_error_stops_its_filler(tmp_path, monkeypatch):
    import subprocess

    import pytest

    loop = make_loop(tmp_path)
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    loop.filler = FillerJob(process, tmp_path / "live" / STAGING_DIR, tmp_path / "work" / "backfill", [])

    def broken():
        raise RuntimeError("something unexpected")

    monkeypatch.setattr(loop, "pass_once", broken)
    with pytest.raises(RuntimeError):
        loop.run(poll_s=0)

    assert process.poll() is not None and loop.filler is None


# ============================================================
# THE FILLER STEPS ASIDE WHILE THE LOOP UPDATES
# ============================================================

def test_the_filler_waits_while_the_loop_updates(tmp_path):
    from simulation.live.backfill import busy_flag, wait_while_busy

    flag = busy_flag(tmp_path)
    assert wait_while_busy(tmp_path) == 0  # no flag: no wait

    flag.write_text("x", encoding="utf-8")
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 3:
            flag.unlink()  # the update is done

    assert wait_while_busy(tmp_path, sleep=sleep) == 6
    assert len(sleeps) == 3


def test_a_flag_left_by_a_stopped_loop_is_ignored(tmp_path):
    import os

    from simulation.live.backfill import busy_flag, wait_while_busy

    flag = busy_flag(tmp_path)
    flag.write_text("x", encoding="utf-8")
    hour_ago = datetime.now().timestamp() - 3600
    os.utime(flag, (hour_ago, hour_ago))

    assert wait_while_busy(tmp_path, sleep=lambda s: (_ for _ in ()).throw(AssertionError("waited"))) == 0


def test_the_loop_raises_the_flag_only_while_a_filler_runs(tmp_path):
    import subprocess

    from simulation.live.backfill import busy_flag

    loop = make_loop(tmp_path)
    flag = busy_flag(tmp_path / "work" / "backfill")
    loop._set_busy(True)
    assert not flag.exists()  # no filler: nothing to tell

    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    loop.filler = FillerJob(process, tmp_path / "live" / STAGING_DIR, tmp_path / "work" / "backfill", [])
    loop._set_busy(True)
    assert flag.is_file()
    loop._set_busy(False)
    assert not flag.exists()
    loop.stop()


# ============================================================
# A STOPPED FILLER LOSES ONLY THE INTERVAL IT WAS SIMULATING
# ============================================================

def live_record():
    from simulation.live.chain import ChainRecord, SegmentRecord

    return ChainRecord(
        run_id="RUN_LIVE_20260806T0245_R1145_S42", scenario_id="SCN", epoch=DAY_EPOCH.isoformat(), seed=42,
        step_length_s=0.4, sumo_version="1.27.1", network_version="t", mapping_version="t",
        started_at=NOON.isoformat(), warmup_s=(NOON - STEP - DAY_EPOCH).total_seconds(),
        segments=[SegmentRecord(37, NOON.isoformat(), 0, 0, "x")],
    )


def test_a_stopped_loop_keeps_what_its_filler_had_published(tmp_path):
    import subprocess

    loop = make_loop(tmp_path)
    live = tmp_path / "live"
    write_run(live, "RUN_LIVE_20260806T0245_R1145_S42", DAY_EPOCH, NOON - STEP, NOON)
    loop.record = live_record()
    # the filler was half way through 03:00-11:45: it had published 03:00-07:00, not marked done
    staging = live / STAGING_DIR / "00" / "live"
    write_run(staging, "RUN_HALF_B", DAY_EPOCH, DAY_EPOCH + STEP, NOON.replace(hour=7))
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    loop.filler = FillerJob(process, live / STAGING_DIR, tmp_path / "work" / "backfill", [])

    loop.stop()

    assert process.poll() is not None
    assert index(tmp_path) == ["RUN_HALF_B"]
    assert not (live / STAGING_DIR).exists()
    # the next filler fills only what is left
    assert loop.publisher.missing_ranges(NOON)[0] == (NOON.replace(hour=7), NOON - STEP)


def test_a_loop_that_starts_keeps_what_a_filler_stopped_by_force_had_published(tmp_path):
    loop = make_loop(tmp_path)
    live = tmp_path / "live"
    write_run(live, "RUN_LIVE_20260806T0245_R1145_S42", DAY_EPOCH, NOON - STEP, NOON)
    # left behind by a launcher that ended the loop and its filler by force
    write_run(live / STAGING_DIR / "00" / "live", "RUN_LEFT_B", DAY_EPOCH, DAY_EPOCH + STEP, NOON.replace(hour=6))
    (tmp_path / "work" / "backfill" / "00").mkdir(parents=True)
    loop.record = live_record()

    loop._keep_filled()  # what a loop does when it starts with a filler command

    assert index(tmp_path) == ["RUN_LEFT_B"]
    assert not (live / STAGING_DIR).exists() and not (tmp_path / "work" / "backfill").exists()


def test_a_loop_starting_with_a_filler_command_tidies_up_leftovers(tmp_path):
    staging = tmp_path / "live" / STAGING_DIR / "00"
    staging.mkdir(parents=True)
    make_loop(tmp_path, command=[sys.executable, "-c", "pass"])  # nothing published: nothing to keep
    assert not staging.exists()


# ============================================================
# THE LOOP FREEZES ITS FILLER WHILE IT UPDATES (REAL PROCESSES)
# ============================================================

COUNTER = r'''
import subprocess, sys, time
from pathlib import Path
folder = Path(sys.argv[1])
if len(sys.argv) == 2:  # the parent starts a child, as the filler starts SUMO
    subprocess.Popen([sys.executable, __file__, sys.argv[1], "child"])
name = "child" if len(sys.argv) > 2 else "parent"
count = 0
while True:
    count += 1
    (folder / name).write_text(str(count))
    time.sleep(0.02)
'''


def counters(folder):
    import time

    for _ in range(200):  # wait until both are counting
        if (folder / "parent").exists() and (folder / "child").exists():
            break
        time.sleep(0.05)

    def read(name):
        for _ in range(20):
            try:
                return int((folder / name).read_text() or 0)
            except (OSError, ValueError):  # caught mid-write
                time.sleep(0.01)
        return -1

    return read("parent"), read("child")


def start_counter(tmp_path):
    import subprocess

    from simulation.live.freeze import new_group

    script = tmp_path / "counter.py"
    script.write_text(COUNTER, encoding="utf-8")
    return subprocess.Popen([sys.executable, str(script), str(tmp_path)], **new_group())


def test_freezing_stops_a_process_and_the_processes_it_started(tmp_path):
    """Runs on Windows too: this is the check that freezing works on the laptop running the loop."""
    import time

    from simulation.live.freeze import freeze, thaw

    process = start_counter(tmp_path)
    job = FillerJob(process, tmp_path / "staging", tmp_path / "work", [])
    try:
        counters(tmp_path)
        assert freeze(process.pid)
        time.sleep(0.3)  # let any write in progress finish
        frozen_at = counters(tmp_path)
        time.sleep(1.0)
        assert counters(tmp_path) == frozen_at, "a frozen process went on"

        assert thaw(process.pid)
        time.sleep(1.0)
        parent, child = counters(tmp_path)
        assert parent > frozen_at[0] and child > frozen_at[1], "a thawed process did not go on"
    finally:
        job.stop()


def test_the_loop_freezes_its_filler_while_it_updates_and_stops_it_frozen(tmp_path):
    import time

    loop = make_loop(tmp_path)
    process = start_counter(tmp_path)
    loop.filler = FillerJob(process, tmp_path / "live" / STAGING_DIR, tmp_path / "work" / "backfill", [])
    counters(tmp_path)

    loop._set_busy(True)
    assert loop.filler.frozen
    time.sleep(0.3)
    frozen_at = counters(tmp_path)
    time.sleep(0.6)
    assert counters(tmp_path) == frozen_at

    loop._set_busy(False)
    assert not loop.filler.frozen
    time.sleep(0.6)
    assert counters(tmp_path)[0] > frozen_at[0]

    loop._set_busy(True)  # frozen again, then the loop stops: the filler must still end
    loop.stop()
    assert process.poll() is not None and loop.filler is None


# ============================================================
# THE FILLER SKIPS WHAT HAS AGED OUT OF THE LAST 24 HOURS
# ============================================================

class FakeLoop:
    """Stands in for LiveLoop in fill(): records the moments it was asked to simulate."""

    runs: list = []

    def __init__(self, source, settings):
        self.source = source
        self.moments = []
        FakeLoop.runs.append(self.moments)

    def pass_once(self):
        self.moments.append(self.source.latest)

    def stop(self, reason=""):
        pass


class MovingSource:
    """A traffic source whose newest data moves on by one interval at every look."""

    def __init__(self, latest, step=timedelta(0)):
        self.latest, self.step = latest, step

    def fetch_latest_available_timestamp(self):
        latest, self.latest = self.latest, self.latest + self.step
        return latest


def fill_with_fake(tmp_path, monkeypatch, client, ranges):
    from simulation.live import backfill, loop

    FakeLoop.runs = []
    monkeypatch.setattr(loop, "LiveLoop", FakeLoop)
    settings = LoopSettings(source="rcrc", work_root=tmp_path / "work", mapping_path=MAPPING,
                            network_path=NETWORK, sumo_version="1.27.1")
    backfill.fill(client, settings, ranges, tmp_path / "staging", tmp_path / "work")
    return FakeLoop.runs


def test_a_stretch_that_has_aged_out_is_skipped(tmp_path, monkeypatch):
    yesterday_evening = (NOON - timedelta(days=1, hours=-7), NOON - timedelta(days=1, hours=-9))  # 19:00-21:00
    runs = fill_with_fake(tmp_path, monkeypatch, MovingSource(NOON + timedelta(hours=10)), [yesterday_evening])

    assert runs == []  # the page's 24 hours start at 22:00 yesterday: nothing to fill
    assert not (tmp_path / "staging" / "00" / DONE_FILE).exists()


def test_a_stretch_starts_where_the_page_s_24_hours_begin(tmp_path, monkeypatch):
    # the newest data is 13:00, so the page shows from 13:00 yesterday; the stretch is 11:00-15:00 yesterday
    stretch = (NOON - timedelta(days=1, hours=1), NOON - timedelta(days=1, hours=-3))
    runs = fill_with_fake(tmp_path, monkeypatch, MovingSource(NOON + timedelta(hours=1)), [stretch])

    first = runs[0][0]
    assert first == NOON - timedelta(days=1, hours=-1) + STEP  # its first interval is 13:00-13:15 yesterday
    assert runs[0][-1] == stretch[1] + STEP  # and it still runs to its end, one interval past


def test_a_stretch_that_ages_out_while_it_is_filled_stops(tmp_path, monkeypatch):
    # 09:00-10:00 yesterday, while the newest data moves on an hour at every look from 09:15 today
    stretch = (NOON - timedelta(days=1, hours=3), NOON - timedelta(days=1, hours=2))
    client = MovingSource(NOON - timedelta(hours=2, minutes=45), step=timedelta(hours=1))
    runs = fill_with_fake(tmp_path, monkeypatch, client, [stretch])

    assert len(runs[0]) < 5  # stopped before its end: the rest was older than 24 hours
    assert (tmp_path / "staging" / "00" / DONE_FILE).is_file()  # what it published still moves in
