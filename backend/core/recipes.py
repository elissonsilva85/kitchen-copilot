"""Recipe files: YAML loading, validation and timer parameter resolution."""

from __future__ import annotations

import logging
import string
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from backend.shared.schemas import Recipe, RecipeStep, RecipeSummary

log = logging.getLogger(__name__)

DEFAULT_LOCALE = "en-US"
PLACEHOLDERS = frozenset({"steak", "steaks", "the_steaks", "count", "duration", "seconds", "zone"})


class RecipeError(ValueError):
    """Invalid recipe file. The message names the file and the YAML path."""


class ParamError(ValueError):
    """Invalid timer parameter override."""

    def __init__(self, param_id: str, message: str) -> None:
        super().__init__(message)
        self.param_id = param_id


@dataclass(frozen=True, slots=True)
class RecipeDef:
    """A contract ``Recipe`` plus its voice prompts."""

    recipe: Recipe
    prompts: Mapping[str, Mapping[str, str]]

    @property
    def id(self) -> str:
        return self.recipe.id

    @property
    def zone_ids(self) -> list[str]:
        return [z.id for z in self.recipe.zones]

    def zone_label(self, zone_id: str) -> str:
        return next((z.label for z in self.recipe.zones if z.id == zone_id), zone_id)

    def is_cooking_zone(self, zone_id: str) -> bool:
        return any(z.id == zone_id and z.cooking for z in self.recipe.zones)

    def next_timed(self, after: int, zone_id: str | None = None) -> int | None:
        """Index of the first timed step after ``after`` (optionally: in ``zone_id``)."""
        for i, step in enumerate(self.recipe.steps):
            if i > after and step.kind == "timed" and (zone_id is None or step.zone_id == zone_id):
                return i
        return None

    def summary(self) -> RecipeSummary:
        r = self.recipe
        return RecipeSummary(
            id=r.id,
            version=r.version,
            name=r.name,
            description=r.description,
            zone_ids=self.zone_ids,
            step_count=len(r.steps),
            locales=r.locales,
        )


def _where(loc: Iterable[int | str]) -> str:
    path = ""
    for part in loc:
        path += f"[{part}]" if isinstance(part, int) else f".{part}" if path else str(part)
    return path or "(root)"


def _with_step_defaults(raw: dict[str, Any]) -> dict[str, Any]:
    """Fill the nullable fields a recipe author may leave out."""
    steps = raw.get("steps")
    if not isinstance(steps, list):
        return raw
    filled: list[Any] = []
    for step in steps:
        if isinstance(step, dict):
            step = {"duration_param": None, "side": None, "on_complete": None, **step}
            if isinstance(step["on_complete"], dict):
                step["on_complete"] = {"to_zone_id": None, **step["on_complete"]}
        filled.append(step)
    return {**raw, "steps": filled}


def parse_recipe(raw: object, source: str) -> RecipeDef:
    def fail(path: str, message: str) -> RecipeError:
        return RecipeError(f"{source}: {path}: {message}")

    if not isinstance(raw, dict):
        raise fail("(root)", "expected a mapping")
    prompts = raw.get("prompts")
    body = _with_step_defaults({k: v for k, v in raw.items() if k != "prompts"})
    if not isinstance(prompts, dict) or DEFAULT_LOCALE not in prompts:
        raise fail("prompts", f"a '{DEFAULT_LOCALE}' block is required")
    for locale, texts in prompts.items():
        if not isinstance(texts, dict):
            raise fail(f"prompts.{locale}", "expected a mapping of key to text")
        for key, text in texts.items():
            if problem := template_problem(text):
                raise fail(f"prompts.{locale}.{key}", problem)
    try:
        recipe = Recipe.model_validate({**body, "locales": list(prompts)})
    except ValidationError as exc:
        first = exc.errors()[0]
        raise fail(_where(first["loc"]), first["msg"]) from exc

    for name, ids in (
        ("zones", [z.id for z in recipe.zones]),
        ("params", [p.id for p in recipe.params]),
        ("steps", [s.id for s in recipe.steps]),
    ):
        for i, item_id in enumerate(ids):
            if item_id in ids[:i]:
                raise fail(f"{name}[{i}].id", f"duplicate id '{item_id}'")
    zones = {z.id for z in recipe.zones}
    params = {p.id for p in recipe.params}
    for i, step in enumerate(recipe.steps):
        at = f"steps[{i}]"
        if step.zone_id not in zones:
            raise fail(f"{at}.zone_id", f"unknown zone '{step.zone_id}'")
        if step.kind == "timed" and step.duration_param is None:
            raise fail(f"{at}.duration_param", "a timed step needs a duration_param")
        if step.duration_param is not None and step.duration_param not in params:
            raise fail(f"{at}.duration_param", f"unknown param '{step.duration_param}'")
        done = step.on_complete
        if done is None:
            continue
        if done.to_zone_id is not None and done.to_zone_id not in zones:
            raise fail(f"{at}.on_complete.to_zone_id", f"unknown zone '{done.to_zone_id}'")
        if done.action == "move" and done.to_zone_id is None:
            raise fail(f"{at}.on_complete.to_zone_id", "a move needs a target zone")
    return RecipeDef(recipe, prompts)


def template_problem(text: object) -> str | None:
    """Why a prompt could not be rendered, or ``None`` when it's fine."""
    if not isinstance(text, str):
        return "expected text"
    try:
        fields = {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}
    except ValueError as exc:
        return str(exc)
    unknown = sorted(fields - PLACEHOLDERS)
    return f"unknown placeholder {{{unknown[0]}}}" if unknown else None


def load_recipe(path: Path) -> RecipeDef:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RecipeError(f"{path.name}: invalid YAML: {exc}") from exc
    return parse_recipe(raw, path.name)


def load_recipes(directory: Path) -> dict[str, RecipeDef]:
    """Load every recipe. A broken file is logged and skipped, so it can't take the others down."""
    recipes: dict[str, RecipeDef] = {}
    for path in sorted(directory.glob("*.yaml")):
        try:
            recipe = load_recipe(path)
        except RecipeError as exc:
            log.error("Skipping recipe: %s", exc)
            continue
        if recipe.id in recipes:
            log.error("Skipping recipe %s: duplicate id '%s'", path.name, recipe.id)
            continue
        recipes[recipe.id] = recipe
    if not recipes:
        raise RecipeError(f"no valid recipe found in {directory}")
    return recipes


def resolve_params(recipe: Recipe, overrides: Mapping[str, int]) -> dict[str, int]:
    """Defaults + overrides, validated against each param's min/max."""
    params = {p.id: p for p in recipe.params}
    for param_id, value in overrides.items():
        param = params.get(param_id)
        if param is None:
            raise ParamError(param_id, f"unknown param '{param_id}' for recipe '{recipe.id}'")
        if not param.min <= value <= param.max:
            raise ParamError(param_id, f"{param_id} must be between {param.min} and {param.max}")
    return {p.id: overrides.get(p.id, p.default) for p in recipe.params}


def step_duration_ms(step: RecipeStep, params: Mapping[str, int]) -> int:
    return params[step.duration_param] * 1000 if step.duration_param else 0
