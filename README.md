# Kitchen Copilot

## ▶️ [Live Interactive Demo](https://elissonsilva85.github.io/kitchen-copilot/)

Watch a simulated cook in your browser and hear it call out each flip. Nothing to install, no backend, no
camera. Press **Start cooking**.

**A 100% local AI cooking assistant.** Point a camera at your stove, draw where the cutting board,
the griddle and the pan are, and Kitchen Copilot tracks every piece of food, times each one
separately, and tells you out loud when to flip, when to move it, and what comes next.

No cloud APIs, no accounts, no token costs. It runs on a normal computer, no GPU required.

> **Status: early development (v0.1 in progress).** Camera, detection, timers, voice and the cooking UI
> work together, and are tested with simulated cooks. It hasn't been proven at a real stove yet, and the
> stock detector still misses many steaks: see [If steaks aren't detected](#if-steaks-arent-detected).

## The flagship workflow: pan-seared steaks

1. **Prep / Raw.** Raw steaks wait on the counter. Kitchen Copilot counts them.
2. **Sear / Griddle.** Each steak gets its own timer per side (default 2:30). *"Flip Steak #1 now."*
3. **Baste / Pan.** *"Move Steak #1 to the pan with butter and herbs."* A one-minute baste timer runs.
4. *"Steak #1 is done. Let it rest."*

Several steaks can be at different stages at the same time. Each one keeps its own ID, timer and checklist.

## How it works

- **Camera.** By default the **browser** opens your camera: a USB webcam, or your phone through
  DroidCam/Iriun. A phone stream URL (`http://…`/`rtsp://…`), a video file (for testing), or a
  camera opened by the backend also work.
- **Vision.** [YOLO-World](https://docs.ultralytics.com/models/yolo-world/) open-vocabulary
  detection plus ByteTrack tracking, at 3–5 FPS on a CPU. Hands and tongs are detected too, so
  covering a steak while you flip it doesn't confuse the timers.
- **Zones.** You draw three regions on the video (Prep, Sear, Baste). A steak moving between zones drives its recipe.
- **Voice.** The browser's built-in speech (Web Speech API) or an optional local neural voice
  ([Kokoro-82M](#local-neural-voice-optional)), plus a chime and on-screen captions.
  Brazilian Portuguese by default, English included (Settings → language); the public demo speaks English.
- **Recipes are data.** Steps, zones, timer presets and voice prompts live in YAML files under `recipes/`.

Read [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the design and
[`docs/CONTRACT.md`](docs/CONTRACT.md) for the backend ↔ frontend interface.

## Quickstart (developers)

Requirements: Python 3.12+ with [uv](https://docs.astral.sh/uv/), Node.js 20.19+ with [pnpm](https://pnpm.io/).

```bash
./install.sh    # backend, frontend, vision (CPU-only PyTorch), neural voice and their models
make dev        # backend on :8000 + UI on http://localhost:5173
```

Smaller install: `./install.sh --no-vision --no-tts` (enough for the simulator below).

Port 8000 taken? `make dev KC_PORT=8010`. The detector (about 26 MB) is kept in `models/`.

Then, in Chrome or Edge:

1. Open **http://localhost:5173** and allow the camera. (Browsers only allow cameras on `localhost` or HTTPS.)
2. Click **Zones** and draw Prep, Sear and Baste. They are saved per camera and browser address, so keep
   using `localhost` rather than `127.0.0.1`.
3. Click **Enable voice**, then **Start cooking**.

No camera or steak at hand? Watch a simulated cook, ten times faster than real life:

```bash
make dev-sim SCENARIO=two-steaks SPEED=10
```

The simulator, the UI and the tests don't need the vision or tts extras: plain `uv sync` (or `make install`)
is lighter. It also *removes* the extras if they were installed; the app then starts with detection off and
says so, and speaks with the browser's voice. (`make install-vision` and `make install-tts` keep each other.)

Other useful commands: `make ci` (all checks), `make test-e2e` (browser tests). See `make help`.

### Local neural voice (optional)

```bash
make install-tts    # the tts extra, plus the model and voices (about 340 MB, once)
make dev            # restart the backend if it was running
```

The backend then speaks with [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) on the CPU, fully
offline, in English and Brazilian Portuguese. Pick the voice in **Settings → Audio**, or switch back to
**Browser Voice** there. The model is kept in `~/.cache/kitchen-copilot/kokoro/` (change it with `KC_TTS_DIR`).

A new line takes a second or a few to synthesize; repeated ones are cached and start at once. If the
server can't deliver (not installed, an error, more than 6 s), the browser's voice takes over. The model
needs about 0.5 GB of RAM. The public demo and Mock Mode always use the browser's voice.

### If steaks aren't detected

A steak starts being tracked at a confidence of 0.05. That's deliberately low, because the stock YOLO-World
model often gives real steaks low scores. Better light and a steeper view help. Don't go too close: a box
covering more than 20% of the picture is ignored (`detection.max_area`). If other things are
picked up as steaks, raise it in **Settings → Camera → Detection confidence**. A value you've changed is
saved on the server and wins over the default.

### Windows + WSL2

The backend can run inside WSL2, but WSL2 can't see USB cameras. Use **Browser camera** mode
(open the UI in Chrome or Edge on Windows) or a phone **stream URL**. Both work out of the box.

## Safety

Kitchen Copilot is a timing assistant, not a food-safety device. Timers can't tell how cooked
the inside of your food is. **Use a thermometer** to check doneness. Mount the camera well
away from heat, steam and grease, and never leave a hot stove unattended.

## License

[GNU AGPL-3.0](LICENSE) (`AGPL-3.0-only`). The vision pipeline is built on Ultralytics, which is
AGPL-3.0 licensed, so this whole project uses the same license. You're free to use, study, modify
and share it. If you offer a modified version as a network service, you must share its source code
under the same license.

The optional neural voice uses the Kokoro-82M weights (Apache-2.0), kokoro-onnx (MIT), and phonemizer
with espeak-ng (both GPL-3.0).
