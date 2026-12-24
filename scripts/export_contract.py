"""Export the wire contract: pydantic models → JSON Schema → TypeScript types.

    uv run python scripts/export_contract.py          # regenerate
    uv run python scripts/export_contract.py --check  # CI: fail if generated files are stale

Outputs (both FROZEN, never hand-edited):
  contract/schema/contract.schema.json   draft-07 JSON Schema (used by Ajv in the frontend)
  frontend/src/contract/types.gen.ts     TypeScript types (via json-schema-to-typescript)

Requires `pnpm -C frontend install` (for json-schema-to-typescript).
"""

from __future__ import annotations

import argparse
import difflib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from pydantic.json_schema import models_json_schema

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.shared import schemas  # noqa: E402

SCHEMA_OUT = ROOT / "contract" / "schema" / "contract.schema.json"
TS_OUT = ROOT / "frontend" / "src" / "contract" / "types.gen.ts"
TS_GEN = ROOT / "scripts" / "gen_ts_types.mjs"


def _to_draft07(node: Any, *, keep_title: bool = False) -> Any:
    """Normalize pydantic's 2020-12 output into draft-07 that Ajv and json2ts both understand."""
    if isinstance(node, list):
        return [_to_draft07(item) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        # draft-07: siblings of $ref are ignored; dropping them (e.g. pydantic's `default`)
        # stops json2ts from emitting duplicate types such as `AudioSettings1`.
        return {"$ref": str(node["$ref"]).replace("#/$defs/", "#/definitions/")}
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key == "title" and not keep_title:
            continue  # property titles make json2ts emit noisy aliases
        if key == "discriminator":
            continue  # OpenAPI keyword; oneOf + const already discriminate
        if key == "prefixItems":
            out["items"] = _to_draft07(value)
            out["additionalItems"] = False
            continue
        out[key] = _to_draft07(value)
    return out


def build_schema() -> dict[str, Any]:
    keys, top = models_json_schema(
        list(schemas.EXPORTED_MODELS), ref_template="#/$defs/{model}", title="KitchenCopilotContract"
    )
    defs = {name: _to_draft07(defn, keep_title=True) for name, defn in sorted(top.get("$defs", {}).items())}
    index = {
        model.__name__: {"$ref": ref["$ref"].replace("#/$defs/", "#/definitions/")}
        for (model, _mode), ref in keys.items()
    }
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "$id": "https://github.com/kitchen-copilot/kitchen-copilot/contract/v1",
        "title": "ContractIndex",
        "description": (
            f"kitchen-copilot wire contract, protocol {schemas.PROTOCOL_VERSION}. "
            "GENERATED from backend/shared/schemas.py — do not edit."
        ),
        "type": "object",
        "properties": dict(sorted(index.items())),
        "additionalProperties": False,
        "definitions": defs,
    }


def render_schema() -> str:
    return json.dumps(build_schema(), indent=2, ensure_ascii=False) + "\n"


def render_ts(schema_text: str) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        schema_path = Path(tmp) / "contract.schema.json"
        ts_path = Path(tmp) / "types.gen.ts"
        schema_path.write_text(schema_text)
        try:
            subprocess.run(["node", str(TS_GEN), str(schema_path), str(ts_path)], check=True, cwd=ROOT)
        except FileNotFoundError:
            sys.exit("node is required (and `pnpm -C frontend install`) to generate TypeScript types")
        return ts_path.read_text()


def _diff(path: Path, new: str) -> list[str]:
    old = path.read_text() if path.exists() else ""
    if old == new:
        return []
    return list(difflib.unified_diff(old.splitlines(), new.splitlines(), str(path), "generated", lineterm=""))


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--check", action="store_true", help="exit 1 if generated files are out of date")
    args = parser.parse_args()

    schema_text = render_schema()
    ts_text = render_ts(schema_text)

    if args.check:
        problems = _diff(SCHEMA_OUT, schema_text) + _diff(TS_OUT, ts_text)
        if problems:
            print("\n".join(problems[:80]))
            print("\nContract artifacts are stale: run `uv run python scripts/export_contract.py`.")
            return 1
        print("Contract artifacts are up to date.")
        return 0

    SCHEMA_OUT.parent.mkdir(parents=True, exist_ok=True)
    SCHEMA_OUT.write_text(schema_text)
    TS_OUT.write_text(ts_text)
    print(f"wrote {SCHEMA_OUT.relative_to(ROOT)} and {TS_OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
