"""Live scrape-progress tracking, rendered in place via rich.Live.

A single overwriting line (progress bar + counts) rather than a multi-line
table: multi-line live redraws need cursor-up support that IDE run consoles
(PyCharm, etc.) don't have, while a single line only needs carriage-return +
clear-current-line, which both real terminals and IDE consoles handle the
same way. One render path for every environment.

Thread-safe: dispatcher worker threads call finish() concurrently while the
main thread's Live loop calls render() on a timer.
"""

import threading
from dataclasses import dataclass, field

from rich.text import Text

BAR_WIDTH = 30


@dataclass
class ScrapeStatus:
    total: int
    completed: int = 0
    failed: int = 0
    stale: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def finish(self, ok: bool, stale: bool = False) -> None:
        with self._lock:
            self.completed += 1
            # Stale Workday coordinates are a data-quality issue, not a scrape
            # failure — count them in their own bucket so they stay visible
            # without inflating the "failed" tally.
            if stale:
                self.stale += 1
            elif not ok:
                self.failed += 1

    def render(self) -> Text:
        with self._lock:
            completed, failed, total = self.completed, self.failed, self.total
            stale = self.stale

        frac = completed / total if total else 1.0
        filled = round(BAR_WIDTH * frac)
        bar = "#" * filled + "-" * (BAR_WIDTH - filled)

        line = Text(f"[{bar}] ", style="cyan")
        line.append(f"{completed}/{total} ({frac:.0%})", style="bold")
        if failed:
            line.append(f"  {failed} failed", style="red")
        if stale:
            line.append(f"  {stale} stale", style="yellow")
        line.no_wrap = True
        line.overflow = "ellipsis"
        return line