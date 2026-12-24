# Architecture

kitchen-copilot watches a cooking surface through one overhead camera, tracks each piece of
food (v1: steaks), runs a per-item timer driven by **zones** you draw on the video, and tells
you out loud what to do next. Everything runs locally: no cloud APIs, no tokens.

The interface between the parts is frozen in [`CONTRACT.md`](CONTRACT.md).

## 1. Big picture

```
                 ┌──────────────────────────────── backend (Python, FastAPI) ──────────────────────────────┐
 device / URL ─► │ vision/                                                                                   │
 file / test     │  FrameSource ─► capture thread ─► LatestFrame ─┬─► JPEG encoder (lazy, encode once) ──────┼─► GET /api/stream.mjpg
                 │                                    (drop old)  │                                           │
 browser frames ►│  IngestSource ◄── WS /ws/ingest (3–5 FPS)      └─► inference thread (3–5 FPS)             │
                 │                                                     detector → filters → ByteTrack →      │
                 │                                                     appearance + frame quality            │
                 │                                                     = DetectionFrame                       │
                 │ core/  (single-threaded on the asyncio loop, deterministic, injected clock)             │
                 │  steak registry (identity, re-identification) → zone presence (hysteresis)              │
                 │  → recipe state machine + timers (10 Hz tick) → flip detection → announcer (voice)      │
                 │ api/   REST · WS /ws (state ≤ 5 Hz, audio, events, status) · MJPEG · ingest · CLI       │
                 └──────────────────────────────────────────┬────────────────────────────────────────────────┘
                                                            │ JSON over WebSocket
                 ┌─────────────── frontend (React + TypeScript + Tailwind, Vite) ───────────────┐
                 │ video (<video> getUserMedia | <img> MJPEG) · canvas overlays (boxes, IDs,     │
                 │ corner timers) · ROI editor · next-action banner · checklist · controls       │
                 │ audio queue → Web Speech API or backend Kokoro voice + chime + captions       │
                 └───────────────────────────────────────────────────────────────────────────────┘
```

## 2. Camera inputs

| Mode | Opened by | Input | Video shown in the UI |
|---|---|---|---|
| `browser` (**default**) | the browser (`getUserMedia`) | any camera the browser sees, including DroidCam/Iriun virtual cameras | local `<video>`; downscaled JPEGs uploaded to the backend at the inference rate |
| `url` | backend (OpenCV/FFmpeg) | `http(s)://` MJPEG or `rtsp(s)://` stream (e.g. a phone app) | MJPEG from the backend |
| `file` | backend | a local video file (`.mp4`, …) for offline testing | MJPEG |
| `device` | backend | a numeric device index (`0`, `1`) or a stable camera key | MJPEG |
| `test` | backend | a synthetic pattern (CI) | MJPEG |

Browser mode exists because the backend can't always reach the camera (WSL2, Docker, a remote
machine). Everything after the frame source is identical for every mode.

## 3. Runtime rules

- **Latest frame wins.** Capture never queues, and inference always takes the newest frame, so latency stays bounded on slow CPUs.
- **Video and inference are decoupled.** The stream runs at 24–30 FPS and inference at 3–5 FPS on CPU.
- **Timers are driven by the clock, not by detections.** If the camera dies, timers and voice alerts keep running.
- **The server owns the timers.** Messages carry `elapsed_ms` and `as_of`, and the UI interpolates locally for a smooth countdown.
- **All geometry is normalized** to `[0, 1]`, so resolution changes never break overlays or zones.
- **The core is pure Python** (no OpenCV/torch, injected clock), so it's fully testable with scripted detections.
- **WebSocket = server push; REST = every mutation.** The one exception is `/ws/ingest` (binary frames).

**Speech.** The core only writes the text (`audio` events); the client speaks it. With the optional `tts`
extra the backend also synthesizes WAV (`POST /api/tts`, Kokoro-82M on its own thread, LRU cache), which
the UI prefers, falling back to the browser's speech. Mock and Demo mode never call the server.

## 4. Robustness

**Occlusion (hands and tongs while flipping).** Hands, tongs and spatulas are detected as
*occluders*. A steak that isn't detected stays `occluded` (zone, step and timer unchanged) for a
3 s grace period, and indefinitely while something covers it. **Missed detections alone never
end a zone.** Leaving a zone requires 3 s of the steak being seen elsewhere. Timers keep running
through occlusion and pause only once the steak is confirmed in a non-cooking zone.

**Identity (tracker ID switches).** Tracker IDs are temporary. The core owns the steak IDs. When a
new tracker ID appears near a hidden steak, in the same zone or in the zone the recipe expects
next, it's bound to that steak, whose ID, step and timer don't change. No new steak is created
while such a match exists.

**False positives.** Confidence thresholds, class-agnostic NMS, size/aspect limits, suppression of
"the whole pan is a steak", temporal confirmation (≥ 3 hits), zone gating, and a user "dismiss"
that remembers the region.

**Flips.** The flip is auto-detected once it's due (disturbance at the steak's position, then the
steak reappears), never earlier by default. Large *Mark flipped* and *Undo* buttons are always available.

The full list of binding rules is in [`CONTRACT.md` §5](CONTRACT.md#5-behavioral-invariants-binding-on-core-tested-by-scenario-tests).

## 5. Repository layout and ownership

| Path | Owner | What |
|---|---|---|
| `backend/shared/` | **frozen** | contract in code: `schemas.py` (wire), `types.py` + `protocols.py` (vision ↔ core) |
| `backend/vision/` | Vision | frame sources, detector (YOLO-World), filters, ByteTrack, quality metrics, dev tools |
| `backend/core/` | Core/API | identity, zones, recipe state machine, timers, flip detection, announcer, simulator |
| `backend/api/` | Core/API | FastAPI app, REST, WebSockets, MJPEG, ingest, CLI |
| `backend/tts/` | Core/API | optional local speech (Kokoro-82M): model download, synthesis, cache |
| `recipes/` | Core/API | recipes as YAML data (zones, params, steps, voice prompts per locale) |
| `frontend/` | Frontend | React UI, Mock Mode (`frontend/src/contract/` is **frozen**, generated) |
| `contract/` | **frozen** | generated JSON Schema + example fixtures shared by both sides |
| `docs/CONTRACT.md`, `pyproject.toml`, `uv.lock` | **frozen** | |
| everything else (CI, `scripts/`, root files, other docs) | integrator | |

The machine-readable map is [`scripts/boundaries.toml`](../scripts/boundaries.toml).

## 6. Parallel work (contributors and coding agents)

The three areas (vision, core/api, frontend) can be built in parallel because they only meet at the frozen contract:

- Vision has its own CLI tools and file/test sources.
- Core/API has a simulated vision pipeline.
- The frontend has a built-in Mock Mode and a mock server.

Rules:

1. Work on a branch from the `phase-1-contract` tag, and touch only your area.
   `uv run python scripts/check_boundaries.py --agent <vision|core-api|frontend>` must pass.
2. **Changing the contract** (anything frozen) goes through a contract change request: describe
   the problem, the proposed change and its compatibility, and keep working behind a local adapter.
   The integrator applies accepted changes to `backend/shared/` and `docs/CONTRACT.md`, then runs
   `uv run python scripts/export_contract.py` to regenerate the schema and TypeScript types.
3. Need a new dependency? `pyproject.toml` is frozen too: request it the same way.

## 7. Contract tooling

| Command | What it does |
|---|---|
| `uv run python scripts/export_contract.py` | pydantic → `contract/schema/contract.schema.json` → `frontend/src/contract/types.gen.ts` |
| `uv run python scripts/export_contract.py --check` | CI: fails if the generated files are stale |
| `uv run pytest backend/shared` | every fixture validates in pydantic, invalid ones are rejected, the docs' JSON parses |
| `pnpm -C frontend test` | the same fixtures validated with Ajv against the JSON Schema |

## 8. GPU acceleration

The default install uses **CPU-only PyTorch** (small download, works everywhere). If you have an
NVIDIA GPU, replace the `pytorch-cpu` index in `pyproject.toml` (`[[tool.uv.index]]`) with
the matching CUDA index (e.g. `https://download.pytorch.org/whl/cu128`) in your local checkout and
run `uv sync --extra vision`. Apple Silicon uses the default PyPI wheels (MPS) automatically.

## 9. Detector prompts

YOLO-World finds whatever its text prompts describe. Embeddings for the default prompts and some common
foods are bundled, so nothing else has to be installed. A prompt outside that vocabulary needs the CLIP text
encoder. It isn't in the `vision` extra because it's only published on GitHub (the PyPI package named
`clip` is something else). Install it by hand; when it's missing, `inference.error` shows the exact command:

```bash
uv pip install git+https://github.com/ultralytics/CLIP.git@25968bb5a14158f9f76beef10621946a54195a18
```

`uv sync` removes it again, so repeat the command after syncing.

## 10. Licensing

kitchen-copilot is licensed under the **GNU AGPL-3.0** (`AGPL-3.0-only`), the same license as
Ultralytics, which the vision pipeline uses. If you run a modified version as a network service,
the AGPL requires you to offer its source to its users.
