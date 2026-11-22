import os
import time

import pytest

from src.core import housekeeping
from src.core.housekeeping import cleanup_old_reports


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "cleanup_test"  # conftest already puts other dirs into tmp_path
    d.mkdir()
    return d


def touch(path, age_hours):
    path.write_text("x")
    t = time.time() - age_hours * 3600
    os.utime(path, (t, t))


def names(folder):
    return sorted(p.name for p in folder.iterdir())


def test_removes_only_old_report_files(folder):
    touch(folder / "old.md", 48)
    touch(folder / "old.pdf", 30)
    touch(folder / "new.md", 1)
    touch(folder / "notes.txt", 100)  # not a report: never touched
    assert cleanup_old_reports(folder, max_age_hours=24, force=True) == 2
    assert names(folder) == ["new.md", "notes.txt"]


def test_caps_total_number_of_files(folder, monkeypatch):
    monkeypatch.setattr(housekeeping, "MAX_FILES", 3)
    for i in range(6):
        touch(folder / f"r{i}.md", 5 - i)  # r0 is the oldest
    assert cleanup_old_reports(folder, max_age_hours=24, force=True) == 3
    assert names(folder) == ["r3.md", "r4.md", "r5.md"]


def test_is_throttled(folder):
    cleanup_old_reports(folder, 24, force=True)
    touch(folder / "old.md", 48)
    assert cleanup_old_reports(folder, 24) == 0  # within the throttle window
    assert (folder / "old.md").exists()


def test_missing_directory_is_fine(folder):
    assert cleanup_old_reports(folder / "nope", 24, force=True) == 0
