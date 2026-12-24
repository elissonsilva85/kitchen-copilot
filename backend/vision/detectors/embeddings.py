"""CLIP text embeddings for YOLO-World prompts, cached per prompt.

A prompt's embedding doesn't depend on the other prompts, so caching them one by one (instead of
saving a whole model per prompt list) means any combination of known prompts loads instantly. The
default prompts and a small kitchen vocabulary ship with the package. CLIP itself (a separate
package plus 340 MB of weights) is only needed for a prompt never seen before.
"""

from __future__ import annotations

import hashlib
import importlib
import logging
import os
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import numpy.typing as npt

from backend.vision.detectors import _ultralytics
from backend.vision.paths import models_dir

log = logging.getLogger(__name__)

Vectors = npt.NDArray[np.float32]
BUNDLED = Path(__file__).with_name("clip_vit_b32_kitchen.npz")
DIM = 512


def encode_with_clip(texts: Sequence[str]) -> Vectors:
    """Run the CLIP ViT-B/32 text encoder (downloads its weights into the models dir on first use)."""
    _ultralytics.import_ultralytics()
    _ultralytics.require_clip()
    text_model = importlib.import_module("ultralytics.nn.text_model")
    log.info("Encoding %d new prompt(s) with CLIP", len(texts))
    model = text_model.build_text_model("clip:ViT-B/32", device="cpu")
    vectors: Vectors = model.encode_text(model.tokenize(list(texts))).cpu().numpy().astype(np.float32)
    return vectors


def _key(text: str) -> str:
    return " ".join(text.lower().split())


def _normalized(vectors: npt.NDArray[np.floating]) -> Vectors:
    v = vectors.astype(np.float32)
    result: Vectors = v / np.linalg.norm(v, axis=-1, keepdims=True)
    return result


class TextEmbeddings:
    def __init__(
        self,
        *,
        bundled: Path = BUNDLED,
        cache_dir: Path | None = None,
        encoder: Callable[[Sequence[str]], Vectors] = encode_with_clip,
    ) -> None:
        self._cache_dir = cache_dir or models_dir() / "embeddings" / "clip-vit-b32"
        self._encoder = encoder
        self._known: dict[str, Vectors] = {}
        if bundled.is_file():
            with np.load(bundled, allow_pickle=False) as data:
                vectors = _normalized(data["vectors"])
                self._known = {str(t): v for t, v in zip(data["texts"], vectors, strict=True)}

    def get(self, texts: Sequence[str]) -> Vectors:
        """Unit vectors, one row per text."""
        keys = [_key(t) for t in texts]
        missing = [k for k in dict.fromkeys(keys) if not self._load(k)]
        if missing:
            for key, vector in zip(missing, _normalized(self._encoder(missing)), strict=True):
                self._known[key] = vector
                self._store(key, vector)
        return np.stack([self._known[k] for k in keys])

    def _path(self, key: str) -> Path:
        return self._cache_dir / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.npy"

    def _load(self, key: str) -> bool:
        if key in self._known:
            return True
        try:
            vector = np.load(self._path(key), allow_pickle=False)
        except (OSError, ValueError):  # missing or damaged: encode again
            return False
        if vector.shape != (DIM,):
            return False
        self._known[key] = vector
        return True

    def _store(self, key: str, vector: Vectors) -> None:
        path = self._path(key)
        partial = path.with_name(f"{path.stem}.{os.getpid()}.part.npy")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.save(partial, vector, allow_pickle=False)
            partial.replace(path)
        except OSError as exc:
            log.warning("Could not cache a prompt embedding: %s", exc)
