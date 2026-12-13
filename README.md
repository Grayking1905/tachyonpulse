# TachyonPulse

A single-file, zero-install dashboard for profiling Python 3.15 async applications and threads in real time.

![TachyonPulse Dashboard](https://img.shields.io/badge/Python-3.15%2B-blue?style=flat-square&logo=python) ![License](https://img.shields.io/badge/License-MIT-green?style=flat-square) ![Single File](https://img.shields.io/badge/Single%20File-HTML-orange?style=flat-square)

---

## What it does

TachyonPulse attaches to a running Python process and gives you:

- **Live flamegraphs** of async call stacks (Async-Aware, Differential, OS Threads modes)
- **Telemetry charts** — CPU, memory, p99/p50 latency, loop lag — updated every 2 seconds
- **Blocker detection** — events that exceed a configurable threshold are flagged and expandable
- **Differential analysis** — compare two snapshots function by function
- **Thread Inspector** — stack trace, local variables, awaited tasks, and held locks per thread
- **Async Task Graph** — D3 force-simulation graph of live task dependencies
- **GC Stats** — garbage collector pause times, generation counts, and collection events
- **Network I/O** — bytes sent/received, open connections, and connection state breakdown
- **WebSocket feed** — connects to a live Python agent for real data; falls back to simulation
- **Snapshot capture** — save, download, and compare profile snapshots at any point
- **Command palette** (`Ctrl+K`) — fuzzy-search across all pages and actions
- **Toast notifications** — alerts when a blocker or GC pause is detected

---

## Stack

| Concern | Library |
|---|---|
| Layout & styling | Tailwind CSS (CDN) + hand-written CSS variables |
| Charts | D3 v7 (CDN) |
| Flamegraph | d3-flame-graph v4 (CDN) |
| Fonts | Inter (UI), JetBrains Mono (code) via Google Fonts |
| Framework | None — vanilla JS only |
| Build step | None — open the HTML file directly |

Everything is bundled into **one HTML file**. There is no `npm install`, no bundler, and no server required to view the dashboard in demo/simulation mode.

---

## Quick start

### View in demo mode (no Python required)

1. Download or clone this repository.
2. Open `tachyonpulse.html` in any modern browser (Chrome, Edge, Firefox, Safari).

The dashboard immediately starts a simulated telemetry feed so every chart and feature is fully interactive out of the box.

### Attach to a real Python process

TachyonPulse reads live data over a WebSocket. Your Python process needs to run a small agent that streams profiling data to `ws://localhost:7777/tachyon` (the URL is configurable in **Settings**).

#### 1. Install the agent

```bash
pip install tachyonpulse-agent
```

> **No package yet?** See [Writing your own agent](#writing-your-own-agent) below.

#### 2. Start the agent alongside your app

```python
# web_server.py  (your existing code)
import tachyonpulse

tachyonpulse.attach(pid=None, port=7777)   # None = current process

# ... rest of your application
```

Or attach to an already-running process by PID from the command line:

```bash
python -m tachyonpulse attach --pid 1234 --port 7777
```

#### 3. Connect the dashboard

1. Open `tachyonpulse.html` in a browser.
2. Click the **WS Off** indicator in the title bar, or go to **Settings → WebSocket → Connect**.
3. The indicator turns green ("WS Live") and all charts switch to real data.

---

## Project structure

```
time 2/
├── tachyonpulse.html   # The entire dashboard — CSS, HTML, and JS in one file
└── README.md           # This file
```

The HTML file is organised into clearly labelled sections:

| Section | Contents |
|---|---|
| `SECTION 1` | CSS design tokens (all colours as `--variables`) |
| `SECTION 2–18` | Layout, components, and utility styles |
| `SECTION 19` | Toast notification styles |
| `SECTION 20` | Command palette styles |
| `SECTION 21` | Async task graph styles |
| `SECTION 22–24` | Heatmap, histogram, scatter, GC, and network styles |
| HTML body | App shell, all nine pages, footer |
| `<script>` | Full JS engine — navigation, WebSocket, charts, all features |

---

## Pages and navigation

| Page | Hash route | Keyboard shortcut |
|---|---|---|
| Overview | `#/overview` | `Alt+1` |
| Flamegraph | `#/flamegraph` | `Alt+2` |
| Telemetry | `#/telemetry` | `Alt+3` |
| Blockers | `#/blockers` | `Alt+4` |
| Differential | `#/diff` | `Alt+5` |
| Thread Inspector | `#/inspector` | `Alt+6` |
| Snapshots | `#/snapshots` | `Alt+7` |
| Async Task Graph | `#/taskgraph` | `Alt+8` |
| GC Stats | `#/gcstats` | `Alt+9` |
| Network I/O | `#/network` | — |
| Settings | `#/settings` | — |
| Help | `#/help` | — |

Browser Back and Forward buttons work because every page transition writes to `location.hash`.

### Other shortcuts

| Key | Action |
|---|---|
| `Ctrl+K` | Open command palette |
| `/` | Focus global search |
| `[` | Toggle sidebar collapse |

---

## WebSocket message format

The agent should send JSON frames at whatever interval you choose (2 seconds is the default):

```json
{
  "cpu":  42.3,
  "mem":  187.0,
  "p99":  64.0,
  "p50":  18.0,
  "lag":  7.2,
  "blockers": [
    { "fn": "db.query", "type": "GIL", "dur": "72.4", "thread": "T-1", "ts": 1700000000000 }
  ],
  "gc": {
    "collections": 55,
    "pause":       4.2,
    "objects":     9100,
    "freed":       310,
    "gen":         [580, 290, 95]
  },
  "net": {
    "sent":   48.0,
    "recv":   91.0,
    "conns":  14,
    "errors": 0
  }
}
```

All fields are optional — omit any you do not collect and the dashboard will keep the previous value.

---

## Writing your own agent

You do not need the pip package to get started. The minimal agent is about 30 lines:

```python
import asyncio
import json
import time
import psutil
import websockets

PORT = 7777
INTERVAL = 2  # seconds

async def stream(websocket):
    proc = psutil.Process()
    while True:
        cpu = proc.cpu_percent(interval=None)
        mem = proc.memory_info().rss / 1024 / 1024
        frame = {"cpu": cpu, "mem": mem}
        try:
            await websocket.send(json.dumps(frame))
        except websockets.ConnectionClosed:
            break
        await asyncio.sleep(INTERVAL)

async def main():
    async with websockets.serve(stream, "localhost", PORT, path="/tachyon"):
        print(f"TachyonPulse agent listening on ws://localhost:{PORT}/tachyon")
        await asyncio.Future()  # run forever

if __name__ == "__main__":
    asyncio.run(main())
```

Install the two dependencies:

```bash
pip install websockets psutil
```

Then run it:

```bash
python agent.py
```

For richer data (p99/p50, blockers, GC, network) you would instrument your event loop, hook into `gc.callbacks`, and read from `psutil.net_io_counters()`.

---

## Design tokens

All colours are CSS custom properties defined in `:root`. To change the entire theme, edit the values in `SECTION 1` of the `<style>` block:

```css
:root {
  --title-bar:   #1f2a44;   /* dark navy top bar          */
  --sidebar-bg:  #1b1f2a;   /* dark sidebar               */
  --accent:      #0f6cbd;   /* Office blue — buttons/links */
  --bg-app:      #f3f2f1;   /* light grey canvas           */
  --bg-card:     #ffffff;   /* card surface                */
  --success:     #107c10;
  --warning:     #c19c00;
  --danger:      #d13438;
}
```

Dark mode is toggled by adding `data-theme="dark"` to `<html>`. The choice is saved to `localStorage`.

---

## Browser support

| Browser | Minimum version |
|---|---|
| Chrome / Edge | 105+ |
| Firefox | 110+ |
| Safari | 16.4+ |

Requirements: CSS `color-mix()`, CSS custom properties, `d3.v7`, `WebSocket`, `navigator.clipboard`.

---

## Contributing

Because TachyonPulse is a single HTML file, every change lives in one place:

1. Edit `tachyonpulse.html`.
2. Open it in a browser and verify the affected pages/features.
3. Submit a pull request with a short description of what changed.

### Code style guidelines

- Keep all colours as `var(--token)` — no hard-coded hex values outside `:root`.
- Group new CSS into the nearest existing section or add a clearly labelled new section.
- Keep JS functions small and named after what they do (`renderBlockers`, `renderTaskGraph`, etc.).
- Do not add a framework or a build step.

---

## Acknowledgements

- [D3.js](https://d3js.org/) — data visualisation
- [d3-flame-graph](https://github.com/spiermar/d3-flame-graph) by Martin Spier — flamegraph renderer
- [Tailwind CSS](https://tailwindcss.com/) — utility classes
- [Inter](https://rsms.me/inter/) and [JetBrains Mono](https://www.jetbrains.com/lp/mono/) — typefaces
- Brendan Gregg — flame graph methodology

---

## License

MIT © TachyonPulse contributors
