"""Tests for Storage Manager, ~/Library leftover discovery, and server-side uninstall allowlist."""

from __future__ import annotations

from pathlib import Path
import plistlib

import pytest

from petitsort.config import Settings
from petitsort.storage import (
    clean_uninstall,
    get_storage_overview,
    inspect_app_leftovers,
    list_installed_apps,
)


def _make_fake_app(app_dir: Path, name: str, bundle_id: str) -> Path:
    app = app_dir / f"{name}.app"
    contents = app / "Contents"
    contents.mkdir(parents=True)
    with (contents / "Info.plist").open("wb") as fh:
        plistlib.dump({
            "CFBundleName": name,
            "CFBundleIdentifier": bundle_id,
            "CFBundleShortVersionString": "1.2.3",
        }, fh)
    (contents / "MacOS").mkdir()
    (contents / "MacOS" / name).write_bytes(b"bin")
    return app


def test_storage_overview_and_leftover_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    apps_dir = tmp_path / "Applications"
    apps_dir.mkdir()
    lib = tmp_path / "Library"
    (lib / "Caches" / "com.example.demo").mkdir(parents=True)
    (lib / "Caches" / "com.example.demo" / "cache.bin").write_bytes(b"123456")
    (lib / "Preferences").mkdir(parents=True)
    (lib / "Preferences" / "com.example.demo.plist").write_bytes(b"plist")
    # Apple system file must NEVER be matched
    (lib / "Preferences" / "com.apple.finder.plist").write_bytes(b"apple")

    app = _make_fake_app(apps_dir, "DemoTool", "com.example.demo")
    apple_app = _make_fake_app(apps_dir, "Safari", "com.apple.Safari")

    ov = get_storage_overview(Settings(), base_home=tmp_path)
    assert ov["disk"]["total_bytes"] > 0

    listed = list_installed_apps(app_dirs=[apps_dir], base_home=tmp_path)
    by_name = {a["app_name"]: a for a in listed}
    assert by_name["DemoTool.app"]["protected"] is False
    assert by_name["Safari.app"]["protected"] is True

    insp = inspect_app_leftovers(app, app_dirs=[apps_dir], library_root=lib, base_home=tmp_path)
    item_names = {it["name"] for it in insp["items"]}
    assert "DemoTool.app" in item_names
    assert "com.example.demo" in item_names
    assert "com.example.demo.plist" in item_names
    assert "com.apple.finder.plist" not in item_names

    # Protected app cannot be uninstalled
    with pytest.raises(ValueError):
        clean_uninstall(apple_app, [str(apple_app)], app_dirs=[apps_dir], library_root=lib, base_home=tmp_path)

    # Arbitrary path not in inspected allowlist must be rejected
    evil = tmp_path / "important.txt"
    evil.write_text("keep", encoding="utf-8")
    with pytest.raises(ValueError):
        clean_uninstall(app, [str(evil)], app_dirs=[apps_dir], library_root=lib, base_home=tmp_path)

    # Mock trash_path so we never touch the user's real macOS Trash in unit tests
    trashed_calls: list[Path] = []
    monkeypatch.setattr("petitsort.storage.SafetyGuard.trash_path", lambda p: trashed_calls.append(p) or True)
    res = clean_uninstall(
        app,
        [str(app), str(lib / "Caches" / "com.example.demo")],
        app_dirs=[apps_dir],
        library_root=lib,
        base_home=tmp_path,
    )
    assert res["ok"] is True
    assert len(trashed_calls) == 2
