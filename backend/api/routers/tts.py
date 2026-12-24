"""Server speech (CONTRACT §2.3 #22 and #23)."""

from __future__ import annotations

from fastapi import APIRouter, Response

from backend.api.deps import Ctx
from backend.api.errors import ApiException
from backend.shared.schemas import TtsRequest, TtsStatus
from backend.tts import VOICES, BadText, TtsUnavailable, default_voice

router = APIRouter(prefix="/tts", tags=["tts"])


def _invalid(field: str, message: str) -> ApiException:
    error = {"loc": ["body", field], "msg": message, "type": "value_error"}
    return ApiException("validation_error", "Request is invalid.", {"errors": [error]})


@router.post("", response_class=Response, responses={200: {"content": {"audio/wav": {}}}})
async def synthesize(ctx: Ctx, body: TtsRequest) -> Response:
    voice = body.voice or default_voice(body.lang)
    if voice not in VOICES[body.lang]:
        raise _invalid("voice", f"Voices for {body.lang}: {', '.join(VOICES[body.lang])}.")
    try:
        wav = await ctx.tts.synthesize(body.text, body.lang, voice, body.speed)
    except TtsUnavailable as exc:
        raise ApiException("tts_unavailable", str(exc)) from exc
    except BadText as exc:
        raise _invalid("text", "There is nothing to pronounce in this text.") from exc
    return Response(wav, media_type="audio/wav")


@router.get("/status")
async def status(ctx: Ctx) -> TtsStatus:
    return ctx.tts.status()
