"""Logging setup for ATSspy.

Diagnostic events (scraper blocks, request errors, Discord failures) go through
the stdlib `logging` module so they get timestamps and levels and can be tuned
or silenced without touching call sites. Human-facing run summaries in `main.py`
stay as plain `print` on purpose.

Logging and the live scrape-status display (ATSspy.status) share one `Console`
so rich.Live can park log lines above the in-place status panel instead of
corrupting it.
"""

import logging

from rich.console import Console
from rich.logging import RichHandler

# force_terminal: IDE run consoles (PyCharm, etc.) report isatty()=False even
# though they do render ANSI cursor-control codes, so rich's auto-detection
# would otherwise disable live in-place updates and only print once at exit.
console = Console(force_terminal=True)

DATE_FORMAT = "%H:%M:%S"


def configure_console(live: bool) -> Console:
    """(Re)build the shared console and return it.

    live=True forces terminal mode so the in-place status bar redraws even in
    IDE run consoles. live=False lets rich auto-detect: when output is a real
    terminal it stays colored, but when redirected to a file isatty() is False
    so ANSI/color is dropped — the log stays clean and greppable on disk.
    """
    global console
    console = Console(force_terminal=True if live else None, no_color=not live)
    return console


def setup_logging(level: int = logging.INFO) -> None:
    """Configure root logging. Call once at startup before any logging happens."""
    handler = RichHandler(console=console, show_path=False, omit_repeated_times=False)
    handler.setFormatter(logging.Formatter("%(name)s | %(message)s", datefmt=DATE_FORMAT))
    logging.basicConfig(level=level, handlers=[handler])
    logging.getLogger("httpx").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced logger, e.g. get_logger("scrapers") -> 'atsspy.scrapers'."""
    return logging.getLogger(f"atsspy.{name}")