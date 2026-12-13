"""Tests for Sort Queue, folder creation, selective sort, undo, and HTTP API endpoints."""

from __future__ import annotations

import json
from pathlib import Path
import threading
import urllib.error
import urllib.request

import pytest

from petitsort.classifier import HybridClassifier
from petitsort.config import Settings
from petitsort.db import HistoryRepo
from petitsort.organizer import Organizer
from petitsort.server import create_server


def test_queue_create_folder_sort_selected_and_undo(tmp_path: Path) -> None:
    dl = tmp_path / "Downloads"
    kuliah = tmp_path / "Documents" / "Kuliah" / "Netcom & Praktikum"
    dl.mkdir(parents=True)
    kuliah.mkdir(parents=True)

    f1 = dl / "Invoice_Report_2026-11.txt"
    f2 = dl / "Other_Note.txt"
    f1.write_text("Quarterly invoice report", encoding="utf-8")
    f2.write_text("keep me", encoding="utf-8")

    settings = Settings(min_age_sec=0.0, stability_checks=2, stability_interval_sec=0.01)
    repo = HistoryRepo(tmp_path / "history.db")
    clf = HybridClassifier(tmp_path / "missing.joblib")
    org = Organizer(settings, repo, clf, base_home=tmp_path)

    q = org.get_queue()
    by_name = {it["name"]: it for it in q["items"]}
    assert by_name[f1.name]["auto_checked"] is True
    assert by_name[f2.name]["auto_checked"] is False

    created = org.create_subfolder("kuliah", "Cloud Security")
    assert Path(created["path"]).is_dir()

    # Sort ONLY f1, leaving f2 untouched
    res = org.sort_selected([{"src_path": str(f1), "dst_dir": by_name[f1.name]["suggested_dest"]}])
    assert res["ok"] is True
    assert not f1.exists()
    assert f2.exists()

    undo_res = org.undo()
    assert undo_res["ok"] is True
    assert f1.exists()
    assert repo.list_moves() == []
    assert len(repo.list_moves(include_undone=True)) == 1


def test_http_api_queue_folders_storage_and_security(tmp_path: Path) -> None:
    (tmp_path / "Downloads").mkdir()
    (tmp_path / "Desktop").mkdir()
    (tmp_path / "Documents" / "Kuliah").mkdir(parents=True)
    apps_dir = tmp_path / "Applications"
    apps_dir.mkdir()
    lib = tmp_path / "Library"
    lib.mkdir()

    server, ctx = create_server(
        port=0,
        config_path=tmp_path / "settings.json",
        db_path=tmp_path / "history.db",
        model_path=tmp_path / "model.joblib",
        token_path=tmp_path / "api.token",
        base_home=tmp_path,
        app_dirs=[apps_dir],
        library_root=lib,
    )
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    try:
        base = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{base}/api/health") as resp:
            assert json.loads(resp.read()) == {"ok": True}

        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(f"{base}/api/queue")
        assert exc.value.code == 401

        def api_req(path: str, method: str = "GET", body: dict | None = None):
            data = json.dumps(body).encode() if body is not None else None
            headers = {"X-PetitSort-Token": ctx.token}
            if data is not None:
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read())

        assert api_req("/api/status")["ok"] is True
        assert api_req("/api/queue")["ok"] is True
        assert api_req("/api/storage/overview")["disk"]["total_bytes"] > 0
        assert api_req("/api/storage/apps")["apps"] == []

        folder_res = api_req("/api/folders", method="POST", body={"parent_kind": "kuliah", "name": "Cyber Defense"})
        assert folder_res["ok"] is True
        assert (tmp_path / "Documents" / "Kuliah" / "Cyber Defense").is_dir()

        with pytest.raises(urllib.error.HTTPError) as bad_folder:
            api_req("/api/folders", method="POST", body={"parent_kind": "kuliah", "name": "../escape"})
        assert bad_folder.value.code == 400

        saved = api_req("/api/settings", method="PUT", body={"allow_auto_create_subfolders": True})
        assert saved["settings"]["allow_auto_create_subfolders"] is True
    finally:
        ctx.watcher.stop()
        server.shutdown()
        server.server_close()
