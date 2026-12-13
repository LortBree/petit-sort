"""CLI entrypoint for Petit Sort."""

from __future__ import annotations

import argparse
import json
import sys

from petitsort.classifier import HybridClassifier
from petitsort.config import DB_PATH, MODEL_PATH, load_settings
from petitsort.db import HistoryRepo
from petitsort.organizer import Organizer
from petitsort.server import run_server
from petitsort.sync import get_drive_status, sync_kerjaan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="petitsort", description="Petit Sort file organizer")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_serve = sub.add_parser("serve", help="Run FSEvents watcher + loopback HTTP server")
    p_serve.add_argument("--port", type=int, default=None)

    p_run = sub.add_parser("run", help="Scan Downloads/Desktop once")
    p_run.add_argument("--dry-run", action="store_true")
    p_run.add_argument("--json", action="store_true")

    sub.add_parser("train", help="Train 2-level TF-IDF classifier from Kerjaan & Kuliah")

    p_undo = sub.add_parser("undo", help="Undo last batch or specific transaction ID")
    p_undo.add_argument("--id", type=int, default=None)

    p_sync = sub.add_parser("sync", help="Run additive rclone copy to Google Drive")
    p_sync.add_argument("--dry-run", action="store_true")

    p_status = sub.add_parser("status", help="Show model & Drive status")
    p_status.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    settings = load_settings()

    if args.cmd == "serve":
        run_server(port=args.port)
        return 0

    clf = HybridClassifier(MODEL_PATH)
    if args.cmd == "train":
        res = clf.train(settings)
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "status":
        payload = {
            "watcher_enabled": settings.watcher_enabled,
            "allow_auto_create_subfolders": settings.allow_auto_create_subfolders,
            "confidence_threshold": settings.confidence_threshold,
            "model": clf.model_info(),
            "drive": get_drive_status(settings),
        }
        print(json.dumps(payload, indent=2))
        return 0

    if args.cmd == "sync":
        res = sync_kerjaan(settings, dry_run=args.dry_run)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    repo = HistoryRepo(DB_PATH)
    org = Organizer(settings=settings, repo=repo, classifier=clf)

    if args.cmd == "run":
        res = org.scan_all(dry_run=args.dry_run, check_stability=True)
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "undo":
        res = org.undo(tx_id=args.id)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
