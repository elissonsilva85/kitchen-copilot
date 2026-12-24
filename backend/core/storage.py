"""JSON persistence under the data directory: settings and zones per camera."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from backend.shared.schemas import Settings, ZoneConfig

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
_SAFE_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")

M = TypeVar("M", bound=BaseModel)


class Storage:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir

    def load_settings(self) -> Settings:
        return self._load(self.data_dir / "settings.json", Settings) or Settings()

    def save_settings(self, settings: Settings) -> None:
        self._save(self.data_dir / "settings.json", settings)

    def load_zones(self, camera_key: str) -> ZoneConfig | None:
        config = self._load(self._zone_path(camera_key), ZoneConfig)
        return config if config and config.camera_key == camera_key else None

    def save_zones(self, config: ZoneConfig) -> None:
        self._save(self._zone_path(config.camera_key), config)

    def _zone_path(self, camera_key: str) -> Path:
        """Keys come from clients: anything that isn't a plain name is hashed, never used as a path."""
        name = camera_key
        if not _SAFE_KEY.fullmatch(camera_key):
            name = "key-" + hashlib.sha256(camera_key.encode()).hexdigest()[:16]
        return self.data_dir / "zones" / f"{name}.json"

    def _load(self, path: Path, model: type[M]) -> M | None:
        try:
            raw: Any = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or raw.get("schema_version") != SCHEMA_VERSION:
                raise ValueError("unknown schema_version")
            return model.model_validate(raw.get("data"))
        except FileNotFoundError:
            return None
        except (ValueError, ValidationError) as exc:
            backup = path.with_suffix(path.suffix + ".bak")
            os.replace(path, backup)
            # Error type only: the content may include camera credentials.
            log.warning(
                "%s is unreadable (%s). Moved to %s, using defaults.", path, type(exc).__name__, backup
            )
            return None

    def _save(self, path: Path, model: BaseModel) -> None:
        """Atomic: a crash leaves either the old or the new file. Private (mode 0600)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        body = json.dumps({"schema_version": SCHEMA_VERSION, "data": model.model_dump(mode="json")}, indent=2)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
