"""Loaded automatically by Python in the Manim render subprocess.

``concat_video._manim_env`` puts ``src`` on PYTHONPATH and sets
``P2L_NO_LATEX_SHIM=1``; every other process ignores this file. The fallback
is always installed (one no-LaTeX contract), even where LaTeX exists.
"""

import os

if os.environ.get("P2L_NO_LATEX_SHIM") == "1":
    try:
        import no_latex_runtime

        no_latex_runtime.install()
    except Exception as exc:  # never block a render on the shim itself
        print(f"[P2L] no-LaTeX fallback unavailable: {exc}")
