from __future__ import annotations

import threading

import pytest

from backend.shared.schemas import DetectionSettings
from backend.vision.detectors.base import DetectorError, PromptSet
from backend.vision.detectors.fake import OracleDetector
from backend.vision.detectors.loader import DetectorLoader
from backend.vision.tests.helpers import wait_until


def prompts(*targets: str) -> PromptSet:
    return PromptSet.from_settings(DetectionSettings(target_prompts=list(targets)))


def test_prompts_keep_order_and_roles_without_duplicates() -> None:
    settings = DetectionSettings(
        target_prompts=[" raw  steak ", "Steak", "steak", ""],
        occluder_prompts=["hand", "steak"],
        distractor_prompts=["plate"],
    )
    p = PromptSet.from_settings(settings)
    assert p.texts == ("raw steak", "Steak", "hand", "plate")
    assert p.roles == ("target", "target", "occluder", "distractor")


def test_blank_targets_are_rejected() -> None:
    with pytest.raises(DetectorError):
        prompts(" ", "")


def test_the_old_detector_serves_until_the_new_one_is_ready() -> None:
    release = threading.Event()

    def factory(p: PromptSet) -> OracleDetector:
        if "slow" in p.texts:
            release.wait(3)
        return OracleDetector(p)

    loader = DetectorLoader(factory)
    loader.request(prompts("steak"))
    assert loader.detector is None
    loader.start()
    wait_until(lambda: loader.detector is not None)
    first = loader.detector
    loader.request(prompts("slow"))
    assert loader.detector is first
    release.set()
    wait_until(lambda: loader.detector is not first)
    loader.stop(1)


def test_a_permanent_failure_is_reported_and_keeps_the_last_good_detector() -> None:
    calls: list[str] = []

    def factory(p: PromptSet) -> OracleDetector:
        calls.append(p.texts[0])
        if p.texts[0] == "bad":
            raise DetectorError("needs CLIP", retriable=False)
        return OracleDetector(p)

    loader = DetectorLoader(factory, retry_min_s=0.01)
    loader.request(prompts("steak"))
    loader.start()
    wait_until(lambda: loader.detector is not None)
    good = loader.detector
    loader.request(prompts("bad"))
    wait_until(lambda: loader.error == "needs CLIP")
    assert loader.detector is good and calls == ["steak", "bad"]
    loader.request(prompts("steak"))  # back to the loaded prompts: no rebuild, no error
    assert loader.error is None and loader.detector is good
    loader.reject("No valid target prompt")
    assert loader.error == "No valid target prompt" and loader.detector is good
    loader.stop(1)
    assert calls == ["steak", "bad"]


def test_a_temporary_failure_is_retried() -> None:
    attempts: list[int] = []

    def factory(p: PromptSet) -> OracleDetector:
        attempts.append(1)
        if len(attempts) < 3:
            raise RuntimeError("network down")
        return OracleDetector(p)

    loader = DetectorLoader(factory, retry_min_s=0.01)
    loader.request(prompts("steak"))
    loader.start()
    wait_until(lambda: loader.detector is not None)
    assert len(attempts) == 3 and loader.error is None
    loader.stop(1)


def test_stop_interrupts_a_retry_wait() -> None:
    def factory(p: PromptSet) -> OracleDetector:
        raise RuntimeError("network down")

    loader = DetectorLoader(factory, retry_min_s=60)
    loader.request(prompts("steak"))
    loader.start()
    wait_until(lambda: loader.error is not None)
    loader.stop(1)
    assert loader._thread is not None and not loader._thread.is_alive()
