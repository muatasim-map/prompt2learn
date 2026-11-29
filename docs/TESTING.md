# Testing

## 1. Automated tests (free, run these always)

```powershell
cd backend
.venv\Scripts\python.exe -m pytest                                  # whole suite, about 40 s, all providers mocked
.venv\Scripts\python.exe -m pytest tests\test_tool_calling.py -q    # one file
cd ..\frontend
npm test                                                            # Vitest: options, scene editing, poller, Studio hook
npm run build                                                       # type-check and production build
```

| Area | Tests |
|---|---|
| Layers, file size, no `sys.path` hacks | `test_architecture.py` |
| Paths, subprocess `PYTHONPATH`, build id, `/` page, API defaults | `test_layout_paths.py` |
| Model catalog, hybrid pairs, API validation, thinking levels | `test_model_catalog`, `test_model_api`, `test_strict_model_selection`, `test_openai_model_ids` |
| Tool loop, layout gate, style enforcer | `test_tool_calling`, `test_style_enforcer` |
| Prompts (content and the 28,000-character budget) | `test_core_prompt_quality`, `test_manim_prompt_performance_contracts`, `test_animation_prompt_quality`, `test_visual_craft` |
| Compile, repair, retry | `test_compile_retry_policy`, `test_scene_retry`, `test_rendering_pipeline_regression` |
| Narration | `test_edge_voice_fallback`, `test_tts_failure_reporting` |
| Cancelling jobs | `test_cancel_job.py`, and `useStudio.test.tsx` ("cancelling a job") |
| Studio | `frontend/src/studio.test.tsx`, `parity.test.tsx`, `state/useStudio.test.tsx` |

Rules for tests: no real network or model calls; patch names on the module that calls them; a bug fix needs a test that fails without it.

## 2. Offline smoke checks (free, real Manim)

Use a saved job's scene code to check the render path without any model call:
- Render one scene with `compile_video` from `p2l/rendering/concat_video.py`, with `p2l_runtime` on `PYTHONPATH` (see `_manim_env`).
- Run `SceneToolbox(work_dir, scene_index, audio_seconds).check_layout(code)` on it. The work folder needs a copy of `p2l_runtime/visual_primitives.py`.

## 3. Browser check of the Studio without paid calls

Build the Studio, start the backend, open it in a browser, and replace `window.fetch` with a fake that returns `running`, then `awaiting_review` (with `video_data`), then `completed`. Confirm after Generate: the page polls by itself, the review editor appears with no refresh, Approve works, the result shows. Also check a `failed` response shows "Retry and reuse finished work" and per-scene retry buttons. (`state/useStudio.test.tsx` covers the same flow in code.)

## 4. Paid live runs (ask first)

Real model calls cost money. **Never start one without the owner's explicit approval**, and say the expected cost.

Standard live test:
- **Model:** Gemini 3.5 Flash Lite Medium (Studio dropdown, or `llm_provider: "flash-lite-medium"` in the API). Expected: about $0.08 and 6–12 minutes for 2 minutes of video; medium thinking has not been measured yet, so record the first result.
- **Length:** 2 minutes. Caches bypassed (the default).
- **Topic:** any. The Sun and "why planes fly" topics have reference runs in [QUALITY_LOG.md](QUALITY_LOG.md).
- Other models only when the owner names one (Terra about $0.50 and 20+ minutes with tool checks).

After a run:
1. Read `media/jobs/<id>/logs/job.log` for `tool_loop` (rounds, probes), `style_enforced`, `tier_handover`, `script_length`, `job_summary` (cost, duration).
2. Open `qa/contact_sheet.png` and look at individual frames of any flagged scene.
3. Compare script length and cost with the reference table in the quality log.
4. Record new defects and results in the quality log.

If a job stalls (log not moving), look at the server output for the last stage. A restart marks the job failed; `POST /api/generate/retry` continues it, reusing finished work.
