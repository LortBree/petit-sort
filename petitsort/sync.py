"""One-way additive Google Drive sync via precompiled rclone binary."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
from typing import Any

from petitsort.config import Settings, validate_remote


def find_rclone() -> str | None:
    for candidate in (
        Path.home() / ".local" / "bin" / "rclone",
        Path("/usr/local/bin/rclone"),
    ):
        if candidate.is_file():
            return str(candidate)
    return shutil.which("rclone")


def get_drive_status(settings: Settings) -> dict[str, Any]:
    rclone_bin = find_rclone()
    if not rclone_bin:
        return {
            "installed": False,
            "binary_path": None,
            "version": None,
            "remote_configured": False,
            "remote": settings.rclone_remote,
        }

    version = None
    try:
        v = subprocess.run(
            [rclone_bin, "version"],
            capture_output=True,
            text=True,
            timeout=5,
            shell=False,
        )
        if v.returncode == 0 and v.stdout:
            version = v.stdout.splitlines()[0].strip()
    except (OSError, subprocess.SubprocessError):
        pass

    remote_name = settings.rclone_remote.split(":", 1)[0] + ":"
    remote_configured = False
    try:
        r = subprocess.run(
            [rclone_bin, "listremotes"],
            capture_output=True,
            text=True,
            timeout=5,
            shell=False,
        )
        if r.returncode == 0:
            remotes = {line.strip() for line in r.stdout.splitlines() if line.strip()}
            remote_configured = remote_name in remotes
    except (OSError, subprocess.SubprocessError):
        pass

    return {
        "installed": True,
        "binary_path": rclone_bin,
        "version": version,
        "remote_configured": remote_configured,
        "remote": settings.rclone_remote,
    }


def sync_kerjaan(
    settings: Settings, dry_run: bool = False, base_home: Path | None = None
) -> dict[str, Any]:
    """Run additive `rclone copy` from local Kerjaan folder to Drive remote."""
    remote = validate_remote(settings.rclone_remote)
    status = get_drive_status(settings)
    if not status["installed"]:
        return {"ok": False, "error": "rclone_not_installed", **status}
    if not status["remote_configured"]:
        return {
            "ok": False,
            "error": "rclone_remote_not_configured",
            "hint": "Run 'petitsort-ctl setup-drive' to authorize Google Drive.",
            **status,
        }

    src = settings.resolve_dir("kerjaan_dir", base_home)
    if not src.exists():
        return {"ok": False, "error": f"Source missing: {src}"}

    cmd = [
        str(status["binary_path"]),
        "copy",
        str(src),
        remote,
        "--exclude", ".DS_Store",
        "--exclude", ".venv/**",
        "--exclude", "Data Transaksi/**",
        "--exclude", "~$*",
        "--stats-one-line",
        "-v",
    ]
    if dry_run:
        cmd.append("--dry-run")

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=180,
        shell=False,
    )
    res = {
        "ok": proc.returncode == 0,
        "dry_run": dry_run,
        "returncode": proc.returncode,
        "remote": remote,
        "output": (proc.stdout + "\n" + proc.stderr).strip()[-4000:],
    }
    if proc.returncode != 0:
        res["error"] = f"rclone exited with code {proc.returncode}"
    return res
