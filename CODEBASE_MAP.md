# CODEBASE_MAP.md: where things are

How to work is in [AGENTS.md](AGENTS.md). How the pipeline fits together is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). This file answers "where is it?".

## Top level

| Path | What it is |
|---|---|
| `backend/p2l/` | The application. 9 packages, one responsibility each (below). |
| `backend/p2l_runtime/` | Modules the Manim subprocess imports **by bare name**. Its folder is put on that subprocess's `PYTHONPATH`. |
| `backend/tests/` | pytest suite (about 80 files, mocked providers, no paid calls). |
| `backend/tools/` | `mcp_client.py`, a standalone command-line helper (unused by the app). |
| `backend/run.py` | Launcher: uses `.venv`, runs `python -m p2l.api.main`, restarts when the server asks to (exit code 75). |
| `frontend/src/` | Studio UI (React + TypeScript). |
| `evals/` | `benchmark_cases.json` plus saved results; used by `quality/evaluation.py`. |
| `docs/` | Architecture, decisions, quality log, testing. |
| `media/` | Created at runtime: `jobs/<id>/`, caches. Not in git. |
| `Dockerfile`, `docker-compose.yml` | One image: builds the React app, runs the backend. |
| `.github/workflows/ci.yml` | Backend tests and frontend tests/build. |

## Backend packages (`backend/p2l/`)

Layer order: `core < llm < {planning, authoring, rendering, media, quality} < jobs < api`. Lower layers never import higher ones.

### `core/`: shared contracts, no app dependencies
| File | Purpose |
|---|---|
| `schemas.py` | Pydantic models for scripts, storyboards, scenes, plus Manim-code validation (`parse_manim_code`). Every LLM payload goes through here. |
| `domain_guidance.py` | Subject guidance text routed per scene (maths, physics, thermal, waves, …). |
| `learning_profiles.py` | Explanation modes and curriculum profiles (AQA A-level). |
| `language_config.py` | Languages (en, ar, ta, es, fr), voices, fonts, text direction. |
| `env.py` | Typed environment readers. |
| `visual_config.py` | Global visual style text and render settings. |
| `app_build.py` | Build id (hash of all source) and the `frontend/dist` location. |
| `console_io.py` | Safe printing on Windows consoles. |

### `llm/`: models and providers
| File | Purpose |
|---|---|
| `config.py` | **Model catalog.** `SINGLE_MODELS`, `HYBRID_MODELS`, `resolve_model_selection`, `resolve_model_roles`, `story_roles_for`, `UnknownModelError`, `DEFAULT_MODEL`, `DEFAULT_DURATION_SECONDS`, API-key lookup. |
| `llm_service.py` | `LLMService.generate` / `run_tools`: retries, cooldowns, concurrency, spend-cap check. |
| `llm_tools.py` | Native tool calling for Gemini (with thinking levels), OpenAI and DeepSeek (`run_tool_loop`). |
| `errors.py` | `LLMError`, error categories, secret-free error messages. |
| `pricing.py` | Per-model token prices and cost calculation. |
| `retry_policy.py`, `model_ids.py` | Retry settings; provider model-id mapping. |

### `planning/`: script and storyboard
| File | Purpose |
|---|---|
| `animations.py` | Script generation and length enforcement (`_enforce_target_duration`, resize prompt). |
| `storyboard.py` | Per-scene visual direction (`visual_complexity`, `must_show`, beats, semantic colours). |
| `visual_ledger.py` | Tracks visual approaches across scenes. |

### `authoring/`: writes and checks Manim scene code
| File | Purpose |
|---|---|
| `manim_generator.py` | `generate_manim_code` (tool loop first, one-shot fallback), `fix_manim_code`, `revise_manim_code_for_motion`. |
| `generation_prompts.py` | Scene prompt text and builders (`_build_generation_prompt`). |
| `repair_prompts.py` | Compile-error repair prompts. |
| `scene_tools.py` | The 4 tools: `dry_run`, `check_layout`, `check_timing`, `submit` (gated on a passing layout check). |
| `style_enforcer.py` | Black canvas, 22-colour palette, readable small text. Changes colour/opacity values only. |
| `manim_prompt_policy.py` | Deterministic prompt policy and version. |
| `camera_presets.py`, `visual_recipe_catalog.py` | Camera contracts; topic-matched visual recipes. |
| `repair_quality.py` | Rejects repairs that lose the teaching content. |

### `rendering/`: runs Manim and static checks
| File | Purpose |
|---|---|
| `concat_video.py` | `compile_video`, concatenation, muxing; `_manim_env` builds the subprocess `PYTHONPATH`. |
| `render_scheduler.py` | Compile concurrency. |
| `scene_checks.py` | Static code analysis (small text, morph smears, discarded objects). |
| `scene_render_policy.py` | Decides repair/regenerate from QA flags. |
| `scene_probe_runner.py` | Dry-run subprocess used by the tool loop (records timing and boxes per beat). |
| `ffmpeg_utils.py`, `manim_preflight.py` | FFmpeg helpers; syntax/name preflight. |

### `media/`: narration and files
| File | Purpose |
|---|---|
| `tts_generator.py` | Edge/OpenAI text-to-speech with 45 s timeout and voice fallback; fragment cache. |
| `subtitle_generator.py` | Captions. |
| `media_paths.py` | `PROJECT_ROOT`, `MEDIA_DIR`, `JobWorkspace` (every path a job uses). |
| `cache_keys.py` | Script and scene cache identities. |

### `quality/`: measures what was produced
| File | Purpose |
|---|---|
| `visual_qa.py` | Frame checks and the contact sheet. |
| `delivery_quality.py` | Delivery summary. |
| `job_analytics.py` | Cost and summary built from the job log. |
| `evaluation.py` | Benchmark harness over `evals/`. |

### `jobs/`: the job lifecycle
| File | Purpose |
|---|---|
| `video_generator.py` | `start_video_generation`, `generate_script_workflow`, `generate_rendering_workflow`, `_render_scene`, `_generate_and_compile` (compile/repair loop), retries. **Largest file; split candidate.** |
| `job_store.py` | In-memory job state, manifests, `update_job_status`. |
| `job_history.py` | `list_jobs` (past lessons from manifests) and `cleanup_old_jobs` (optional retention). |
| `duration_sync.py`, `spend.py`, `scene_helpers.py` | Pure helpers moved out of `video_generator.py`. |

### `api/`
| File | Purpose |
|---|---|
| `main.py` | Flask app and all routes. |
| `runtime_checks.py` | ffmpeg/Manim readiness for `/api/health`. |

## API routes (`api/main.py`)

| Route | Purpose |
|---|---|
| `GET /` | Serves `frontend/dist/index.html` with the build id inserted (503 with instructions if not built). |
| `POST /api/generate` | Start a job; fields: `topic`, `llm_provider` (plus `story_model` and `coder_model` for `hybrid`), `target_duration`, `language`, `tts_*`, `bypass_*`, `explanation_mode`, `curriculum_profile`. |
| `POST /api/generate/continue` | Approve the reviewed scenes (`job_id`, `video_data`). |
| `POST /api/generate/cancel` | Cancel a queued, running or awaiting-review job (`job_id`). Returns `cancelled` (stopped at once) or `cancelling` (worker stops at its next checkpoint). |
| `POST /api/generate/retry` | Retry a failed or cancelled job, reusing finished work. |
| `POST /api/generate/retry-scene` | Retry or replace one scene. |
| `GET /api/jobs?limit=<n>` | Recent lessons (newest first) from saved job records; feeds the Studio's "Recent lessons". |
| `GET /api/progress/<id>?since=<seq>` | Job state and new log messages. |
| `GET /media/<path>` | Generated files. |
| `GET /api/health` | Readiness and build id. |

## Frontend (`frontend/src/`)

| Path | Purpose |
|---|---|
| `config/options.ts` | Every model, duration, language, voice and description; the defaults. |
| `api/client.ts`, `api/poller.ts`, `api/types.ts` | Typed API calls; progress polling (backoff, stop rules). |
| `state/useStudio.ts` | The job lifecycle controller (generate → review → render → result, retries, `?job=` restore). |
| `features/generate/GenerateForm.tsx` | Topic form and settings. |
| `features/review/ReviewEditor.tsx`, `scenes.ts` | Storyboard editor and its pure operations (split, merge, reorder…). |
| `features/progress/ProgressPanel.tsx`, `log.ts` | Steps, activity log, log filters. |
| `features/result/ResultPanel.tsx` | Video, code, links, per-scene recovery. |
| `features/history/RecentLessons.tsx` | Past lessons list; links reopen a job through `?job=`. |
| `landing/Landing.tsx`, `styles/` | Marketing sections; tokens (dark/light) and CSS. |

## To change X, edit Y, test Z

| To change | Edit | Test with |
|---|---|---|
| Default model, length or cache behaviour | `llm/config.py`, `frontend/src/config/options.ts`, `api/main.py` | `test_layout_paths`, `test_model_catalog`, `studio.test.tsx` |
| Add or change a model choice; a price | `llm/config.py`, `llm/pricing.py`, `frontend/src/config/options.ts` | `test_model_catalog`, `test_model_api`, `studio.test.tsx` |
| Provider retries, tool calling | `llm/llm_service.py`, `llm/llm_tools.py` | `test_llm_service`, `test_tool_calling` |
| Script length or narration wording | `planning/animations.py` | `test_script_duration` |
| Storyboard fields | `planning/storyboard.py`, `core/schemas.py` | `test_storyboard`, `test_schemas` |
| Scene prompt wording | `authoring/generation_prompts.py` | `test_core_prompt_quality`, `test_manim_prompt_performance_contracts` |
| Layout / timing checks the model sees | `authoring/scene_tools.py` | `test_tool_calling` |
| Colours, background, faint text | `authoring/style_enforcer.py`, `p2l_runtime/visual_primitives.py` | `test_style_enforcer`, `test_visual_craft` |
| Compile / repair loop | `jobs/video_generator.py` `_generate_and_compile` | `test_compile_retry_policy`, `test_rendering_pipeline_regression` |
| Narration / voice | `media/tts_generator.py` | `test_edge_voice_fallback`, `test_tts_failure_reporting` |
| Rendered-frame checks | `quality/visual_qa.py` | `test_visual_qa` |
| Output paths and caches | `media/media_paths.py`, `media/cache_keys.py` | `test_media_paths`, `test_cache_keys` |
| A route or its payload | `api/main.py`, `frontend/src/api/` | `test_api_reliability`, `studio.test.tsx` |
| Studio screens | `frontend/src/features/` | `studio.test.tsx`, `parity.test.tsx`, `useStudio.test.tsx` |
| Layers, file limits | `tests/test_architecture.py` | itself |

## Per-job files (`media/jobs/<id>/`)

`logs/job.log` (JSON events: `tool_loop`, `llm_usage`, `style_enforced`, `tier_handover`, `script_length`, `job_summary`), `logs/storyboard.json`, `code/scene_NNN.py`, `audio/fragment_N.mp3`, `scenes/`, `qa/contact_sheet.png`, `qa/visual_qa.json`, `final/output_<id>.mp4`, `final/subtitles_<lang>.srt`.
