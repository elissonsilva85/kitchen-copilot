"""Fetch the Kokoro-82M model and voices once (about 340 MB), so voice synthesis works offline.

python -m backend.tts.download          # `make install-tts` does this
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import IO

from backend.tts.files import MODEL_FILES, RELEASE_URL, ModelFile, default_model_dir

CHUNK = 1 << 20

Opener = Callable[[str], IO[bytes]]


class DownloadError(Exception):
    pass


def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _open(url: str) -> IO[bytes]:
    response: IO[bytes] = urllib.request.urlopen(url, timeout=60)
    return response


def fetch(name: str, expected: ModelFile, directory: Path, opener: Opener = _open) -> bool:
    """Download one file unless it's already there and intact. ``True`` if it was downloaded.

    It's written next to its destination and renamed once verified, so the server never sees half a file.
    """
    target = directory / name
    if target.is_file() and target.stat().st_size == expected.size and _sha256(target) == expected.sha256:
        return False
    directory.mkdir(parents=True, exist_ok=True)
    partial = directory / f"{name}.part"
    digest = hashlib.sha256()
    done, shown = 0, -1
    try:
        with opener(f"{RELEASE_URL}/{name}") as source, partial.open("wb") as sink:
            while chunk := source.read(CHUNK):
                sink.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                percent = min(100, done * 100 // expected.size)
                if sys.stderr.isatty() and percent != shown:
                    shown = percent
                    print(f"\r{name}: {percent}%", end="", file=sys.stderr, flush=True)
        if shown >= 0:
            print(file=sys.stderr)
        if digest.hexdigest() != expected.sha256:
            raise DownloadError(f"{name}: checksum mismatch, the download is incomplete or was altered")
        os.replace(partial, target)
    except OSError as exc:
        raise DownloadError(f"{name}: {exc}") from exc
    finally:
        partial.unlink(missing_ok=True)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--dir", type=Path, help="default: $KC_TTS_DIR or ~/.cache/kitchen-copilot/kokoro")
    directory: Path = parser.parse_args().dir or default_model_dir()
    try:
        for name, expected in MODEL_FILES.items():
            status = "downloaded" if fetch(name, expected, directory) else "already there"
            print(f"{name}: {status}")
    except DownloadError as exc:
        raise SystemExit(f"error: {exc}") from exc
    print(f"Ready. Files are in {directory.resolve()}")


if __name__ == "__main__":
    main()
