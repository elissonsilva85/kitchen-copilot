from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import pytest

from backend.vision.tests.helpers import blank
from backend.vision.tools import bench, list_cameras, preview, record
from backend.vision.tools.common import ingest_jpeg, parse_source, replay_files


def test_source_syntax(tmp_path: Path) -> None:
    assert parse_source("0").spec.device_index == 0
    assert parse_source("key:c920-3f2a").spec.camera_key == "c920-3f2a"
    assert parse_source("http://10.0.0.2:4747/video").spec.mode == "url"
    assert parse_source("rtsp://10.0.0.2/live").spec.mode == "url"
    assert parse_source("test").spec.mode == "test"
    spec = parse_source("file:clip.mp4", loop=False).spec
    assert spec.path == str(Path("clip.mp4").resolve()) and not spec.loop
    for bad in ("nonsense", "file:", f"ingest-replay:{tmp_path}"):
        with pytest.raises(argparse.ArgumentTypeError):
            parse_source(bad)


def test_replay_frames_are_ordered_and_downscaled_like_the_browser(tmp_path: Path) -> None:
    for name in ("f10.jpg", "f2.jpg", "f1.JPG"):
        cv2.imwrite(str(tmp_path / name.replace("JPG", "jpg")), blank(1920, 1080))
    assert [p.name for p in replay_files(tmp_path)] == ["f1.jpg", "f2.jpg", "f10.jpg"]
    jpeg = ingest_jpeg(tmp_path / "f1.jpg")
    (tmp_path / "small.jpg").write_bytes(jpeg)
    small = cv2.imread(str(tmp_path / "small.jpg"))
    assert small is not None and small.shape == (540, 960, 3)


def _run(monkeypatch: pytest.MonkeyPatch, module: object, *args: str) -> None:
    monkeypatch.setattr(sys, "argv", ["tool", *args])
    module.main()  # type: ignore[attr-defined]


def test_record_then_replay_as_browser_frames_then_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    frames, out = tmp_path / "frames", tmp_path / "preview.mp4"
    _run(
        monkeypatch, record, "--source", "test", "--out", str(frames), "--seconds", "0.6", "--jpeg-fps", "10"
    )
    assert len(replay_files(frames)) == 6
    _run(
        monkeypatch,
        preview,
        *("--source", f"ingest-replay:{frames}", "--detector", "fake-empty", "--fps", "10"),
        *("--headless", "--seconds", "0.8", "--out", str(out)),
    )
    assert "fake-empty" in capsys.readouterr().out
    capture = cv2.VideoCapture(str(out))
    assert capture.read()[1].shape == (540, 960, 3)


def test_record_refuses_to_overwrite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "x.mp4").write_bytes(b"precious")
    with pytest.raises(SystemExit):
        _run(monkeypatch, record, "--source", "test", "--out", str(tmp_path / "x.mp4"))
    assert (tmp_path / "x.mp4").read_bytes() == b"precious"


def test_bench_prints_a_table(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(bench, "_WARMUP_S", 0.3)
    _run(
        monkeypatch,
        bench,
        "--source",
        "test",
        "--seconds",
        "0.5",
        "--imgsz",
        "640",
        "--detector",
        "fake-oracle",
    )
    assert "| fake-oracle | 640 |" in capsys.readouterr().out


def test_list_cameras_prints_something(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _run(monkeypatch, list_cameras)
    assert capsys.readouterr().out.strip()
