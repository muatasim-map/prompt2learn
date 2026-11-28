# Architecture

How a lesson topic becomes a video, and which part of the code does each step. File locations are in [../CODEBASE_MAP.md](../CODEBASE_MAP.md).

## The pipeline

```
topic ──► 1 SCRIPT ──► review (user edits) ──► 2 NARRATION + STORYBOARD (parallel)
                                                      │
                                                      ▼
            6 ASSEMBLE ◄── 5 QUALITY CHECKS ◄── 4 RENDER ◄── 3 SCENE CODE (per scene)
```

| Step | What happens | Code |
|---|---|---|
| 1. Script | A model writes scenes: narration text, an animation description, an objective. Length is checked against the target at 2.6 spoken words/s; a short script gets a resize request asking for extra scenes. Status becomes `awaiting_review`. | `planning/animations.py`, `jobs/video_generator.py` `generate_script_workflow` |
| Review | The user edits, reorders, splits or merges scenes and approves. | `frontend/src/features/review/`, `POST /api/generate/continue` |
| 2. Narration + storyboard | Text-to-speech renders one audio clip per scene (measured duration). In parallel a model plans each scene visually (objects, motion, beats, `must_show` labels, `visual_complexity`, colours). | `media/tts_generator.py`, `planning/storyboard.py` |
| 3. Scene code | Per scene, a model writes a Manim scene through a tool loop (below). | `authoring/manim_generator.py`, `authoring/scene_tools.py` |
| 4. Render | Manim renders each scene to MP4; compile failures go to a repair loop; a scene that cannot be fixed becomes a fallback card so the video still plays. | `rendering/concat_video.py`, `jobs/video_generator.py` `_generate_and_compile` |
| 5. Quality checks | Frames are sampled and measured (blank, near-edge, static runs); a contact sheet is built; flagged scenes can be retried or replaced from the Studio. | `quality/visual_qa.py` |
| 6. Assemble | Scenes are concatenated, audio and captions muxed, the output validated. | `rendering/concat_video.py`, `rendering/ffmpeg_utils.py` |

Scenes build two at a time. A scene that finished first passes its measured final frame to the next scene as continuity context.

## Model routes (`llm/config.py`)

The user picks one route per lesson. **Gemini 3.5 Flash Lite is the default** and runs every stage.

| Route | Script + storyboard | Scene code and repair |
|---|---|---|
| Gemini 3.5 Flash Lite (default) | Flash Lite | Flash Lite |
| DeepGem | Flash Lite | DeepSeek (high reasoning) |
| GemTerra | Flash Lite | Flash Lite for text-light scenes; Terra (low) for object-heavy scenes |
| TerraGem / SolGem | Gemini | Terra low / Sol low |
| SolTerra / TerraSol | Sol / Terra | Terra / Sol (all low) |
| Terra, Sol, Luna, DeepSeek | one model for every stage | same |

**GemTerra routing** is decided per scene: the scene goes to Terra if its storyboard tag is not `low`, it is 2.5D or 3D, it lists 3 or more `must_show` objects, or it mentions a graph, formula or number line. A missing or unclear tag counts as heavy. Rules can only send a scene up, never down. If the Gemini tier fails to submit checked code, or a compile fails once, the scene is handed to Terra (`tier_handover` log event). Object-heavy lessons therefore route almost everything to Terra.

## The scene tool loop

A model writes scene code by calling four tools; the runner executes them and reports measured facts.

| Tool | Reports |
|---|---|
| `dry_run` | Does it compile in Manim dry-run mode (about 2–6 s, no frames)? |
| `check_layout` | Text outside the safe frame or clipped, overlapping labels, text under 22 pt, missing `must_show` labels, delete-and-rebuild motion, text smears. |
| `check_timing` | Motion seconds against the narration, and any frozen tail over 1.5 s. |
| `submit` | Accepts the code only if it compiles **and** `check_layout` passed on that exact code (refused at most twice, and not once the probe budget is spent). |

Limits: 5 rounds, 6 probes (real compiles) per scene. If the loop ends without a submit, the last compiled version is used. OpenAI Chat Completions rejects tools together with `reasoning_effort` for some models (Terra); the loop retries once with reasoning off. `P2L_TOOL_CALLING=0` disables the loop and uses one-shot JSON generation.

Prompts are split so the scene-independent rules go into the system prompt (identical for every scene, cacheable) and the user prompt is just the scene brief (`split_static_sections`).

## Style enforcement (`authoring/style_enforcer.py`)

Runs on every compile attempt, so the look never depends on a model remembering a rule:
- the canvas is rewritten to pure black;
- off-palette colours snap to the nearest of the 22 palette colours (10 role families, each with a bright and a `_DEEP` shade, plus text and axis colours);
- small text with a `_DEEP` or dark colour becomes the text colour, and faint `set_opacity` on small text is raised to 0.75.
It changes colour and opacity values only, never motion or timing.

## Reliability

| Where | Bound |
|---|---|
| Provider call | Attempts with backoff; cooldown after repeated rate limits; no silent fallback model for strict routes. |
| Tool loop | 5 rounds, 6 probes, 3 tries per request on rate limits. |
| Compile loop | 3 attempts, one timeout repair, stops on a repeated error, 480 s wall clock, then a fallback card. |
| Edge TTS | 45 s per attempt (`P2L_EDGE_TTS_TIMEOUT`), then the standard voice; a double failure is reported. |
| Cost | Optional cap `P2L_MAX_JOB_COST_USD`; finished scenes are kept. No cap by default. |
| Cancel | `POST /api/generate/cancel` sets a flag; checkpoints before each LLM call, scene, compile attempt and stage stop the worker (`JobCancelled`), and the job ends `cancelled` with finished work kept. |
| Recovery | `POST /api/generate/retry` reuses the approved script, narration and finished scenes; a server restart marks running jobs failed so they can be retried. |

## Runtime layout

`backend/p2l_runtime/` is placed on the Manim subprocess's `PYTHONPATH` (with the scene's own folder and the backend root). Generated scenes `from visual_primitives import *`; `sitecustomize.py` loads `no_latex_runtime`, which makes `MathTex`/`Tex` fall back to plain text when no LaTeX is installed. Each job gets a copy of `visual_primitives.py` in its code folder.

## Layers

`core < llm < {planning, authoring, rendering, media, quality} < jobs < api`. Enforced by `backend/tests/test_architecture.py`.
