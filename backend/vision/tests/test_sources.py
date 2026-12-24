from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import cv2
import numpy as np
import pytest

from backend.shared.types import CameraInfo, SourceError, SourceSpec
from backend.vision import cameras
from backend.vision.sources import device_source
from backend.vision.sources.base import EndOfStream, FrameSource, SourceOpenError, SourceReadError
from backend.vision.sources.device_source import DeviceSource
from backend.vision.sources.factory import create_source
from backend.vision.sources.file_source import FileSource
from backend.vision.sources.ingest_source import MAX_JPEG_BYTES, IngestSource, jpeg_size
from backend.vision.sources.pattern_source import HAND_START_S, PatternSource, scene_truth
from backend.vision.sources.url_source import UrlSource, mask_url
from backend.vision.tests.helpers import SystemClock, blank

CLOCK = SystemClock()


def _jpeg(width: int = 64, height: int = 48) -> bytes:
    data: bytes = cv2.imencode(".jpg", blank(width, height))[1].tobytes()
    return data


@pytest.fixture(scope="module")
def video(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """1 s at 20 FPS; the brightness of each frame encodes its index."""
    path = tmp_path_factory.mktemp("video") / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"mp4v"), 20, (160, 96))
    for i in range(20):
        writer.write(blank(160, 96, 10 + i * 10))
    writer.release()
    return path


# ---------------------------------------------------------------------- factory


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        (SourceSpec(mode="device"), "exactly one"),
        (SourceSpec(mode="device", device_index=0, camera_key="c920-3f2a"), "exactly one"),
        (SourceSpec(mode="device", device_index=64), "between 0 and 63"),
        (SourceSpec(mode="device", camera_key="nope-0000"), "Unknown camera"),
        (SourceSpec(mode="url"), "needs a url"),
        (SourceSpec(mode="url", url="ftp://host/x"), "must start with"),
        (SourceSpec(mode="url", url="http://"), "no valid host"),
        (SourceSpec(mode="url", url="http://host:port/x"), "no valid host"),
        (SourceSpec(mode="url", url="http://host/" + "x" * 2048), "must start with"),
        (SourceSpec(mode="file"), "needs a path"),
        (SourceSpec(mode="file", path="notes.txt"), "must be one of"),
        (SourceSpec(mode="file", path="missing.mp4"), "not found"),
    ],
)
def test_invalid_specs_are_rejected_synchronously(
    spec: SourceSpec, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cameras, "enumerate_cameras", lambda: [])
    with pytest.raises(SourceError, match=message) as error:
        create_source(spec, CLOCK)
    assert error.value.code == "source_invalid"


def test_relative_files_resolve_inside_the_data_dir_only(
    video: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "data"
    (data / "recordings").mkdir(parents=True)
    (data / "recordings" / "a.mp4").write_bytes(video.read_bytes())
    (tmp_path / "secret.mp4").write_bytes(b"x")
    monkeypatch.setenv("KC_DATA_DIR", str(data))
    for path in ("recordings/a.mp4", "data/recordings/a.mp4", str(data / "recordings" / "a.mp4")):
        assert isinstance(create_source(SourceSpec(mode="file", path=path), CLOCK), FileSource)
    with pytest.raises(SourceError, match="not found"):
        create_source(SourceSpec(mode="file", path="../secret.mp4"), CLOCK)


def test_other_modes() -> None:
    assert isinstance(create_source(SourceSpec(mode="browser"), CLOCK), IngestSource)
    assert isinstance(create_source(SourceSpec(mode="test"), CLOCK), PatternSource)


# ---------------------------------------------------------------------- file


def _read_all(source: FrameSource) -> list[Any]:
    frames = []
    source.open()
    with pytest.raises(EndOfStream):
        while True:
            frames.append(source.read())
    source.close()
    return frames


def test_lossless_replay_returns_every_frame_with_video_time(video: Path) -> None:
    frames = _read_all(FileSource(video, loop=False, realtime=False))
    assert [f.media_ms for f in frames] == [i * 50 for i in range(20)]
    values = [float(f.image.mean()) for f in frames]
    assert values == sorted(values)


def test_realtime_replay_is_paced(video: Path) -> None:
    started = time.monotonic()
    frames = _read_all(FileSource(video, loop=False, realtime=True))
    assert len(frames) == 20
    assert time.monotonic() - started == pytest.approx(0.95, rel=0.15)


def test_loop_keeps_media_time_monotonic(video: Path) -> None:
    source = FileSource(video, loop=True, realtime=False)
    source.open()
    times = [f.media_ms for f in (source.read() for _ in range(45)) if f and f.media_ms is not None]
    assert times == [i * 50 for i in range(45)]
    source.close()


def test_cancel_interrupts_pacing(video: Path) -> None:
    source = FileSource(video, loop=True, realtime=True)
    source.open()
    source._epoch += 60  # the next frame is due in a minute
    threading.Timer(0.05, source.cancel).start()
    started = time.monotonic()
    assert source.read() is None and time.monotonic() - started < 1
    source.close()


def test_an_unreadable_file_fails_for_good(tmp_path: Path) -> None:
    path = tmp_path / "broken.mp4"
    path.write_bytes(b"not a video")
    with pytest.raises(SourceOpenError) as error:
        FileSource(path, loop=True, realtime=True).open()
    assert not error.value.retriable


# ---------------------------------------------------------------------- browser ingest


def test_jpeg_header_check() -> None:
    good = _jpeg(320, 200)
    assert jpeg_size(good) == (320, 200)
    for bad in (b"", b"hello", good[:200], good[: len(good) // 2], b"\xff\xd8\xff\xd9", b"\x89PNG" + good):
        assert jpeg_size(bad) is None


def test_ingest_decodes_the_newest_frame_and_stamps_its_arrival() -> None:
    source = IngestSource(CLOCK)
    source.open()
    before = CLOCK.mono_ms()
    assert source.push(_jpeg(64, 48)) and source.push(_jpeg(80, 40))
    arrived = CLOCK.mono_ms()
    time.sleep(0.03)
    frame = source.read()
    assert frame is not None and frame.image.shape == (40, 80, 3)
    assert frame.mono_ms is not None and before <= frame.mono_ms <= arrived
    assert source.read() is None  # one slot: the first frame is gone


def test_ingest_rejects_unusable_frames() -> None:
    source = IngestSource(CLOCK)
    good = _jpeg()
    assert not source.push(b"\xff\xd8" + b"\0" * MAX_JPEG_BYTES + b"\xff\xd9")
    assert not source.push(good[:-10])
    start = good.index(b"\xff\xc0")
    bomb = good[: start + 5] + b"\xff\xff\xff\xff" + good[start + 9 :]
    assert jpeg_size(bomb) == (65535, 65535) and not source.push(bomb)
    source.cancel()
    assert not source.push(good)


def test_a_frame_that_only_fails_in_the_decoder_is_skipped() -> None:
    source = IngestSource(CLOCK)
    good = _jpeg()
    start = good.index(b"\xff\xc0")
    broken = good[: start + 11] + b"\x00" * 6 + good[start + 17 :]  # invalid component table
    assert source.push(broken)
    assert source.read() is None and source.decode_errors == 1
    assert source.push(good) and source.read() is not None


# ---------------------------------------------------------------------- url


class _MjpegHandler(BaseHTTPRequestHandler):
    frames_per_connection: ClassVar[int] = 400

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.end_headers()
        try:
            for i in range(self.frames_per_connection):
                jpeg = cv2.imencode(".jpg", blank(320, 180, 20 + i % 200))[1].tobytes()
                head = f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpeg)}\r\n\r\n"
                self.wfile.write(head.encode() + jpeg + b"\r\n")
                time.sleep(0.01)
        except OSError:
            pass  # the client left

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def mjpeg_url() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MjpegHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    yield f"http://user:hunter2@127.0.0.1:{server.server_port}/video"
    server.shutdown()
    server.server_close()


def test_url_source_reads_an_mjpeg_stream(mjpeg_url: str) -> None:
    source = UrlSource(mjpeg_url)
    source.open()
    for _ in range(5):
        frame = source.read()
        assert frame is not None and frame.image.shape == (180, 320, 3)
    source.close()
    assert "hunter2" not in source.label


def test_url_errors_never_leak_credentials() -> None:
    source = UrlSource("http://user:hunter2@127.0.0.1:9/video?token=abc")
    with pytest.raises(SourceOpenError) as error:
        source.open()
    assert str(error.value) == "Could not open http://***@127.0.0.1:9/video?token=***"
    with pytest.raises(SourceReadError):
        source.read()


@pytest.mark.parametrize(
    ("url", "masked"),
    [
        ("rtsp://user:pass@host:8554/live", "rtsp://***@host:8554/live"),
        ("rtsp://user:p@ss@host/live", "rtsp://***@host/live"),
        ("http://192.168.0.12:4747/video", "http://192.168.0.12:4747/video"),
        ("http://h/v?user=me&password=x&fps=30", "http://h/v?user=***&password=***&fps=30"),
        ("http://h/v?access_token=x#frag", "http://h/v?access_token=***#frag"),
        ("http://h/me@home?mail=a@b", "http://h/me@home?mail=a@b"),
    ],
)
def test_mask_url(url: str, masked: str) -> None:
    assert mask_url(url) == masked


# ---------------------------------------------------------------------- device


class _FakeCapture:
    """Stands in for ``cv2.VideoCapture``. Ignores the requested size, like many cameras do."""

    opened: ClassVar[list[tuple[int, int]]] = []
    working: ClassVar[set[int]] = set()
    calls: ClassVar[list[int]] = []
    frames_left: ClassVar[int] = 1000

    def __init__(self, index: int, backend: int) -> None:
        self.opened.append((index, backend))
        self._ok = index in self.working

    def isOpened(self) -> bool:
        return self._ok

    def set(self, prop: int, value: float) -> bool:
        self.calls.append(prop)
        return False

    def read(self) -> tuple[bool, Any]:
        if type(self).frames_left <= 0:
            return False, None
        type(self).frames_left -= 1
        return True, np.zeros((480, 640, 3), np.uint8)

    def release(self) -> None:
        pass


@pytest.fixture
def fake_capture(monkeypatch: pytest.MonkeyPatch) -> type[_FakeCapture]:
    _FakeCapture.opened, _FakeCapture.calls, _FakeCapture.frames_left = [], [], 1000
    _FakeCapture.working = {0, 3}
    monkeypatch.setattr(cv2, "VideoCapture", _FakeCapture)
    return _FakeCapture


def _camera(index: int) -> CameraInfo:
    return CameraInfo("c920-3f2a", index, "HD Pro Webcam C920", f"/dev/video{index}", "V4L2")


def _device(index: int | None = None, key: str | None = None) -> DeviceSource:
    return DeviceSource(device_index=index, camera_key=key, width=1280, height=720, fps=30)


def test_device_by_index_sets_mjpg_first_and_learns_its_key(
    fake_capture: type[_FakeCapture], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cameras, "enumerate_cameras", lambda: [_camera(0)])
    source = _device(index=0)
    source.open()
    assert fake_capture.calls[:2] == [cv2.CAP_PROP_FOURCC, cv2.CAP_PROP_FRAME_WIDTH]
    assert cv2.CAP_PROP_BUFFERSIZE in fake_capture.calls
    assert source.camera_key == "c920-3f2a" and source.label == "HD Pro Webcam C920"
    frame = source.read()
    assert frame is not None and frame.image.shape == (480, 640, 3)


def test_device_by_key_follows_the_camera_to_a_new_index(
    fake_capture: type[_FakeCapture], monkeypatch: pytest.MonkeyPatch
) -> None:
    index = [0]
    monkeypatch.setattr(cameras, "enumerate_cameras", lambda: [_camera(index[0])])
    source = _device(key="c920-3f2a")
    source.open()
    source.close()
    index[0] = 3
    source.open()
    assert [i for i, _ in fake_capture.opened] == [0, 3]
    monkeypatch.setattr(cameras, "enumerate_cameras", lambda: [])
    with pytest.raises(SourceOpenError, match="not connected"):
        source.open()


def test_unplugging_raises_a_read_error(
    fake_capture: type[_FakeCapture], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cameras, "enumerate_cameras", lambda: [])
    fake_capture.frames_left = 2
    source = _device(index=0)
    source.open()
    assert source.read() and source.read()
    with pytest.raises(SourceReadError):
        source.read()


def test_backends_are_tried_in_order(
    fake_capture: type[_FakeCapture], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cameras, "enumerate_cameras", lambda: [])
    windows = device_source.capture_backends("win32")
    assert windows == (cv2.CAP_MSMF, cv2.CAP_DSHOW)
    monkeypatch.setattr(device_source, "capture_backends", lambda: windows)
    with pytest.raises(SourceOpenError, match="Could not open camera 7"):
        _device(index=7).open()
    assert fake_capture.opened == [(7, cv2.CAP_MSMF), (7, cv2.CAP_DSHOW)]


# ---------------------------------------------------------------------- test pattern


def test_the_hand_periodically_hides_exactly_one_steak() -> None:
    def labels(t: float) -> list[str]:
        return [d.label for d in scene_truth(t)]

    assert labels(0) == ["raw steak", "steak", "seared steak"]
    assert labels(HAND_START_S + 1) == ["raw steak", "seared steak", "hand"]
    assert all(0 <= v <= 1 for t in range(60) for d in scene_truth(t / 2) for v in d.bbox.xyxy)


def test_pattern_frames_match_their_truth() -> None:
    source = PatternSource(640, 360)
    image, truth = source.render(0), scene_truth(0)
    for det in truth:
        cx, cy = det.bbox.center
        blue, _, red = (int(v) for v in image[int(cy * 360) + 14, int(cx * 640)])
        assert red > blue + 30, det.label
