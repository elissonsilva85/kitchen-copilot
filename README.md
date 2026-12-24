# kitchen-copilot

**A 100% local AI cooking assistant.** Point a camera at your stove, draw where the cutting board,
the griddle and the pan are, and kitchen-copilot tracks every piece of food, times each one
separately, and tells you out loud when to flip, when to move it, and what comes next.

No cloud APIs, no accounts, no token costs. It runs on a normal computer, no GPU required.

> **Status: early development (v0.1 in progress).** The interface contract and project skeleton
> are in place. Detection, timers and the cooking UI are being built. Not usable for cooking yet.

## The flagship workflow: pan-seared steaks

1. **Prep / Raw.** Raw steaks wait on the counter. kitchen-copilot counts them.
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
- **Voice.** The browser's built-in speech (Web Speech API), plus a chime and on-screen captions.
  English by default, with Brazilian Portuguese planned.
- **Recipes are data.** Steps, zones, timer presets and voice prompts live in YAML files under `recipes/`.

Read [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the design and
[`docs/CONTRACT.md`](docs/CONTRACT.md) for the backend ↔ frontend interface.

## Quickstart (developers)

Requirements: Python 3.12+ with [uv](https://docs.astral.sh/uv/), Node.js 20.19+ with [pnpm](https://pnpm.io/).

```bash
uv sync                     # backend + dev tools (light: no OpenCV/torch)
pnpm -C frontend install    # frontend
make dev                    # backend on :8000 + UI on http://localhost:5173
```

At this stage the UI only shows "Connected — protocol v1.0". The backend is a fixture server that
replays example messages from the contract.

Computer vision dependencies (CPU-only PyTorch, Ultralytics, OpenCV) are an optional extra:

```bash
uv sync --extra vision
```

Other useful commands: `make test`, `make lint`, `make contract-check`. See the `Makefile`.

### Windows + WSL2

The backend can run inside WSL2, but WSL2 can't see USB cameras. Use **Browser camera** mode
(open the UI in Chrome or Edge on Windows) or a phone **stream URL**. Both work out of the box.

## Safety

kitchen-copilot is a timing assistant, not a food-safety device. Timers can't tell how cooked
the inside of your food is. **Use a thermometer** to check doneness. Mount the camera well
away from heat, steam and grease, and never leave a hot stove unattended.

## License

[GNU AGPL-3.0](LICENSE) (`AGPL-3.0-only`). The vision pipeline is built on Ultralytics, which is
AGPL-3.0 licensed, so this whole project uses the same license. You're free to use, study, modify
and share it. If you offer a modified version as a network service, you must share its source code
under the same license.
