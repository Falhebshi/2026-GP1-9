"""
Filling in the timeline after a restart (Issue #95).

A chain the live loop starts during the day (first start, after a pause,
after a long stop) shows only the newest interval: its warm-up from 02:45
runs SUMO only, so the hours before are simulated but never published,
and the hours before 03:00 are not simulated at all. The page then shows
"Not simulated" for most of the last 24 hours.

After a chain's first update, the loop (simulation/live/loop.py) looks
for the stretches of the last 24 hours that no published run covers
(LivePublisher.missing_ranges) and starts a filler: a separate process
(simulation/scripts/run_backfill.py) that runs an ordinary live chain
over each stretch, as fast as it can go, into a folder of its own. The
loop moves each finished stretch into live/earlier/, where the page
already reads it.

Rules applied, and why:

- The filler is an ordinary chain. It starts at the stretch with the
  same rules as any chain started during the day: a warm-up from 02:45
  of its day, SUMO only, then every interval published as the loop
  publishes it. Same epoch, seed, demand and segments as a chain the
  loop would have run, so its results are those the page would have
  shown. Simulating the warm-up again costs about a tenth of an update;
  the KPIs and the playback, nine tenths, have to be built anyway.
- It runs in a separate process at low priority, and the loop freezes
  it, with its SUMO run, while it updates (simulation/live/freeze.py),
  so the live updates are not delayed: the KPIs and the playback are
  Python work, which a thread in the loop's own process would hold up,
  and low priority alone does not lower disk use. Measured on a laptop
  at the evening peak, a live update took 268-367 s with the filler
  running alongside, against a budget of about 240 s.
- If freezing fails, a flag still makes the filler wait: the loop
  raises it (a file named loop_busy in the filler's working folder)
  while it updates, and the filler waits before its next interval.
- Its run IDs carry the tag _B, so they never match a chain the loop ran,
  and it keeps its working files in a folder of its own (it never
  writes the loop's active.json).
- It publishes only into live/.backfill/<n>/live/ and marks a finished
  stretch with a file named done. Only the loop moves it into earlier/
  and writes earlier/index.json, so two processes never write the same
  files.
- The filler simulates one interval past each stretch, so the last
  interval of the stretch is final, not provisional. That extra interval
  is the next run's own, and the page shows the next run there. It is
  left out at 03:00, where it would start a new day's chain.
- An interval that cannot be built (no data, too few earlier days to
  estimate from) is handled as the loop handles it: the chain pauses and
  starts again after it, and the interval stays "Not simulated".
- A filler that is stopped (the loop stopped, the computer slept, the
  launcher was closed) loses only the interval it was simulating: the
  loop moves the intervals it had published onto the page, when it
  stops or, if it could not (a process ended by force), when it starts
  again. The stretch's last interval then stays provisional, as a
  stopped chain's does, and the next filler fills only what is left.
- The last 24 hours keep moving while the filler works, and a stretch
  can take hours on a laptop. So before each stretch, and before each
  interval, the filler checks the traffic source's newest time: it
  starts a stretch where the page's 24 hours begin and stops one whose
  rest has aged out, instead of simulating intervals the loop would
  trim as it moves them in.
- Stretches are filled newest first and never cross 03:00 (each is one
  day's chain), so the hours just before the live run appear first.
"""

import json
import logging
import os
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass, field, replace
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from simulation.live.chain import INTERVAL, chain_day
from simulation.live.freeze import freeze, new_group, thaw
from simulation.live.publish import KEEP_PUBLISHED

log = logging.getLogger("jaadah.live.backfill")

TAG = "_B"
STAGING_DIR = ".backfill"
WORK_DIR = "backfill"
LIVE_DIR = "live"  # the publisher only writes into a folder named live
DONE_FILE = "done"
BUSY_FILE = "loop_busy"
BUSY_WAIT_S = 2
# A flag older than this is left by a loop that stopped without lowering it
BUSY_STALE = timedelta(minutes=20)


class CappedSource:
    """
    The traffic source as it was at a moment of the past: it delivers
    the intervals up to latest and nothing after, as the source did then.
    The filler moves latest forward one interval at a time.
    """

    def __init__(self, client, latest: datetime) -> None:
        self.client = client
        self.latest = latest

    def fetch_latest_available_timestamp(self) -> datetime:
        return self.latest

    def fetch_observations(self, start: datetime, end: datetime):
        return self.client.fetch_observations(start=start, end=min(end, self.latest))


def busy_flag(work_root: Path) -> Path:
    """The flag the loop raises while it updates (in the filler's working folder)."""

    return work_root / BUSY_FILE


def wait_while_busy(work_root: Path, sleep=time.sleep) -> float:
    """Wait while the loop updates; returns the seconds waited."""

    flag, waited = busy_flag(work_root), 0.0
    while True:
        try:
            age = datetime.now(timezone.utc) - datetime.fromtimestamp(flag.stat().st_mtime, timezone.utc)
        except OSError:  # no flag: the loop is not updating
            return waited
        if age > BUSY_STALE:
            return waited
        sleep(BUSY_WAIT_S)
        waited += BUSY_WAIT_S


def oldest_shown(client) -> datetime | None:
    """
    The start of the oldest interval the page still shows: 24 hours
    before the traffic source's newest data, as the loop trims. None if
    the source cannot say.
    """

    try:
        latest = client.fetch_latest_available_timestamp()
    except Exception:  # noqa: BLE001 - the stretch is then filled as planned
        return None
    return latest - KEEP_PUBLISHED if latest is not None else None


def last_step(end: datetime) -> datetime:
    """
    The last interval end the filler of a stretch ending at end simulates:
    one interval past it, so the stretch's last interval is final, except
    where that interval would belong to the next day's chain (03:00).
    """

    return end + INTERVAL if chain_day(end) == chain_day(end - INTERVAL) else end


def fill(client, settings, ranges: list[tuple[datetime, datetime]], staging_root: Path, work_root: Path) -> None:
    """
    Run a chain over each stretch, newest first, publishing it into
    staging_root/<n>/live/ and marking it done. Runs in the filler's own
    process (simulation/scripts/run_backfill.py).
    """

    from simulation.live.loop import LiveLoop

    for number, (start, end) in enumerate(ranges):
        name = f"{number:02d}"
        folder = staging_root / name
        work = work_root / name
        shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)

        oldest = oldest_shown(client)
        if oldest is not None and end <= oldest:
            log.info("skipping %s to %s: older than 24 hours by now", start.isoformat(), end.isoformat())
            continue
        if oldest is not None and start < oldest:
            log.info("the hours before %s are older than 24 hours by now", oldest.isoformat())
            start = oldest

        log.info("filling in %s to %s", start.isoformat(), end.isoformat())
        source = CappedSource(client, start + INTERVAL)
        loop = LiveLoop(source, replace(
            settings, work_root=work, output_dir=folder / LIVE_DIR, run_tag=TAG, backfill_command=None,
        ))
        last = last_step(end)
        while source.latest <= last:
            waited = wait_while_busy(work_root)
            if waited:
                log.info("waited %d s for a live update", waited)
            oldest = oldest_shown(client)
            if oldest is not None and end <= oldest:
                log.info("stopping at %s: the rest of the stretch is older than 24 hours by now",
                         source.latest.isoformat())
                break
            loop.pass_once()
            source.latest += INTERVAL
        loop.stop("Filled in after a restart of the live loop.")

        folder.mkdir(parents=True, exist_ok=True)  # a stretch that published nothing has no folder yet
        (folder / DONE_FILE).write_text(
            json.dumps({"start": start.isoformat(), "end": end.isoformat()}) + "\n", encoding="utf-8",
        )
        shutil.rmtree(work, ignore_errors=True)
        log.info("filled in %s to %s", start.isoformat(), end.isoformat())


# ============================================================
# THE FILLER PROCESS, AS THE LOOP SEES IT
# ============================================================

def low_priority() -> dict:
    """Popen arguments that start a process below normal priority, on Windows and elsewhere."""

    if sys.platform == "win32":
        return {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS}
    return {"preexec_fn": lambda: os.nice(10)}


@dataclass
class FillerJob:
    """A running filler: its process and where it publishes."""

    process: subprocess.Popen
    staging_root: Path
    work_root: Path
    ranges: list[tuple[datetime, datetime]]
    registered: set[str] = field(default_factory=set)
    frozen: bool = False

    @classmethod
    def start(cls, command: list[str], ranges, staging_root: Path, work_root: Path) -> "FillerJob":
        remove_filler_files(staging_root, work_root)
        arguments = [*command, "--out", str(staging_root), "--work-dir", str(work_root)]
        for start, end in ranges:
            arguments += ["--range", start.isoformat(), end.isoformat()]
        process = subprocess.Popen(arguments, **low_priority(), **new_group())
        return cls(process, staging_root, work_root, list(ranges))

    def running(self) -> bool:
        return self.process.poll() is None

    def freeze(self) -> bool:
        """Freeze the filler and its SUMO run (simulation/live/freeze.py); False if that failed."""

        if self.frozen:
            return True
        if not self.running():
            return False
        self.frozen = freeze(self.process.pid)
        return self.frozen

    def thaw(self) -> None:
        if self.frozen:
            thaw(self.process.pid)
            self.frozen = False

    def finished(self) -> list[Path]:
        """The stretches marked done and not yet moved into earlier/, in the order filled."""

        if not self.staging_root.is_dir():
            return []
        return [
            folder for folder in sorted(self.staging_root.iterdir())
            if (folder / DONE_FILE).is_file() and folder.name not in self.registered
        ]

    def stop(self) -> None:
        """
        Stop the filler process, with its SUMO run. Its files stay: the
        loop moves the intervals it finished onto the page, then removes
        them (LiveLoop._keep_filled).
        """

        self.thaw()  # a frozen process does not act on a signal to stop
        if self.running():
            # With its SUMO run: terminate() alone would leave the segment it was running going
            try:
                if sys.platform == "win32":
                    subprocess.run(
                        ("taskkill", "/PID", str(self.process.pid), "/T", "/F"),
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                else:
                    try:
                        os.killpg(self.process.pid, signal.SIGINT)  # its own group: the filler and its SUMO run
                    except OSError:
                        self.process.send_signal(signal.SIGINT)
            except OSError:
                pass
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()


def remove_filler_files(staging_root: Path, work_root: Path) -> None:
    """Remove a filler's published and working files (left by a filler that was stopped)."""

    shutil.rmtree(staging_root, ignore_errors=True)
    shutil.rmtree(work_root, ignore_errors=True)
