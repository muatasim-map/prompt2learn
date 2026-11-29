# Decisions

One entry per decision that is not obvious from the code, with the reason. Add a new entry at the top. Do not reverse one without reading why it was made.

## Product and defaults

**Default model is Gemini 3.5 Flash Lite Medium, 2 minutes, caches bypassed.**
Flash Lite costs about $0.08 for a 2-minute video at its old no-thinking setting (medium thinking is untested and may cost a little more); Terra with tool checks costs about $0.50. Caches are bypassed so a new lesson always reflects the latest code and prompts. The Studio form and the API use the same defaults.

**Paid test runs use Flash Lite, and need the owner's approval.**
Live runs cost real money and a bad run teaches little. A cheap model keeps iteration affordable.

**The timing and pacing of scenes is not touched.**
The fast-paced, transformation-heavy style is what the owner likes. Quality fixes change colours, labels, framing and checks, never pacing.

## Scene generation

**Scene code is written through native tool calling, with a one-shot JSON fallback.**
The model can compile and measure its own code (`dry_run`, `check_layout`, `check_timing`) before submitting, so most compile and layout errors are fixed before rendering. Any loop failure falls back to the old one-shot path so a scene is never lost.

**`submit` waits for a passing `check_layout` on the exact code (at most 2 refusals).**
Terra submitted right after seeing layout issues without re-checking its fix. The cap and the probe-budget exception guarantee a scene still ships. Cost: cheaper models often use all 5 rounds.

**Colour, background and faint text are enforced by code, not by the prompt.**
Models forget rules. `style_enforcer` rewrites the canvas to black, snaps colours to the 22-colour palette and raises faint small text on every compile attempt. It never touches motion or timing.

**Pure black canvas and a 22-colour palette (10 role families).**
Earlier runs had navy backgrounds and low-contrast labels. A fixed palette gives stable meaning (same concept, same colour across scenes).

**Storyboard colours use palette role names (SUBJECT, FORCE, …), not Manim names.**
Manim names such as GOLD_A were snapped to different palette colours, so the storyboard and the render disagreed. Older Manim names in a storyboard are translated to the role the renderer will use.

**No LaTeX (`MathTex`, `Tex`).**
Not every machine has a LaTeX install, and a missing one crashed renders. Equations use `math_label` and Unicode; `no_latex_runtime` is a safety net.

**Scenes must not be hardcoded per topic.**
Every scene is generated from its own narration and storyboard. No stored scene library, no copied scenes.

## Routing and models

**Seven choices only: Flash Lite medium/high, Sol low, Terra low, Luna low/medium, and Hybrid.**
The earlier routes (DeepGem, DeepSeek, GemTerra, TerraGem, SolGem, SolTerra, TerraSol, Luna high) were removed. GemTerra sent every scene of an object-heavy lesson to Terra, so runs took 21-29 minutes and cost $0.71-$0.96. Removed values are rejected with a clear error, never mapped to another model silently.

**Hybrid is a story model plus a coder model with fixed levels.**
Flash Lite medium; Terra, Sol and Luna low. The user does not pick levels, so hybrid stays predictable. There is no per-scene routing or handover: every scene uses the coder.

**OpenAI tool calls retry with reasoning off when the API refuses tools plus `reasoning_effort`.**
`gpt-6.1-terra` returns HTTP 400 for that combination on Chat Completions. Without the retry every scene fell back to one-shot with no checks.

## Reliability

**A job can be cancelled; cancellation is cooperative and ends in a `cancelled` state that Retry can resume.**
The worker checks a flag before each model call, scene, compile attempt and stage. `JobCancelled` is a `BaseException` so existing `except Exception` blocks (which turn errors into failed scenes) cannot swallow it. A mid-render Manim process finishes first (up to a couple of minutes), the UI shows "Cancelling…" meanwhile. A job with no live worker (waiting for review, or orphaned) is cancelled at once. Finished scenes and narration are kept, so Retry reuses them.

**Edge TTS requests time out after 45 s and fall back to the standard voice.**
Edge can accept a request and never answer. One stuck clip stalled a whole job for minutes.

**A server restart marks running jobs as failed so they can be retried.**
Job state is in memory; a restarted server cannot continue a worker that died. Retry reuses the approved script, narration and finished scenes.

**The progress poller uses arrow-wrapped timers.**
Calling `setTimeout` as a method of another object throws "Illegal invocation" in browsers, which stalled polling after the first request. Tests enforce browser timer semantics.

## Code structure

**Backend is split into 9 packages with a one-way layer order.**
So an agent working on one concern loads only that folder. `test_architecture.py` enforces the order and a file-size limit.

**`p2l_runtime/` holds the modules the render subprocess imports by bare name.**
Generated scenes do `from visual_primitives import *`; Python only auto-loads `sitecustomize` from the top of a `PYTHONPATH` entry. Keep these file names stable.

**Moved functions are re-exported from their old module.**
Tests and callers patch names such as `video_generator.update_job_status`. A re-export keeps those patches working during a split.

**The two biggest functions (`_generate_and_compile`, `generate_rendering_workflow`) are not split yet.**
Splitting them means changing logic, not moving code. Do it as its own change with tests.

**Frontend is React + Vite; Flask serves `frontend/dist`.**
One build step, typed API, testable state. The old vanilla page was removed; if `dist/` is missing, `/` returns a 503 that says how to build it.

**The repo has one clean first commit.**
The step-by-step history of the migration lives in the old repository (`prompt2tutorial-prelaunch`).

**Model-written routing hints are coerced, not enforced.**
Domain tags only choose prompt modules. A bad hint must not fail a whole job, so unknown tags map to the closest known tag, or are dropped. Structural completeness of the storyboard (one entry per scene) is still strict.
