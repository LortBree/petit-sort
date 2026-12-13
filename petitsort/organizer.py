"""File organization orchestrator: sort queue, selective move, subfolder creation, and undo."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import shutil
from typing import Any
import uuid

from petitsort.classifier import HybridClassifier, discover_kuliah_subfolders
from petitsort.config import Settings, validate_home_path
from petitsort.db import HistoryRepo
from petitsort.guard import SafetyGuard
from petitsort.sync import sync_kerjaan


class Organizer:
    """Routes settled files safely, supports checkbox queue sorting, and logs undo history."""

    def __init__(
        self,
        settings: Settings,
        repo: HistoryRepo,
        classifier: HybridClassifier,
        base_home: Path | None = None,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.classifier = classifier
        self.base_home = base_home

    def available_destinations(self) -> list[dict[str, str]]:
        """List existing destination folders plus current-month Kerjaan & Screenshots targets."""
        ym = datetime.now().strftime("%Y-%m")
        kerjaan_root = self.settings.resolve_dir("kerjaan_dir", self.base_home)
        kuliah_root = self.settings.resolve_dir("kuliah_dir", self.base_home)
        absensi_dir = self.settings.resolve_dir("absensi_dir", self.base_home)
        shots_dir = self.settings.resolve_dir("screenshots_dir", self.base_home)
        images_dir = self.settings.resolve_dir("images_dir", self.base_home)
        videos_dir = self.settings.resolve_dir("videos_dir", self.base_home)
        inst_dir = self.settings.resolve_dir("installers_dir", self.base_home)
        archives_dir = self.settings.resolve_dir("archives_dir", self.base_home)
        code_dir = self.settings.resolve_dir("code_dir", self.base_home)
        other_dir = self.settings.resolve_dir("other_dir", self.base_home)
        flac_dir = self.settings.resolve_dir("music_flac_dir", self.base_home)
        music_dir = self.settings.resolve_dir("music_dir", self.base_home)

        entries: list[dict[str, str]] = []
        seen: set[str] = set()

        def add(label: str, path: Path, category: str) -> None:
            key = str(path.resolve())
            if key not in seen:
                seen.add(key)
                entries.append({"label": label, "path": key, "category": category})

        add(f"Kerjaan / {ym}", kerjaan_root / ym, "Kerjaan")
        if kerjaan_root.exists():
            for d in sorted(kerjaan_root.iterdir(), reverse=True):
                if d.is_dir() and not d.name.startswith(".") and d.name not in {"ABSENSI BULANAN"}:
                    add(f"Kerjaan / {d.name}", d, "Kerjaan")
        add("Kerjaan / ABSENSI BULANAN", absensi_dir, "Absensi")

        for sub in discover_kuliah_subfolders(kuliah_root):
            add(f"Kuliah / {sub}", kuliah_root / sub, "Kuliah")

        add(f"Screenshots / {ym}", shots_dir / ym, "Screenshots")
        add(f"Images / {ym}", images_dir / ym, "Images")
        add(f"Videos / {ym}", videos_dir / ym, "Videos")
        add("Downloads / Installers", inst_dir, "Installers")
        add(f"Archives / {ym}", archives_dir / ym, "Archives")
        add("Documents / Code", code_dir, "Code")
        add("Music", music_dir, "Music")
        add("Music / FLAC", flac_dir, "Music")
        add(f"Other / {ym}", other_dir / ym, "Other")
        return entries

    def _collect_watched_files(self) -> list[Path]:
        files: list[Path] = []
        for watch_dir in self.settings.resolve_watched(self.base_home):
            if not watch_dir.exists():
                continue
            for item in sorted(watch_dir.iterdir(), key=lambda p: p.name.lower()):
                if not item.is_dir():
                    files.append(item)
        return files

    def get_queue(self) -> dict[str, Any]:
        """Inspect watched folders and build the checkbox sort queue for the UI."""
        all_files = self._collect_watched_files()
        ready_files, skipped = SafetyGuard.filter_stable_batch(
            all_files,
            min_age_sec=self.settings.min_age_sec,
            checks=self.settings.stability_checks,
            interval_sec=self.settings.stability_interval_sec,
            skip_sleep=True,
        )
        folders = self.available_destinations()
        known_paths = {f["path"] for f in folders}
        items: list[dict[str, Any]] = []

        for p in ready_files:
            dec = self.classifier.classify(p, self.settings, base_home=self.base_home)
            if dec.category == "Ignored":
                skipped.append({"status": "skipped", "path": str(p), "reason": dec.reason})
                continue
            suggested_str = str(dec.dest_dir.resolve()) if dec.dest_dir else ""
            if suggested_str and suggested_str not in known_paths and dec.dest_dir:
                folders.append({
                    "label": f"{dec.category} / {dec.dest_dir.name}",
                    "path": suggested_str,
                    "category": dec.category,
                })
                known_paths.add(suggested_str)
            try:
                size_bytes = p.stat().st_size
            except OSError:
                size_bytes = 0
            items.append({
                "path": str(p.resolve()),
                "name": p.name,
                "size_bytes": size_bytes,
                "category": dec.category,
                "method": dec.method,
                "confidence": dec.confidence,
                "suggested_dest": suggested_str,
                "predicted_label": dec.predicted_label,
                "recommended_new_folder": dec.recommended_new_folder,
                "auto_checked": dec.method in {"RULE", "ML"},
                "reason": dec.reason,
            })

        return {"items": items, "folders": folders, "skipped_count": len(skipped)}

    def create_subfolder(self, parent_kind: str, name: str) -> dict[str, Any]:
        """Safely create a new subfolder inside Kuliah or Kerjaan."""
        if parent_kind not in {"kuliah", "kerjaan"}:
            raise ValueError("parent_kind must be 'kuliah' or 'kerjaan'")
        clean = SafetyGuard.validate_folder_name(name)
        root = self.settings.resolve_dir(
            "kuliah_dir" if parent_kind == "kuliah" else "kerjaan_dir",
            self.base_home,
        )
        target = (root / clean).resolve()
        if root.resolve() not in target.parents:
            raise ValueError("Destination escaped target directory")
        target.mkdir(parents=True, exist_ok=True)
        return {
            "ok": True,
            "path": str(target),
            "label": f"{'Kuliah' if parent_kind == 'kuliah' else 'Kerjaan'} / {clean}",
            "folders": self.available_destinations(),
        }

    def _can_create_missing_dest(self, dst_dir: Path, explicit_create: bool) -> bool:
        if dst_dir.exists():
            return True
        if explicit_create or self.settings.allow_auto_create_subfolders:
            return True
        kerjaan_root = self.settings.resolve_dir("kerjaan_dir", self.base_home).resolve()
        shots_root = self.settings.resolve_dir("screenshots_dir", self.base_home).resolve()
        images_root = self.settings.resolve_dir("images_dir", self.base_home).resolve()
        videos_root = self.settings.resolve_dir("videos_dir", self.base_home).resolve()
        inst_root = self.settings.resolve_dir("installers_dir", self.base_home).resolve()
        archives_root = self.settings.resolve_dir("archives_dir", self.base_home).resolve()
        code_root = self.settings.resolve_dir("code_dir", self.base_home).resolve()
        other_root = self.settings.resolve_dir("other_dir", self.base_home).resolve()
        absensi_root = self.settings.resolve_dir("absensi_dir", self.base_home).resolve()
        flac_root = self.settings.resolve_dir("music_flac_dir", self.base_home).resolve()
        music_root = self.settings.resolve_dir("music_dir", self.base_home).resolve()
        resolved = dst_dir.resolve()
        if resolved in {
            kerjaan_root, shots_root, images_root, videos_root, inst_root,
            archives_root, code_root, other_root, absensi_root, flac_root, music_root,
        }:
            return True
        # Allow automatic YYYY-MM folders inside standard non-Kuliah categories
        monthly_roots = {kerjaan_root, shots_root, images_root, videos_root, archives_root, other_root}
        if resolved.parent in monthly_roots and len(resolved.name) == 7 and resolved.name[4] == "-":
            return True
        return False

    def _move_one(
        self,
        src: Path,
        dst_dir: Path,
        category: str,
        method: str,
        confidence: float,
        batch_id: str,
        dry_run: bool = False,
        explicit_create: bool = False,
    ) -> dict[str, Any]:
        if not self._can_create_missing_dest(dst_dir, explicit_create=explicit_create):
            return {
                "status": "needs_review",
                "path": str(src),
                "name": src.name,
                "category": "NeedsReview",
                "method": "NO_AUTO_MKDIR",
                "confidence": confidence,
                "reason": f"folder_not_created:{dst_dir.name}",
            }
        dst_path = SafetyGuard.safe_dest_path(dst_dir, src.name)
        if dry_run:
            return {
                "status": "would_move",
                "src_path": str(src),
                "dst_path": str(dst_path),
                "name": src.name,
                "category": category,
                "method": method,
                "confidence": confidence,
            }
        shutil.move(str(src), str(dst_path))
        tx_id = self.repo.log_move(
            batch_id=batch_id,
            src_path=str(src),
            dst_path=str(dst_path),
            category=category,
            method=method,
            confidence=confidence,
        )
        return {
            "status": "moved",
            "tx_id": tx_id,
            "batch_id": batch_id,
            "src_path": str(src),
            "dst_path": str(dst_path),
            "name": src.name,
            "category": category,
            "method": method,
            "confidence": confidence,
        }

    def sort_selected(self, selections: list[dict[str, Any]]) -> dict[str, Any]:
        """Move only user-checked files from watched_dirs to validated home destinations."""
        if not isinstance(selections, list) or not selections:
            raise ValueError("No files selected")
        watched_roots = {d.resolve() for d in self.settings.resolve_watched(self.base_home)}
        kerjaan_root = self.settings.resolve_dir("kerjaan_dir", self.base_home).resolve()
        kuliah_root = self.settings.resolve_dir("kuliah_dir", self.base_home).resolve()

        batch_id = uuid.uuid4().hex[:12]
        moved: list[dict[str, Any]] = []
        errors: list[str] = []

        for entry in selections:
            src_raw = str(entry.get("src_path") or "")
            dst_raw = str(entry.get("dst_dir") or "")
            if not src_raw or not dst_raw:
                raise ValueError("Each selection requires src_path and dst_dir")
            src = Path(src_raw).resolve()
            if src.parent not in watched_roots:
                raise ValueError(f"Source is not in watched directories: {src_raw}")
            ignored, reason = SafetyGuard.is_ignored(src)
            if ignored or SafetyGuard.has_office_lock(src) or SafetyGuard.is_open_by_process(src):
                errors.append(f"Skipped active/protected file {src.name} ({reason})")
                continue
            dst_dir = validate_home_path(dst_raw, base_home=self.base_home)
            cat = "Kerjaan" if (dst_dir == kerjaan_root or kerjaan_root in dst_dir.parents) else (
                "Kuliah" if (dst_dir == kuliah_root or kuliah_root in dst_dir.parents) else "Organized"
            )
            res = self._move_one(
                src=src,
                dst_dir=dst_dir,
                category=cat,
                method="MANUAL_SELECT",
                confidence=1.0,
                batch_id=batch_id,
                dry_run=False,
                explicit_create=bool(entry.get("create_if_missing", False)),
            )
            if res["status"] == "moved":
                moved.append(res)
            else:
                errors.append(f"Could not move {src.name}: {res.get('reason')}")

        sync_res = None
        if self.settings.drive_sync_enabled and any(
            kerjaan_root in Path(m["dst_path"]).resolve().parents for m in moved
        ):
            sync_res = sync_kerjaan(self.settings, dry_run=False, base_home=self.base_home)

        return {
            "ok": len(moved) > 0 and not errors,
            "batch_id": batch_id,
            "moved": moved,
            "errors": errors,
            "error": "; ".join(errors) if errors else "",
            "sync": sync_res,
        }

    def process_file(
        self,
        path: Path,
        batch_id: str | None = None,
        dry_run: bool = False,
        check_stability: bool = True,
        trigger_sync: bool = False,
    ) -> dict[str, Any]:
        ignored, reason = SafetyGuard.is_ignored(path)
        if ignored:
            return {"status": "skipped", "path": str(path), "reason": reason}

        if check_stability:
            stable, st_reason = SafetyGuard.wait_until_stable(
                path,
                min_age_sec=self.settings.min_age_sec,
                checks=self.settings.stability_checks,
                interval_sec=self.settings.stability_interval_sec,
            )
            if not stable:
                return {"status": "skipped", "path": str(path), "reason": st_reason}

        dec = self.classifier.classify(path, self.settings, base_home=self.base_home)
        if dec.category == "NeedsReview" or dec.dest_dir is None:
            status = "needs_review" if dec.category == "NeedsReview" else "skipped"
            return {
                "status": status,
                "path": str(path),
                "name": path.name,
                "category": dec.category,
                "method": dec.method,
                "confidence": dec.confidence,
                "predicted_label": dec.predicted_label,
                "recommended_new_folder": dec.recommended_new_folder,
                "reason": dec.reason,
            }

        bid = batch_id or uuid.uuid4().hex[:12]
        res = self._move_one(
            src=path,
            dst_dir=dec.dest_dir,
            category=dec.category,
            method=dec.method,
            confidence=dec.confidence,
            batch_id=bid,
            dry_run=dry_run,
            explicit_create=dec.needs_create,
        )
        if res["status"] == "moved" and trigger_sync and self.settings.drive_sync_enabled and dec.category in {"Kerjaan", "Absensi"}:
            res["sync"] = sync_kerjaan(self.settings, dry_run=False, base_home=self.base_home)
        return res

    def scan_all(self, dry_run: bool = False, check_stability: bool = True) -> dict[str, Any]:
        batch_id = uuid.uuid4().hex[:12]
        moved: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        needs_review: list[dict[str, Any]] = []

        all_files = self._collect_watched_files()
        if check_stability:
            ready_files, batch_skipped = SafetyGuard.filter_stable_batch(
                all_files,
                min_age_sec=self.settings.min_age_sec,
                checks=self.settings.stability_checks,
                interval_sec=self.settings.stability_interval_sec,
                skip_sleep=dry_run,
            )
            skipped.extend(batch_skipped)
        else:
            ready_files = all_files

        for item in ready_files:
            res = self.process_file(
                item,
                batch_id=batch_id,
                dry_run=dry_run,
                check_stability=False,
                trigger_sync=False,
            )
            st = res["status"]
            if st in {"moved", "would_move"}:
                moved.append(res)
            elif st == "needs_review":
                needs_review.append(res)
            else:
                skipped.append(res)

        sync_res = None
        if (
            not dry_run
            and self.settings.drive_sync_enabled
            and any(m.get("category") in {"Kerjaan", "Absensi"} for m in moved)
        ):
            sync_res = sync_kerjaan(self.settings, dry_run=False, base_home=self.base_home)

        return {
            "batch_id": batch_id,
            "dry_run": dry_run,
            "moved": moved,
            "needs_review": needs_review,
            "skipped_count": len(skipped),
            "sync": sync_res,
        }

    def undo(self, tx_id: int | None = None) -> dict[str, Any]:
        if tx_id is not None:
            row = self.repo.get_move(tx_id)
            if not row or row.get("undone_at"):
                return {"ok": False, "error": "transaction_not_found_or_already_undone", "restored": []}
            rows = [row]
        else:
            rows = self.repo.get_last_active_batch()
            if not rows:
                return {"ok": False, "error": "nothing_to_undo", "restored": []}

        home = (self.base_home or Path.home()).resolve()
        restored: list[dict[str, Any]] = []
        errors: list[str] = []

        for row in rows:
            src = Path(row["src_path"]).resolve()
            dst = Path(row["dst_path"]).resolve()
            if home not in src.parents or home not in dst.parents:
                errors.append(f"Outside home path for tx {row['id']}")
                continue
            if not dst.exists():
                errors.append(f"Destination missing: {dst}")
                continue
            target = SafetyGuard.safe_dest_path(src.parent, src.name)
            shutil.move(str(dst), str(target))
            self.repo.mark_undone(int(row["id"]))
            restored.append({"tx_id": row["id"], "from": str(dst), "to": str(target)})

        return {"ok": len(restored) > 0 and not errors, "restored": restored, "errors": errors}
