from __future__ import annotations

from pathlib import Path

import cv2
import pytest

from backend.vision import cameras
from backend.vision.cameras import FoundCamera, assign_keys

C920 = FoundCamera(0, "HD Pro Webcam C920", "/dev/video0", "046d:082d", "/sys/devices/usb1/1-2", cv2.CAP_V4L2)
DROIDCAM = FoundCamera(2, "Droidcam", "/dev/video2", None, "/sys/devices/platform/droidcam", cv2.CAP_V4L2)


def _moved(cam: FoundCamera, index: int) -> FoundCamera:
    return FoundCamera(index, cam.name, f"/dev/video{index}", cam.usb_id, cam.location, cam.backend)


def test_keys_are_readable_and_survive_index_changes() -> None:
    before = assign_keys([C920, DROIDCAM])
    after = assign_keys([_moved(DROIDCAM, 0), _moved(C920, 4)])
    assert [c.index for c in before] == [0, 2] and before[0].backend == "V4L2"
    assert before[0].camera_key.startswith("c920-") and len(before[0].camera_key) == len("c920-3f2a")
    assert {c.name: c.camera_key for c in before} == {c.name: c.camera_key for c in after}


def test_identical_cameras_get_distinct_keys_by_port() -> None:
    twin = FoundCamera(1, C920.name, "/dev/video1", C920.usb_id, "/sys/devices/usb1/1-3", C920.backend)
    keys = {c.path: c.camera_key for c in assign_keys([C920, twin])}
    swapped = {c.path: c.camera_key for c in assign_keys([_moved(twin, 0), _moved(C920, 1)])}
    assert len(set(keys.values())) == 2
    assert keys["/dev/video0"] == swapped["/dev/video1"]


def test_no_devices_on_wsl_gives_an_empty_list_and_a_hint(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(Path, "glob", lambda self, pattern: iter(()))
    monkeypatch.setattr(cameras, "is_wsl", lambda: True)
    monkeypatch.setattr(cameras, "_hinted", False)
    with caplog.at_level("INFO"):
        assert cameras.enumerate_cameras("linux") == [] and cameras.enumerate_cameras("linux") == []
    assert caplog.text.count(cameras.WSL_HINT) == 1


def test_a_broken_library_falls_back_and_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object) -> list[FoundCamera]:
        raise OSError("driver problem")

    monkeypatch.setattr(cameras, "_from_library", broken)
    monkeypatch.setattr(cameras, "_probe", lambda: [FoundCamera(0, "Camera 0")])
    assert [c.index for c in cameras.enumerate_cameras("darwin")] == [0]
    monkeypatch.setattr(cameras, "_probe", broken)
    assert cameras.enumerate_cameras("darwin") == []
