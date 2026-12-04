"""auto-pickle — run queued jobs from a GitHub repository on your own machine.

The bridge watches ``dispatch/pending/*.json`` in a git repository, executes each
job locally (Claude Code CLI, a Playwright script, a deploy script, an allowlisted
shell command), writes ``dispatch/done/*.json``, commits the result and pushes it
back — optionally pinging a webhook. Because the work happens on your computer,
it uses your IP address and your real browser profile, which is what sites that
block "unrecognised environments" actually check.
"""

from __future__ import annotations

__version__ = "0.1.0"
__all__ = ["__version__"]
