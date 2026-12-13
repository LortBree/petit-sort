"""Tests for SafetyGuard download, lock, symlink, folder validation, and batch checks."""

from __future__ import annotations

import os
from pathlib import Path
import time

import pytest

from petitsort.guard import SafetyGuard


def test_ignores_partial_downloads_and_locks(tmp_path: Path) -> None:
    for name in (
        "report.pdf.crdownload",
        "archive.zip.part",
        "installer.dmg.download",
        "draft.tmp",
        "~$Report.docx",
        ".DS_Store",
        "github-recovery-codes.txt",
        "apikey.txt",
    ):
        p = tmp_path / name
        p.write_text("data", encoding="utf-8")
        ignored, reason = SafetyGuard.is_ignored(p)
        assert ignored, f"Expected {name} to be ignored, got {reason}"


def test_ignores_symlinks(tmp_path: Path) -> None:
    real = tmp_path / "real.pdf"
    real.write_bytes(b"%PDF-1.4")
    link = tmp_path / "link.pdf"
    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip("symlinks require elevated privileges on Windows")
    ignored, reason = SafetyGuard.is_ignored(link)
    assert ignored and reason == "symlink"


def test_wait_until_stable_and_safe_dest(tmp_path: Path) -> None:
    f = tmp_path / "settled.pdf"
    f.write_bytes(b"hello world")
    ok_new, reason_new = SafetyGuard.wait_until_stable(f, min_age_sec=60.0, checks=2, interval_sec=0.05)
    assert not ok_new and reason_new == "too_new"

    old = time.time() - 10.0
    os.utime(f, (old, old))
    ok, reason = SafetyGuard.wait_until_stable(f, min_age_sec=1.0, checks=2, interval_sec=0.05)
    assert ok and reason == "stable"

    dst_dir = tmp_path / "out"
    dst_dir.mkdir()
    (dst_dir / "doc.pdf").write_bytes(b"existing")
    assert SafetyGuard.safe_dest_path(dst_dir, "doc.pdf").name == "doc (1).pdf"

    with pytest.raises(ValueError):
        SafetyGuard.safe_dest_path(dst_dir, "../escape.pdf")


def test_validate_folder_name_and_batch_office_lock(tmp_path: Path) -> None:
    assert SafetyGuard.validate_folder_name("  Cloud Security  ") == "Cloud Security"
    for bad in ("", ".", "..", ".hidden", "a/b", "a\\b", "bad:name"):
        with pytest.raises(ValueError):
            SafetyGuard.validate_folder_name(bad)

    doc = tmp_path / "TK1-W4-S9-R0 Practicum.docx"
    doc.write_bytes(b"docx-bytes")
    lock = tmp_path / "~$1-W4-S9-R0 Practicum.docx"
    lock.write_bytes(b"lock")
    clean = tmp_path / "clean_report.pdf"
    clean.write_bytes(b"%PDF-1.4 content")

    old = time.time() - 10.0
    os.utime(doc, (old, old))
    os.utime(clean, (old, old))

    ready, skipped = SafetyGuard.filter_stable_batch(
        [doc, clean], min_age_sec=1.0, checks=2, interval_sec=0.05, skip_sleep=False
    )
    assert ready == [clean]
    assert {Path(s["path"]).name: s["reason"] for s in skipped}[doc.name] == "open_in_office"
