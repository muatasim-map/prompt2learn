from p2l.api import main


def test_generate_defaults_to_english_and_persists_selected_language(monkeypatch):
    monkeypatch.setattr(
        main,
        "check_runtime_readiness",
        lambda: {"ready": True, "failed_checks": [], "checks": {}},
    )
    monkeypatch.setattr("p2l.core.app_build.build_info", lambda: {"stale": False})
    captured = {}

    def fake_start(*args):
        captured["args"] = args
        return "language-job"

    monkeypatch.setattr(main, "start_video_generation", fake_start)
    client = main.app.test_client()

    english = client.post("/api/generate", json={"topic": "Vectors"})
    assert english.status_code == 202
    assert english.json["language"] == "en"
    assert captured["args"][-1] == "en"

    arabic = client.post("/api/generate", json={"topic": "Vectors", "language": "ar"})
    assert arabic.status_code == 202
    assert arabic.json["language"] == "ar"
    assert captured["args"][-1] == "ar"

    spanish = client.post("/api/generate", json={"topic": "Vectors", "language": "es"})
    assert spanish.status_code == 202
    assert spanish.json["language"] == "es"
    assert captured["args"][-1] == "es"

    french = client.post("/api/generate", json={"topic": "Vectors", "language": "fr"})
    assert french.status_code == 202
    assert french.json["language"] == "fr"
    assert captured["args"][-1] == "fr"

    invalid = client.post("/api/generate", json={"topic": "Vectors", "language": "de"})
    assert invalid.status_code == 202
    assert invalid.json["language"] == "en"
    assert captured["args"][-1] == "en"
