"""Disk housekeeping: generated reports must not accumulate forever."""

import logging
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_last_run = 0.0
MIN_INTERVAL_S = 600
MAX_FILES = 400


def cleanup_old_reports(reports_dir: str | Path, max_age_hours: float, force: bool = False) -> int:
    """Delete report files older than ``max_age_hours`` (and the oldest beyond MAX_FILES).

    Throttled to once per 10 minutes unless ``force``. Returns the number of files removed.
    """
    global _last_run
    with _lock:
        now = time.time()
        if not force and now - _last_run < MIN_INTERVAL_S:
            return 0
        _last_run = now

    removed = 0
    try:
        files = [p for p in Path(reports_dir).iterdir() if p.is_file() and p.suffix in {".md", ".pdf", ".html"}]
        files.sort(key=lambda p: p.stat().st_mtime)
        cutoff = now - max_age_hours * 3600
        excess = max(0, len(files) - MAX_FILES)
        for i, path in enumerate(files):
            if i < excess or path.stat().st_mtime < cutoff:
                try:
                    path.unlink()
                    removed += 1
                except OSError as e:  # in use / permissions: skip, try next time
                    logger.warning("Could not delete old report %s: %s", path.name, e)
    except FileNotFoundError:
        pass
    if removed:
        logger.info("Deleted %d old report files", removed)
    return removed
