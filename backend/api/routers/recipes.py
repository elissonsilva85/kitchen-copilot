from __future__ import annotations

from fastapi import APIRouter

from backend.api.deps import Ctx
from backend.shared.schemas import Recipe, RecipeList

router = APIRouter(prefix="/recipes", tags=["recipes"])


@router.get("")
async def list_recipes(ctx: Ctx) -> RecipeList:
    return RecipeList(recipes=[r.summary() for r in ctx.recipes.values()])


@router.get("/{recipe_id}")
async def get_recipe(ctx: Ctx, recipe_id: str) -> Recipe:
    return ctx.recipe(recipe_id).recipe
