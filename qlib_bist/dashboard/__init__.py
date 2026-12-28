"""The local dashboard in Turkish. Start it with ``panel.cmd``; see docs/architecture/dashboard.md.

It shows what the bot has stored and calls the same functions as the command line.
Nothing in the rest of the package may import it.
"""

import sys

# Every Pillow version up to 13.0.0 can crash in ImageMath (CVE-2026-137940), and Streamlit requires Pillow.
# Nothing here needs that module, so it cannot be imported in the dashboard. See docs/security/findings.md.
if sys.modules.get("PIL.ImageMath") is None:
    sys.modules["PIL.ImageMath"] = None  # type: ignore[assignment]
