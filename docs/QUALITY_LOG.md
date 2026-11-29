# Quality log

Defects seen in real test videos, what fixed them, and what is still open. This is the improvement backlog. Update it when you fix or find a defect, and look at a rendered frame or the contact sheet (`media/jobs/<id>/qa/contact_sheet.png`), not only the log.

## Reference runs

Topics: "Why do planes fly" and "Why is the Sun so important for life on Earth?", 2 minutes.

| Route | Scenes | Cost | Video length | Notes |
|---|---|---|---|---|
| Flash Lite, early | 10 | $0.065 | 87 s (target 120) | Script 25–30% short; faint, garbled labels |
| Terra one-shot (tool loop failing) | 12 | $0.24 | 123 s | Recognisable subjects; 1 timeout repair |
| Terra with tool loop | 10 | $0.49 | 95 s | Best looking; 4 scenes flagged |
| Flash Lite, new prompts | 13 | $0.083 | 128 s | Length fixed; text defects remain (below) |
| GemTerra (Gemini plans, Terra builds all) | 14 | $0.71 | 121 s | All scenes routed to Terra (route since removed) |
| Flash Lite medium, honeycomb (old app) | 13 | $0.074 | 126 s | 7 of 13 scenes ran out of tool rounds |
| Flash Lite medium, planes (old app) | 15 | $0.105 | 128 s | 12 of 15 ran out of rounds; blank scene 5 |
| Flash Lite medium, planes (new app) | 12 | $0.082 | 131 s | 10 of 12 ran out of rounds; narration 9% over target |

## Fixed

| Defect | Fix |
|---|---|
| Navy backgrounds, low contrast | Pure black canvas and 22-colour palette enforced on every compile (`authoring/style_enforcer.py`). |
| `NameError` on bare easing names, bad JSON, duplicated-module indentation | Mechanical fixers in `core/schemas.py` and `authoring/manim_generator.py` (`qualify_rate_functions`, primitives import injection, AST-based locator). |
| Terra tool loop failed on every scene (HTTP 400 with reasoning) | Retry with reasoning off (`llm/llm_tools.py`). |
| Scripts 20–30% short for the target length | Resize prompt states the missing words and asks for extra scenes; a word-count self-check in the script prompt (`planning/animations.py`). 83 s became 119 s. |
| Terra submitted after one layout fix without re-checking | `submit` waits for a passing `check_layout` (`authoring/scene_tools.py`). |
| Labels dimmed to 0.3–0.5 opacity (unreadable) | Prompt: dim shapes only, never labels below 0.75; enforcer raises small-text opacity set at creation. |
| Storyboard colour names differed from the rendered colours | Storyboard uses palette role names; prompt translates Manim names. |
| Labels on lines/arrows, rays through objects, cut-off or lopsided frames, white-out | New layout rules in the scene prompt. Improved in the last run but not eliminated. |
| Clean scenes spent 4-5 of 5 tool rounds on dry_run, check_layout, check_timing, submit in turn | `dry_run` now returns compile, layout and timing in one report; one clean report is enough to submit (`authoring/scene_tools.py`). |
| Invented colour names (`ORANGE_D`, `CYAN`, `AMBER`) failed the compile | Snapped to the nearest palette colour (`authoring/style_enforcer.py`). |
| Out-of-rounds scenes shipped the last compiled code even if an earlier one was cleaner | The compiled version with the fewest layout issues is used. |
| Gemini free-tier 429 (15 requests/min) dropped a scene to unchecked one-shot | Tool-loop retries wait for the server's `retryDelay` (`llm/llm_tools.py`). |
| Near-static or edge-clipped scenes shipped unrepaired (advisory repairs are off) | `no_meaningful_change` and `content_near_edge_possible_clipping` now get the one bounded visual repair (`rendering/scene_render_policy.py`). |
| Edge TTS hang stalled a whole job | 45 s timeout and voice fallback (`media/tts_generator.py`). |
| Studio stopped polling after the first request | Arrow-wrapped timers in `frontend/src/api/poller.ts`, with tests. |

## Storyboard and log fixes (job bfd27235)

| Defect | Cause | Fix |
|---|---|---|
| Job failed at the storyboard: `unknown domain tag 'engineering_physics'` | The model invented a tag and the closed-taxonomy validator treated it as fatal | `coerce_domain_tag` in `core/schemas.py`: exact match, else a known tag sharing a word, else dropped (secondary) or `general` (primary). Over-long secondary lists are trimmed |
| Recovery returned a 1-of-20-scene storyboard and the job failed | One repair only, and it hit the same bad tag | An incomplete storyboard gets a second repair (`planning/storyboard.py`) |
| "Setting up LLM client / Script generated" repeated after approval | The resumed poll started at message 0 and replayed the backlog | `startPoller(..., startSeq)`; `useStudio` keeps the last shown seq |

## Open

| Defect | Seen in | Idea | Effort |
|---|---|---|---|
| Raw LaTeX in a label (`4H \rightarrow He + Energy`) | Flash Lite run, scene 3 | Convert LaTeX commands in `Text` strings to Unicode in the style enforcer | small |
| Labels faded during a beat (`.animate.set_opacity`) stay faint | Flash Lite run, scenes 1, 5, 6, 8 | Enforcer also handles `.animate.set_opacity` on text | small |
| Large solid white fill (cloud shape) | Flash Lite run, scene 10 | Snap large white fills to a deep palette colour | small |
| Overlapping or clipped labels | Flash Lite run, scenes 5, 12, 13 ("Outgoing Infrared Radi…") | Add "label crosses a line or arrow" and "cut off at the edge" checks to `check_layout` | medium |
| Flash Lite uses all 5 rounds and ships its last compile | 12 of 13 scenes | Raise the round limit to 6, or relax the gate after round 4 | small |
| Long still stretches inside scenes | Terra run, scenes 1, 5, 7, 10 | Flag in `check_timing` | medium |
| Rays or arrows through the object they should stop at | all routes, less often now | A vision-model frame review | large (cost per job) |
| Repair after a compile failure is one-shot | n/a (failures are rare) | Use the tool loop for repair | medium |
| Second Edge TTS clip occasionally returns no audio | several runs | Already falls back; add a warning when it repeats | small |
| `_generate_and_compile` (436 lines) and `generate_rendering_workflow` (703 lines) are too large | n/a | Split along their existing sections, as a separate change | large |
| Landing-page motion (custom cursor, particles, glass dropdowns) not in the React Studio | n/a | Add back if wanted | medium |
