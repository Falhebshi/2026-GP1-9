"""
The filler of the live update loop: simulate and publish stretches of
the last 24 hours that no run covers, after a restart (Issue #95;
simulation/live/backfill.py, docs/live_update_loop.md section 6.1).

The live loop starts this itself, at low priority, after a new chain's
first update; it is not meant to be run by hand. Each --range is
simulated as an ordinary live chain, newest first, and published into
--out/<n>/live/; the loop moves each finished stretch into the page's
live/earlier/ folder.

    python simulation/scripts/run_backfill.py --source rcrc --out <live>/.backfill \\
        --work-dir simulation/outputs/live/backfill \\
        --range 2026-08-29T17:30:00+03:00 2026-08-30T03:00:00+03:00

Exit codes: 0 every stretch was run, 2 the filler could not start.
"""

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from simulation.live.backfill import fill  # noqa: E402
from simulation.live.chain import ChainError  # noqa: E402
from simulation.live.loop import LoopSettings  # noqa: E402
from simulation.scripts.run_baseline import (  # noqa: E402
    DEFAULT_MAPPING,
    DEFAULT_NETWORK,
    DEFAULT_SOURCE_URLS,
    BaselineNotStarted,
    sumo_version,
)
from simulation.scripts.run_live import CLIENTS, DEFAULT_WORK_ROOT  # noqa: E402


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--source", choices=sorted(CLIENTS), default="rcrc")
    parser.add_argument("--source-url", help="Default: :8002 (rcrc), :8000 (synthetic)")
    parser.add_argument("--out", type=Path, required=True, help="Where the stretches are published (<live>/.backfill)")
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_ROOT / "backfill")
    parser.add_argument(
        "--range", nargs=2, action="append", required=True, metavar=("START", "END"),
        type=datetime.fromisoformat, help="A stretch to fill in (ISO times with their offset); repeatable",
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING)
    parser.add_argument("--net", type=Path, default=DEFAULT_NETWORK)
    parser.add_argument("--sumo-bin", default="sumo")
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s [fill-in] %(message)s",
    )

    try:
        settings = LoopSettings(
            source=args.source,
            work_root=args.work_dir,
            mapping_path=args.mapping,
            network_path=args.net,
            seed=args.seed,
            sumo_bin=args.sumo_bin,
            sumo_version=sumo_version(args.sumo_bin),
        )
        client = CLIENTS[args.source](args.source_url or DEFAULT_SOURCE_URLS[args.source])
        fill(client, settings, [tuple(item) for item in args.range], args.out, args.work_dir)
    except (BaselineNotStarted, ChainError, ValueError, OSError) as exc:
        print(f"The filler did not start: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # the loop was stopped (Ctrl+C reaches both processes)
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
