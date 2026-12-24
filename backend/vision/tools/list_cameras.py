"""List the cameras this machine can open: ``python -m backend.vision.tools.list_cameras``."""

from __future__ import annotations

from backend.vision import cameras


def main() -> None:
    found = cameras.enumerate_cameras()
    if not found:
        print(cameras.WSL_HINT if cameras.is_wsl() else "No cameras found.")
        return
    rows = [("KEY", "INDEX", "NAME", "PATH", "BACKEND")]
    rows += [(c.camera_key, str(c.index), c.name, c.path or "-", c.backend) for c in found]
    widths = [max(len(row[i]) for row in rows) for i in range(5)]
    for row in rows:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip())


if __name__ == "__main__":
    main()
