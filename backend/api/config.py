"""Server configuration: ``KC_*`` environment variables, set by the CLI or by hand."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.tts import default_model_dir

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="KC_", extra="ignore")

    host: str = "127.0.0.1"
    data_dir: Path = Path("data")
    tts_dir: Path = Field(default_factory=default_model_dir)  # Kokoro model files
    recipes_dir: Path = Path(__file__).resolve().parents[2] / "recipes"
    vision: Literal["real", "sim", "none"] = "real"
    scenario: str = "two-steaks"
    speed: Annotated[float, Field(gt=0, le=100)] = 1.0
    autostart: bool | None = None  # start a session at boot (default: only in sim mode)

    @property
    def local_only(self) -> bool:
        return self.host in LOCAL_HOSTS
