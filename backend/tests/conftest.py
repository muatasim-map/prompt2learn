"""Shared test fixtures. Imports resolve through pytest `pythonpath = ["."]`; ensures no
test makes live LLM/TTS/network calls (everything is mocked)."""

import sys
from pathlib import Path

import pytest



@pytest.fixture(autouse=True)
def _reset_llm_state():
    """Reset process-global cooldown/concurrency state between tests."""
    from p2l.llm import llm_service
    llm_service.reset_reliability_state()
    yield
    llm_service.reset_reliability_state()
