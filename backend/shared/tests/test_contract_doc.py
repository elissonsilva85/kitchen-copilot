"""docs/CONTRACT.md stays trustworthy: its JSON examples parse, and its key facts match the code."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from backend.shared import schemas

DOC = Path(__file__).resolve().parents[3] / "docs" / "CONTRACT.md"
TEXT = DOC.read_text()
JSON_BLOCKS = re.findall(r"```json\n(.*?)```", TEXT, flags=re.S)


@pytest.mark.parametrize("block", JSON_BLOCKS, ids=[f"json-block-{i}" for i in range(len(JSON_BLOCKS))])
def test_json_examples_parse(block: str) -> None:
    """Each ```json block is one JSON value, or one JSON value per line (variant lists)."""
    try:
        json.loads(block)
    except json.JSONDecodeError:
        for line in filter(None, (ln.strip() for ln in block.splitlines())):
            json.loads(line)


def test_documented_protocol_version_matches_code() -> None:
    assert f"protocol v{schemas.PROTOCOL_VERSION}" in TEXT


def test_documented_endpoint_count() -> None:
    rows = re.findall(r"^\| \d+ \| `(GET|POST|PUT|PATCH|DELETE) ", TEXT, flags=re.M)
    assert len(rows) == 23
