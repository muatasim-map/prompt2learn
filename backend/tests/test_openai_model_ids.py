import sys
from pathlib import Path


from p2l.llm.config import HYBRID_MODELS, SINGLE_MODELS
from p2l.llm.llm_service import _safe_error_message, provider_model_id


def test_openai_routing_prefix_is_stripped_for_direct_api():
    # Job 6985e3a3: OpenAI rejected "openai/gpt-6-luna" as "Invalid model ID".
    openai_models = [spec.model for spec in (*SINGLE_MODELS.values(), *HYBRID_MODELS.values())
                     if spec.provider == "openai"]
    assert openai_models
    for model in openai_models:
        assert "/" not in provider_model_id("openai", model)
    assert provider_model_id("openai", "openai/gpt-6-luna") == "gpt-6-luna"
    assert provider_model_id("openai", "gpt-6-luna") == "gpt-6-luna"
    assert provider_model_id("gemini", "openai/x") == "openai/x"


class _BadRequest(Exception):
    status_code = 400
    body = {"error": {"message": "Invalid model ID. key sk-abcdefghijklmnop", "code": "invalid_value"}}


def test_provider_reason_is_kept_and_redacted():
    msg = _safe_error_message(_BadRequest())
    assert "Invalid model ID." in msg and "400" in msg
    assert "sk-abcdefghijklmnop" not in msg
