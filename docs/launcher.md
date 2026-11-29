# Launcher

The launcher starts the whole system with one command: the RCRC traffic feed, the network map server, the accounts server, the website, and the live update loop. It checks the one-time setup first and says what is missing, starts each service only once the service it depends on answers, and shows everything in one terminal. Ctrl+C stops it all.

## How to run it

From the repository root, with the Python environment active:

```powershell
python -m backend.start
```

| Flag | Effect |
| --- | --- |
| `--no-live` | Starts everything except the live update loop |
| `--no-browser` | Does not open the website when it is ready |
| `--verbose` | Also shows every request the servers answer |

Keep the computer awake while it runs. Sleep pauses the live update loop; after waking, the loop continues if it is less than two hours behind, and otherwise starts a new chain, which warms up first. On Windows, set sleep to Never while plugged in. On macOS, run it as `caffeinate -dis python -m backend.start`, plugged in with the lid open.

## How it works

### Setup check

Before starting anything, the launcher checks everything the services need and lists every problem at once, each with its fix:

| Check | If it fails |
| --- | --- |
| Python packages | Lists the missing ones; activate the environment and run `python -m pip install -r requirements.txt`. The live update loop's packages, `sumolib` and `shapely`, are only checked when SUMO is installed |
| Node.js | Install Node.js 22 and open a new terminal |
| Website packages | Offers to run `npm ci` |
| Private data folder | `jaadah-private-data/` must sit next to the repository |
| RCRC report | If the feed has no report loaded and the report folder holds exactly one CSV, the launcher loads it. With none, it says where it looked; with several, which command loads the right one |
| Administrator account | Offers to create one. It asks for a name, the administrator email, and an optional engineer email, and lets you try again if `create_admin` refuses the password or an email |
| Ports 8001, 8002, 8003, 5173 | A busy port stops the start, except 8002 when an RCRC traffic feed is already running there |

It also prints notes that do not stop the start:

- **SUMO not found:** the live update loop is skipped and everything else runs.
- **`JAADAH_REPLAY_OFFSET_WEEKS` is set:** the launcher leaves it out, so its feed runs on the 13-week demonstration clock. A value of 13 gives no note.
- **No Trends history on this computer:** Traffic Patterns & Trends will say "No traffic history has been built yet". The nightly history run builds it, as section 17.11 of the [KPI engine](kpi_engine.md) describes.
- **A feed already running on 8002:** see [A feed that is already running](#a-feed-that-is-already-running).

Ctrl+C at a prompt or during the setup cancels it with "Canceled; nothing was started."

### Start order

| Order | Service | Ready when | Waits up to |
| --- | --- | --- | --- |
| 1 | RCRC traffic feed, port 8002 | `/health` answers with status `ok`, meaning its report is loaded | 60 s |
| 2 | Network map server, port 8001 | `/health` answers | 180 s |
| 2 | Accounts server, port 8003 | `/health` answers | 60 s |
| 2 | Website, port 5173 | The page answers on `127.0.0.1` or `::1` | 90 s |
| 3 | Live update loop | Still running after 5 s | 5 s |

The network map server reads the feed while it starts, so the feed comes first. The live update loop comes last so its first SUMO run does not slow the others down. The website is Vite, started from `frontend/` straight from `node_modules` with `--strictPort`, so it never moves to another port and Ctrl+C on Windows does not stop at "Terminate batch job". The launcher passes no `JAADAH_REPLAY_OFFSET_WEEKS` to any service.

The live update loop counts as running once it starts, but a new chain, on its first start or after more than two hours stopped, warms up for a few minutes before Current Traffic shows live results. Until then the page shows the previous live run, or the sample run if there is none.

While they start, one status line shows a progress bar and the services still starting. Each service gets a line once it is ready. When all are ready, a box lists their addresses and the website opens.

### Output

After the box, every service's output appears in the same terminal, each line labeled with its service. The servers' request logs and the live update loop's requests to the feed are hidden unless `--verbose`; a request that fails with a server error, 5xx, is always shown, in red. Colors need a terminal; `NO_COLOR=1` turns them off.

### When something fails

- **A service stops while starting, or is not ready in time:** the launcher shows that service's last lines and the error it printed as `Reason:`, stops the others, and exits with code 1.
- **A service stops later:** the same, from the live output.
- **The live update loop stops:** a note with its reason, and everything else keeps running.

### A feed that is already running

If an RCRC traffic feed already answers on port 8002, the launcher uses it instead of starting its own, and never stops it. The nightly history run, `simulation/scripts/nightly_history.cmd`, starts a feed when none is running and leaves it running, so this is common the morning after. The summary box lists it as already running.

- If that feed's clock is not 13 weeks behind real time, for example one started for calibration, the launcher warns and names the date Current Traffic will show. Close that feed's window and start again.
- If it has no report loaded, the launcher stops with a message to close it and start again.
- While Jaadah runs, the launcher checks it every 15 seconds and says once when it stops answering and once when it is back. It cannot restart a feed it did not start.

If the launcher started the feed itself, do not stop the launcher between 03:00 and the end of the nightly history run: the run may be using that feed.

### Stopping

Ctrl+C reaches every service, and each gets 5 seconds to stop. A service still running is then asked to stop, on Windows together with its child processes, such as the live update loop's SUMO run, and killed if it is still running 10 seconds later. The launcher exits with code 0.

| Exit code | Meaning |
| --- | --- |
| 0 | Stopped with Ctrl+C |
| 1 | The setup is incomplete, or a service failed |
| 130 | Canceled during the setup |

## Files

| File | Contents |
| --- | --- |
| `backend/start.py` | The launcher |
| `tests/test_start.py` | Its tests: setup checks, start order, output, status line, setup fixes. They start no servers and need neither SUMO nor the private data |

## Limitations and open points

- **The private data folder is required.** Without it, start the accounts server and the website on their own, as the main README describes.
- **The RCRC traffic feed only.** The synthetic source is not started; for it, start the services by hand with `--source synthetic`.
- **`npm ci` after a pull.** The launcher checks that the website's packages are installed, not that they are up to date.
- **The network map server takes about a minute to start,** because it recomputes the calibration weeks each time; #100 tracks this.
- **A second live update loop is not prevented.** `run_live.py` has no lock, so a loop started in another terminal would write the same files; #104 tracks this.
- **macOS:** the setup check and the reuse of a running feed were tested on macOS; a full start was tested on Windows.
