import sys
from pathlib import Path
from p2l.media import tts_generator as tts


def test_edge_failure_reports_provider_error(monkeypatch, tmp_path):
    async def fail(*args, **kwargs):
        raise ConnectionError('speech endpoint unavailable')
    monkeypatch.setattr(tts, 'generate_edge_tts_fragment_async', fail)
    messages = []
    result = tts.generate_audio_fragment(None, 'Hello', 1, output_dir=str(tmp_path),
        tts_provider='edge', tts_voice='en-US-AndrewMultilingualNeural',
        language='en', bypass_cache=True, status_callback=lambda **kw: messages.append(kw['message']))
    assert result == (None, None)
    assert any('ConnectionError' in m and 'speech endpoint unavailable' in m for m in messages)


def test_english_edge_request_uses_andrew_and_retries_same_settings(monkeypatch, tmp_path):
    calls = []
    async def fail(text, output_file, voice, rate, volume, pitch):
        calls.append((text, voice, rate, volume, pitch))
        raise ConnectionError('offline')
    monkeypatch.setattr(tts, 'generate_edge_tts_fragment_async', fail)
    monkeypatch.setenv('TTS_MAX_CONCURRENCY', '1')
    path, durations = tts.generate_complete_audio(
        None, [{'text': 'Hello'}], tmp_path, tmp_path / 'out.m4a', tmp_path / 'list.txt',
        tts_provider='edge', tts_voice='en-US-AndrewMultilingualNeural',
        tts_rate='+0%', bypass_cache=True, language='en')
    assert path is None and durations == {}
    # Each of the two attempts tries the mapped voice, then its standard twin.
    assert calls == [
        ('Hello', 'en-US-AndrewMultilingualNeural', '+0%', '+0%', '+0Hz'),
        ('Hello', 'en-US-AndrewNeural', '+0%', '+0%', '+0Hz'),
    ] * 2
