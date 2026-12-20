from app.services.fal_video import FAL_TURBO_MODEL
from app.services.replicate_video import (
    MINIMAX_VIDEO_01_MODEL,
    SEEDANCE_LITE_I2V_MODEL,
    SEEDANCE_R2V_MODEL,
    WAN_I2V_MODEL,
    WAN_R2V_MODEL,
)

SUPPORTED_EFFECT_MODELS = frozenset(
    {
        FAL_TURBO_MODEL,
        MINIMAX_VIDEO_01_MODEL,
        WAN_R2V_MODEL,
        WAN_I2V_MODEL,
        SEEDANCE_R2V_MODEL,
        SEEDANCE_LITE_I2V_MODEL,
    }
)


def validate_effect_variant(
    *,
    provider: str,
    model: str,
    input_image_count: int,
    duration_seconds: int,
    prompt: str,
    negative_prompt: str | None,
) -> None:
    if provider == "fal":
        if model != FAL_TURBO_MODEL:
            raise ValueError("Fal model is not in the production effect whitelist")
        if input_image_count != 1 or duration_seconds != 5:
            raise ValueError("Fal pet generation requires one image and five seconds")
        if not prompt.strip() or len(prompt.strip()) > 50_000:
            raise ValueError("Fal pet prompt must be between 1 and 50000 characters")
        if negative_prompt:
            raise ValueError("Fal pet generation does not accept a negative prompt")
        return
    if provider != "replicate":
        raise ValueError("Unsupported video provider")
    if model not in SUPPORTED_EFFECT_MODELS:
        raise ValueError("Model is not in the production effect whitelist")
    if not prompt.strip():
        raise ValueError("Prompt is required")
    if model == MINIMAX_VIDEO_01_MODEL:
        if input_image_count != 1 or duration_seconds != 5:
            raise ValueError("MiniMax requires one image and a five-second duration")
    elif model == WAN_R2V_MODEL:
        if not 1 <= input_image_count <= 5 or not 2 <= duration_seconds <= 10:
            raise ValueError("Wan requires 1–5 images and a 2–10 second duration")
    elif model == WAN_I2V_MODEL:
        if input_image_count != 1 or duration_seconds != 5:
            raise ValueError("Wan I2V requires one image and a five-second duration")
        if negative_prompt:
            raise ValueError("Wan I2V does not accept a negative prompt")
    elif model == SEEDANCE_R2V_MODEL:
        if not 1 <= input_image_count <= 9 or not 2 <= duration_seconds <= 15:
            raise ValueError("Seedance requires 1–9 images and a 2–15 second duration")
        if negative_prompt:
            raise ValueError("Seedance does not accept a negative prompt")
    elif model == SEEDANCE_LITE_I2V_MODEL:
        if input_image_count != 1 or duration_seconds != 5:
            raise ValueError("Seedance Lite I2V requires one image and five seconds")
        if negative_prompt:
            raise ValueError("Seedance Lite I2V does not accept a negative prompt")
        if len(prompt.strip()) > 4000:
            raise ValueError("Seedance Lite I2V prompt must be at most 4000 characters")


def execution_type_for_model(model: str) -> str:
    if model in {MINIMAX_VIDEO_01_MODEL, FAL_TURBO_MODEL}:
        return "minimax"
    if model in {WAN_R2V_MODEL, WAN_I2V_MODEL}:
        return "wan"
    if model in {SEEDANCE_R2V_MODEL, SEEDANCE_LITE_I2V_MODEL}:
        return "seedance"
    raise ValueError("Unsupported effect model")
