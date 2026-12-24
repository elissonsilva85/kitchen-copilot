#!/usr/bin/env bash
# Install Kitchen Copilot on Linux, WSL2 or macOS. Safe to run again.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: ./install.sh [--no-vision] [--no-tts]

Installs the backend, the frontend, computer vision and the local neural voice,
and downloads their models, so that `make dev` then works.

  --no-vision   skip computer vision (PyTorch, Ultralytics, OpenCV)
  --no-tts      skip the neural voice (Kokoro-82M, about 340 MB of model files)
  -h, --help    show this help

Needs uv, Node.js 20.19+, pnpm and make. Skipping a part never uninstalls it.
EOF
}

vision=1
tts=1
for arg in "$@"; do
  case $arg in
    --no-vision) vision=0 ;;
    --no-tts) tts=0 ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      echo "error: unknown option: $arg" >&2
      usage >&2
      exit 2
      ;;
  esac
done

cd "$(dirname "${BASH_SOURCE[0]}")"

# ------------------------------------------------------------------ prerequisites
# Only checked, never installed: how to install them depends on your system.
missing=()
command -v make >/dev/null || missing+=("make: install it with your package manager (apt install make)")
command -v uv >/dev/null || missing+=("uv: https://docs.astral.sh/uv/getting-started/installation/")
if ! command -v node >/dev/null; then
  missing+=("Node.js 20.19 or newer: https://nodejs.org/")
elif ! node -e 'const [a, b] = process.versions.node.split(".").map(Number); process.exit(a > 20 || (a === 20 && b >= 19) ? 0 : 1)'; then
  missing+=("Node.js 20.19 or newer (found $(node --version)): https://nodejs.org/")
fi
command -v pnpm >/dev/null || missing+=("pnpm: https://pnpm.io/installation")

if ((${#missing[@]})); then
  echo "error: please install these first:" >&2
  printf '  - %s\n' "${missing[@]}" >&2
  exit 1
fi

# ------------------------------------------------------------------ install
step() { printf '\n==> %s\n' "$*"; }

step "Backend"
uv sync --inexact # --inexact keeps the optional parts of an earlier run

step "Frontend"
pnpm -C frontend install

if ((vision)); then
  step "Computer vision"
  make install-vision
  uv run python -m backend.vision.tools.download_models
fi

if ((tts)); then
  step "Neural voice"
  make install-tts
fi

step "Done"
cat <<'EOF'
Start the app:      make dev               then open http://localhost:5173
Port 8000 taken?    make dev KC_PORT=8010
No camera yet?      make dev-sim SCENARIO=two-steaks SPEED=10
EOF
