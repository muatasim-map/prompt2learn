import sys


from p2l.media.subtitle_generator import write_srt  # noqa: E402


def test_srt_preserves_arabic_and_language_specific_output(tmp_path):
    path = write_srt(
        [{"text": "القوة تساوي الكتلة مضروبة في التسارع"}],
        {1: 2.5},
        tmp_path / "subtitles_ar.srt",
        "ar",
    )
    content = path.read_text(encoding="utf-8-sig")
    assert "00:00:00,000 --> 00:00:02,500" in content
    assert "القوة" in content


def test_srt_keeps_tamil_unicode_and_equations(tmp_path):
    path = write_srt(
        [{"text": "வேகம் v = d/t; அலகு m/s"}],
        {1: 3},
        tmp_path / "subtitles_ta.srt",
        "ta",
    )
    assert "வேகம் v = d/t" in path.read_text(encoding="utf-8-sig")
