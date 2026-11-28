import sys
from pathlib import Path


from p2l.media import tts_generator
from p2l.core.language_config import fallback_voice_for_language


def test_fallback_voice_is_standard_twin():
    assert fallback_voice_for_language("en") == "en-US-AndrewNeural"
    assert fallback_voice_for_language("ar") is None


def test_multilingual_failure_falls_back_to_standard_voice(tmp_path, monkeypatch):
    used = []

    async def fake(text, output_file, voice, rate="+0%", volume="+0%", pitch="+0Hz"):
        used.append(voice)
        if "Multilingual" in voice:
            raise RuntimeError("No audio was received")
        Path(output_file).write_bytes(b"audio")

    monkeypatch.setattr(tts_generator, "generate_edge_tts_fragment_async", fake)
    monkeypatch.setattr(tts_generator, "get_audio_duration", lambda p: 3.0)
    path, duration = tts_generator.EdgeTTSProvider(language="en").generate_fragment("hi", 1, str(tmp_path))
    assert used == ["en-US-AndrewMultilingualNeural", "en-US-AndrewNeural"]
    assert path and duration == 3.0


def test_empty_file_counts_as_failure_and_reports_error(tmp_path, monkeypatch):
    async def fake(text, output_file, voice, rate, volume, pitch):
        Path(output_file).write_bytes(b"")

    monkeypatch.setattr(tts_generator, "generate_edge_tts_fragment_async", fake)
    provider = tts_generator.EdgeTTSProvider(language="ar")
    assert provider.generate_fragment("hi", 1, str(tmp_path)) == (None, None)
    assert "empty audio" in provider.last_error


def test_a_silent_hang_times_out_and_falls_back(tmp_path, monkeypatch):
    """Edge TTS can accept a request and never answer; that must not stall a job."""
    import asyncio
    import time

    class Hangs:
        def __init__(self, text, voice, **kwargs):
            self.voice = voice

        async def save(self, path):
            if "Multilingual" in self.voice:
                await asyncio.sleep(30)  # never answers
            Path(path).write_bytes(b"audio")

    monkeypatch.setattr(tts_generator.edge_tts, "Communicate", Hangs)
    monkeypatch.setattr(tts_generator, "EDGE_TTS_TIMEOUT_SECONDS", 0.3)
    monkeypatch.setattr(tts_generator, "get_audio_duration", lambda p: 2.0)
    started = time.time()
    path, duration = tts_generator.EdgeTTSProvider(language="en").generate_fragment("hi", 1, str(tmp_path))
    assert path and duration == 2.0
    assert time.time() - started < 5  # not 30s: the hang was cut off, then the twin voice answered


def test_total_hang_reports_a_timeout_instead_of_blocking(tmp_path, monkeypatch):
    import asyncio

    class Hangs:
        def __init__(self, *a, **k):
            pass

        async def save(self, path):
            await asyncio.sleep(30)

    monkeypatch.setattr(tts_generator.edge_tts, "Communicate", Hangs)
    monkeypatch.setattr(tts_generator, "EDGE_TTS_TIMEOUT_SECONDS", 0.2)
    provider = tts_generator.EdgeTTSProvider(language="ar")  # no fallback voice
    assert provider.generate_fragment("hi", 1, str(tmp_path)) == (None, None)
    assert "TimeoutError" in provider.last_error
