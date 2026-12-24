from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest

from backend.shared.schemas import DetectionSettings
from backend.vision.detectors.embeddings import DIM, TextEmbeddings, Vectors


def _no_encoder(texts: Sequence[str]) -> Vectors:
    raise AssertionError(f"CLIP must not be needed for {texts}")


def test_default_prompts_are_bundled(tmp_path: Path) -> None:
    """The first run must work without the CLIP package and its 340 MB of weights."""
    d = DetectionSettings()
    texts = [*d.target_prompts, *d.occluder_prompts, *d.distractor_prompts]
    vectors = TextEmbeddings(cache_dir=tmp_path, encoder=_no_encoder).get(texts)
    assert vectors.shape == (8, DIM) and vectors.dtype == np.float32
    assert np.linalg.norm(vectors, axis=1) == pytest.approx(1, abs=1e-5)


def test_new_prompts_are_encoded_once_and_cached_on_disk(tmp_path: Path) -> None:
    asked: list[list[str]] = []

    def encoder(texts: Sequence[str]) -> Vectors:
        asked.append(list(texts))
        return np.stack([np.full(DIM, len(t), np.float32) for t in texts])

    first = TextEmbeddings(cache_dir=tmp_path, encoder=encoder).get(["Steak", "tofu  cube", "Tofu cube"])
    assert asked == [["tofu cube"]]
    assert np.array_equal(first[1], first[2])
    again = TextEmbeddings(cache_dir=tmp_path, encoder=_no_encoder).get(["tofu cube"])
    assert np.array_equal(again[0], first[1])


def test_a_damaged_cache_file_is_encoded_again(tmp_path: Path) -> None:
    ones = lambda texts: np.ones((len(texts), DIM), np.float32)  # noqa: E731
    TextEmbeddings(cache_dir=tmp_path, encoder=ones).get(["tofu"])
    next(tmp_path.glob("*.npy")).write_bytes(b"broken")
    assert TextEmbeddings(cache_dir=tmp_path, encoder=ones).get(["tofu"]).shape == (1, DIM)
