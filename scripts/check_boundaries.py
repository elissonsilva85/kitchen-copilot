"""Enforce the parallel-agent ownership map (scripts/boundaries.toml).

    uv run python scripts/check_boundaries.py --agent vision        # before an agent's handoff
    uv run python scripts/check_boundaries.py --agent frontend --base main
    uv run python scripts/check_boundaries.py --verify-map           # CI: no path has two owners

An agent passes when every path it changed since ``base`` (committed, staged, unstaged and
untracked) is inside its owned globs and outside every frozen glob.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tomllib
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP_FILE = ROOT / "scripts" / "boundaries.toml"


def _git(*args: str) -> list[str]:
    out = subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    return [line for line in out.splitlines() if line]


def _match(path: str, globs: list[str]) -> bool:
    return any(fnmatchcase(path, g) for g in globs)


def load_map() -> dict[str, object]:
    return tomllib.loads(MAP_FILE.read_text())


def owners_of(path: str, cfg: dict[str, object]) -> list[str]:
    agents = cfg["agents"]
    assert isinstance(agents, dict)
    owners = [
        name
        for name, spec in agents.items()
        if _match(path, spec["owned"]) and not _match(path, spec.get("exclude", []))
    ]
    frozen = cfg["frozen"]
    assert isinstance(frozen, dict)
    if _match(path, frozen["paths"]):
        owners.append("frozen")
    return owners


def changed_paths(base: str) -> set[str]:
    try:
        _git("rev-parse", "--verify", f"{base}^{{commit}}")
    except subprocess.CalledProcessError:
        sys.exit(f"base '{base}' not found: create the tag (git tag {base}) or pass --base <ref>")
    paths = set(_git("diff", "--name-only", f"{base}...HEAD"))
    paths |= set(_git("diff", "--name-only", "HEAD"))
    paths |= set(_git("ls-files", "--others", "--exclude-standard"))
    return paths


def check_agent(agent: str, base: str, cfg: dict[str, object]) -> int:
    agents = cfg["agents"]
    assert isinstance(agents, dict)
    if agent not in agents:
        sys.exit(f"unknown agent '{agent}' (known: {', '.join(agents)})")
    spec = agents[agent]
    frozen = cfg["frozen"]
    assert isinstance(frozen, dict)
    violations = []
    for path in sorted(changed_paths(base)):
        if _match(path, frozen["paths"]):
            violations.append(f"FROZEN   {path}")
        elif not _match(path, spec["owned"]) or _match(path, spec.get("exclude", [])):
            violations.append(f"FOREIGN  {path}")
    if violations:
        print(f"Boundary check FAILED for agent '{agent}' (base {base}):")
        print("\n".join(f"  {v}" for v in violations))
        print("Revert these paths, or file a CCR in .plans/agents/<agent>/ccr/.")
        return 1
    print(f"Boundary check passed for agent '{agent}' (base {base}).")
    return 0


def verify_map(cfg: dict[str, object]) -> int:
    paths = set(_git("ls-files")) | set(_git("ls-files", "--others", "--exclude-standard"))
    conflicts = {p: o for p in sorted(paths) if len(o := owners_of(p, cfg)) > 1}
    if conflicts:
        print("Ownership map has overlapping owners:")
        for path, owners in conflicts.items():
            print(f"  {path}: {', '.join(owners)}")
        return 1
    print(f"Ownership map OK: {len(paths)} paths, no path has more than one owner.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--agent", help="agent name from boundaries.toml")
    group.add_argument("--verify-map", action="store_true", help="check that no path has two owners")
    parser.add_argument("--base", help="git ref the agent branched from (default: from boundaries.toml)")
    args = parser.parse_args()
    cfg = load_map()
    if args.verify_map:
        return verify_map(cfg)
    return check_agent(args.agent, args.base or str(cfg["base"]), cfg)


if __name__ == "__main__":
    raise SystemExit(main())
