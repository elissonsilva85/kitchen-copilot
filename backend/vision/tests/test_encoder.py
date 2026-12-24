from __future__ import annotations

import asyncio
from typing import Any

import cv2
import numpy as np
import pytest

from backend.shared.types import SourceError
from backend.vision import encoder as encoder_module
from backend.vision.encoder import JpegEncoder
from backend.vision.frame_buffer import LatestFrame
from backend.vision.tests.helpers import blank, eventually


class Rig:
    def __init__(self, max_side: int = 1280) -> None:
        self.buffer = LatestFrame()
        self.generation = self.buffer.begin_generation()
        self.encoder = JpegEncoder(self.buffer, quality=75, max_side=max_side)
        self.encoder.attach(asyncio.get_running_loop())

    async def capture(self, width: int = 64, height: int = 48) -> int:
        """Publish and offer a frame from another thread, like the capture thread does."""

        def work() -> int:
            frame = self.buffer.put(blank(width, height), generation=self.generation, mono_ms=0, wall_ms=0)
            assert frame is not None
            self.encoder.offer(frame)
            return frame.frame_id

        return await asyncio.to_thread(work)


def _decode(jpeg: bytes) -> Any:
    return cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)


async def test_nothing_is_encoded_while_nobody_watches() -> None:
    rig = Rig()
    for _ in range(5):
        await rig.capture()
    assert rig.encoder.encoded_count == 0


async def test_one_encode_is_shared_by_all_clients() -> None:
    rig = Rig()
    last = 0
    for _ in range(5):
        clients = [asyncio.create_task(rig.encoder.next(last)) for _ in range(3)]
        await asyncio.sleep(0.01)
        last = await rig.capture()
        results = await asyncio.gather(*clients)
        assert {r[0] for r in results} == {last} and len({id(r[1]) for r in results}) == 1
    assert rig.encoder.encoded_count == 5
    fps, clients_seen = rig.encoder.stats()
    assert clients_seen == 3 and fps > 0


async def test_a_late_client_gets_the_current_frame_immediately() -> None:
    rig = Rig()
    frame_id = await rig.capture()
    results = await asyncio.wait_for(asyncio.gather(*(rig.encoder.next(0) for _ in range(3))), 1)
    assert [r[0] for r in results] == [frame_id] * 3 and rig.encoder.encoded_count == 1


async def test_encoding_stops_soon_after_the_last_client_leaves(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(encoder_module, "IDLE_AFTER_S", 0.05)
    rig = Rig()
    client = asyncio.create_task(rig.encoder.next(0))
    await asyncio.sleep(0)
    client.cancel()
    await asyncio.sleep(0.08)
    await rig.capture()
    assert rig.encoder.encoded_count == 0 and rig.encoder.stats()[1] == 0


async def test_latest_encodes_on_demand_once_and_shrinks_large_frames() -> None:
    rig = Rig(max_side=320)
    assert rig.encoder.latest() is None
    frame_id = await rig.capture(1280, 720)
    first, second = rig.encoder.latest(), rig.encoder.latest()
    assert first is not None and first is second and first[0] == frame_id
    assert _decode(first[1]).shape == (180, 320, 3) and rig.encoder.encoded_count == 1


async def test_a_new_source_never_serves_the_old_picture() -> None:
    rig = Rig()
    old_id = await rig.capture()
    assert rig.encoder.latest() is not None
    rig.generation = rig.buffer.begin_generation()
    assert rig.encoder.latest() is None
    waiting = asyncio.create_task(rig.encoder.next(old_id))
    await asyncio.sleep(0.02)
    assert not waiting.done()
    new_id = await rig.capture()
    assert (await asyncio.wait_for(waiting, 1))[0] == new_id > old_id


async def test_stopping_releases_waiting_clients() -> None:
    rig = Rig()
    waiting = asyncio.create_task(rig.encoder.next(0))
    await eventually(lambda: rig.encoder._waiters)
    rig.encoder.detach()
    with pytest.raises(SourceError):
        await asyncio.wait_for(waiting, 1)
