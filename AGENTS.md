# AGENTS.md: how to work in this repo

For AI coding agents and people. This file says **how to work**. For **where things are**, read [CODEBASE_MAP.md](CODEBASE_MAP.md). Open only the folder your task touches.

## What this is

Prompt2Learn turns a lesson topic into a narrated Manim video: script → review → storyboard + voice → scene code (tool loop) → render → quality checks → MP4. Backend in `backend/p2l/`, UI in `frontend/`.

## Hard rules

1. **No paid calls without the owner's explicit approval.** That means any real model call, live generation, or video job. Tests are fully mocked and free. Ask first, state the expected cost, then run.
2. **Paid test runs use Gemini 3.5 Flash Lite Medium** (default; the cheapest) unless the owner names another model. Any topic is fine. Do not use Terra, Sol, Luna or a hybrid with them for a test unless asked: a Terra run costs about $0.50.
3. **Never print, log, commit or paste API keys.** Keys live in `backend/.env` (gitignored). When inspecting `.env`, show variable names only.
4. **Do not change timing and pacing rules** in the scene prompts (the fast-paced transformation style is intentional).
5. **No hardcoded topic solutions**, copied scenes or stored asset libraries. Every scene is generated for its own narration.
6. **Keep the user's working output playable.** Optional checks (review, repair) must never turn a finished video into a failure.
7. **Do not edit generated output** under `media/`. Fix the code or prompt that produced it.

## Defaults (do not change without being asked)

| Setting | Value | Where it lives |
|---|---|---|
| Model | `flash-lite-medium` | `backend/p2l/llm/config.py` `DEFAULT_MODEL`, `frontend/src/config/options.ts` |
| Length | 120 s | `DEFAULT_DURATION_SECONDS`, `DEFAULT_DURATION` |
| Caches | script and scene caches bypassed | `main.py` generate handler, `GenerateForm.tsx` |

## Architecture rules (enforced by `backend/tests/test_architecture.py`)

- Layers: `core < llm < {planning, authoring, rendering, media, quality} < jobs < api`. A lower layer never imports a higher one.
- New files stay under 800 lines. Several existing files are over; do not add to them, split them.
- No `sys.path` edits outside `api/main.py`.
- `backend/p2l_runtime/` holds modules the Manim subprocess imports by bare name (`visual_primitives`, `visual_systems`, `sitecustomize`, `no_latex_runtime`). Keep file names stable; they may import only from `p2l.core`.
- Every LLM payload crossing a stage is parsed through `p2l/core/schemas.py`. Model ids come from `p2l/llm/config.py`.
- Retries and cooldowns live in `p2l/llm/llm_service.py`. Do not add a second retry loop around it.
- Every external command has a timeout. Cache keys include every setting that changes output.
- A job writes only inside its `JobWorkspace` (`media/jobs/<id>/`).

## How to make a change

1. Find the code in [CODEBASE_MAP.md](CODEBASE_MAP.md) ("To change X, edit Y").
2. Read the file and its tests before editing.
3. Make the smallest change that works. Keep refactors separate from behaviour changes.
4. Add or update a test next to the code you changed. A fix for a bug needs a test that fails without it.
5. Run the relevant tests, then the whole suite (commands below).
6. If you change a prompt, check the densest scene prompt stays under the 28,000-character budget (`tests/test_manim_prompt_performance_contracts.py`).
7. If a decision is non-obvious, add a line to [docs/DECISIONS.md](docs/DECISIONS.md). If you fix or find a video defect, update [docs/QUALITY_LOG.md](docs/QUALITY_LOG.md).

## Run and test

```powershell
cd backend
.venv\Scripts\python.exe -m pytest                                   # whole backend suite
.venv\Scripts\python.exe -m pytest tests\test_tool_calling.py        # one area
.venv\Scripts\python.exe run.py                                      # Studio at http://localhost:5000
cd ..\frontend
npm test                                                             # Studio tests
npm run build                                                        # needed once before Flask can serve the UI
```

More in [docs/TESTING.md](docs/TESTING.md).

## Definition of done

- Backend and frontend tests pass.
- No new file over 800 lines, no upward imports.
- Docs updated if a path, default, rule or decision changed.
- Nothing secret in the diff (`git diff` shows no key text).
- For video-quality work: a rendered frame or contact sheet was looked at, not only a log.

## Gotchas

- **Cancellation:** `JobCancelled` derives from `BaseException` on purpose, so the many `except Exception` blocks cannot turn a cancel into a scene failure. Checkpoints (`raise_if_cancelled`) sit before each LLM call, scene, compile attempt and stage boundary. A new long-running step needs a checkpoint too.
- Windows paths and PowerShell are the primary environment. Use forward-slash-safe code.
- Edge TTS can hang or return no audio; requests time out after 45 s (`P2L_EDGE_TTS_TIMEOUT`) and fall back to a standard voice.
- Tests patch names on the module that calls them (for example `video_generator.update_job_status`). Moved functions are re-exported from their old module so those patches keep working.
- A scene's tool loop is limited to 5 rounds and 6 probes; `submit` is refused until `check_layout` passes on the exact code, at most twice.
