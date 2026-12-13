"""Download-safety, process-lock, symlink, folder-name, Trash, and no-clobber guards."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import time

TEMP_SUFFIXES = frozenset({
    ".crdownload", ".part", ".download", ".tmp", ".opdownload", ".partial",
})

SENSITIVE_NAMES = frozenset({
    "github-recovery-codes.txt", "apikey.txt", ".env", "id_rsa", "id_ed25519",
})


class SafetyGuard:
    """Protects partial downloads, active writes, symlinks, secrets, and Trash operations."""

    @staticmethod
    def is_ignored(path: Path) -> tuple[bool, str]:
        if path.is_symlink():
            return True, "symlink"
        if not path.exists():
            return True, "missing"
        if path.is_dir():
            return True, "directory"
        name = path.name
        lower = name.lower()
        if name.startswith(".") or name.startswith("~$"):
            return True, "hidden_or_office_lock"
        if lower in SENSITIVE_NAMES:
            return True, "sensitive_file"
        if any(s.lower() in TEMP_SUFFIXES for s in path.suffixes):
            return True, "partial_download"
        return False, "ok"

    @staticmethod
    def has_office_lock(path: Path) -> bool:
        """Detect Word/Excel/PowerPoint ~$ lock siblings in the same directory."""
        if path.suffix.lower() not in {".docx", ".xlsx", ".pptx", ".doc", ".xls", ".ppt"}:
            return False
        tail = path.name[2:] if len(path.name) > 4 else path.name
        try:
            for sibling in path.parent.iterdir():
                if sibling.name.startswith("~$") and sibling.name.endswith(tail):
                    return True
        except OSError:
            pass
        return False

    @staticmethod
    def find_open_paths(paths: list[Path]) -> set[str]:
        """Run one lsof -n -P check across all candidate paths."""
        if not paths:
            return set()
        try:
            proc = subprocess.run(
                ["lsof", "-n", "-P", "-F", "n", "--", *(str(p) for p in paths)],
                capture_output=True,
                text=True,
                timeout=8.0,
                shell=False,
            )
            open_set: set[str] = set()
            for line in (proc.stdout or "").splitlines():
                if line.startswith("n") and len(line) > 1:
                    open_set.add(line[1:])
            return open_set
        except (OSError, subprocess.SubprocessError):
            return set()

    @classmethod
    def is_open_by_process(cls, path: Path) -> bool:
        return str(path) in cls.find_open_paths([path])

    @classmethod
    def _precheck_age_and_size(cls, path: Path, min_age_sec: float) -> tuple[bool, str, int]:
        ignored, reason = cls.is_ignored(path)
        if ignored:
            return False, reason, 0
        try:
            st = path.stat()
        except OSError:
            return False, "stat_failed", 0
        if (time.time() - st.st_mtime) < min_age_sec:
            return False, "too_new", 0
        if st.st_size <= 0:
            return False, "empty_file", 0
        if cls.has_office_lock(path):
            return False, "open_in_office", 0
        return True, "ok", st.st_size

    @classmethod
    def wait_until_stable(
        cls,
        path: Path,
        min_age_sec: float = 3.0,
        checks: int = 2,
        interval_sec: float = 1.5,
    ) -> tuple[bool, str]:
        ok, reason, last_size = cls._precheck_age_and_size(path, min_age_sec)
        if not ok:
            return False, reason

        for _ in range(max(0, checks - 1)):
            time.sleep(interval_sec)
            ok2, reason2, cur_size = cls._precheck_age_and_size(path, min_age_sec)
            if not ok2:
                return False, reason2
            if cur_size != last_size:
                return False, "size_changing"
            last_size = cur_size

        if cls.is_open_by_process(path):
            return False, "open_in_process"
        return True, "stable"

    @classmethod
    def filter_stable_batch(
        cls,
        paths: list[Path],
        min_age_sec: float = 3.0,
        checks: int = 2,
        interval_sec: float = 1.5,
        skip_sleep: bool = False,
    ) -> tuple[list[Path], list[dict[str, str]]]:
        """Check many files concurrently with one shared sleep instead of O(N) sleeps."""
        candidates: list[tuple[Path, int]] = []
        skipped: list[dict[str, str]] = []

        for p in paths:
            ok, reason, size = cls._precheck_age_and_size(p, min_age_sec)
            if ok:
                candidates.append((p, size))
            else:
                skipped.append({"status": "skipped", "path": str(p), "reason": reason})

        if candidates and not skip_sleep and checks > 1:
            for _ in range(checks - 1):
                time.sleep(interval_sec)
                next_candidates: list[tuple[Path, int]] = []
                for p, prev_size in candidates:
                    ok, reason, cur_size = cls._precheck_age_and_size(p, min_age_sec)
                    if not ok:
                        skipped.append({"status": "skipped", "path": str(p), "reason": reason})
                    elif cur_size != prev_size:
                        skipped.append({"status": "skipped", "path": str(p), "reason": "size_changing"})
                    else:
                        next_candidates.append((p, cur_size))
                candidates = next_candidates

        open_paths = cls.find_open_paths([p for p, _ in candidates])
        ready: list[Path] = []
        for p, _ in candidates:
            if str(p) in open_paths:
                skipped.append({"status": "skipped", "path": str(p), "reason": "open_in_process"})
            else:
                ready.append(p)
        return ready, skipped

    @staticmethod
    def validate_folder_name(name: str) -> str:
        """Validate a single-segment subfolder name (no traversal or hidden names)."""
        if not isinstance(name, str):
            raise ValueError("Folder name must be a string")
        cleaned = name.strip()
        if (
            not cleaned
            or len(cleaned) > 80
            or cleaned in {".", ".."}
            or cleaned.startswith(".")
            or any(ch in cleaned for ch in ("/", "\\", ":", "\x00"))
        ):
            raise ValueError(f"Invalid folder name: {name!r}")
        return cleaned

    @staticmethod
    def safe_dest_path(dst_dir: Path, filename: str) -> Path:
        """Build a collision-free destination path contained strictly within dst_dir."""
        if not filename or Path(filename).name != filename or filename in (".", ".."):
            raise ValueError(f"Invalid filename: {filename!r}")
        resolved_dir = dst_dir.resolve()
        resolved_dir.mkdir(parents=True, exist_ok=True)
        candidate = (resolved_dir / filename).resolve()
        if resolved_dir not in candidate.parents:
            raise ValueError("Destination escaped target directory")

        if not candidate.exists():
            return candidate

        stem = Path(filename).stem
        suffix = Path(filename).suffix
        counter = 1
        while True:
            alt = (resolved_dir / f"{stem} ({counter}){suffix}").resolve()
            if resolved_dir not in alt.parents:
                raise ValueError("Destination escaped target directory")
            if not alt.exists():
                return alt
            counter += 1

    @staticmethod
    def trash_path(path: Path) -> bool:
        """Move a file or .app bundle safely to macOS Trash (reversible)."""
        if not path.exists() and not path.is_symlink():
            return False
        jxa = (
            'ObjC.import("Foundation");'
            "const fm = $.NSFileManager.defaultManager;"
            f"const url = $.NSURL.fileURLWithPath({json.dumps(str(path))});"
            "if (!fm.trashItemAtURLResultingItemURLError(url, null, null)) "
            'throw new Error("trashItemAtURL failed");'
        )
        proc = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", jxa],
            capture_output=True,
            text=True,
            timeout=15.0,
            shell=False,
        )
        return proc.returncode == 0
