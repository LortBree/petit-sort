"""Configuration loading, path validation, and secret token management for Petit Sort."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import re
import secrets
from typing import Any

CONFIG_DIR = Path.home() / ".config" / "petitsort"
CONFIG_PATH = CONFIG_DIR / "settings.json"
DATA_DIR = Path.home() / ".local" / "share" / "petitsort"
DB_PATH = DATA_DIR / "history.db"
MODEL_PATH = DATA_DIR / "model.joblib"
TOKEN_PATH = DATA_DIR / "api.token"

REMOTE_RE = re.compile(r"^[A-Za-z0-9_.-]+:[A-Za-z0-9_./ -]*$")

DEFAULT_RULES: dict[str, list[str]] = {
    "absensi": ["attendance", "timesheet"],
    "kerjaan": ["invoice", "contract", "proposal", "meeting", "report"],
    "ai_declarations": ["ai_usage", "declaration"],
    "kuliah_forensic": ["forensic"],
    "kuliah": ["lecture", "assignment", "practicum", "exam", "quiz", "syllabus"],
}


def validate_home_path(raw: str, base_home: Path | None = None) -> Path:
    """Resolve user path and ensure it stays inside the user's home directory."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("Path cannot be empty")
    home = (base_home or Path.home()).resolve()
    if base_home is not None and (raw == "~" or raw.startswith("~/")):
        expanded = home if raw == "~" else home / raw[2:]
    else:
        expanded = Path(raw).expanduser()
        if not expanded.is_absolute():
            expanded = home / expanded
    resolved = expanded.resolve()
    if resolved != home and home not in resolved.parents:
        raise ValueError(f"Path must be inside home directory: {raw}")
    return resolved


def validate_remote(raw: str) -> str:
    """Validate an rclone remote:path string and reject CLI flag injection."""
    if not isinstance(raw, str) or raw.startswith("-") or not REMOTE_RE.match(raw):
        raise ValueError(f"Invalid rclone remote: {raw!r}")
    return raw


@dataclass
class Settings:
    watcher_enabled: bool = True
    allow_auto_create_subfolders: bool = False
    confidence_threshold: float = 0.80
    debounce_sec: float = 2.0
    stability_checks: int = 2
    stability_interval_sec: float = 1.5
    min_age_sec: float = 3.0
    watched_dirs: list[str] = field(default_factory=lambda: ["~/Downloads", "~/Desktop"])
    kerjaan_dir: str = "~/Documents/Kerjaan"
    absensi_dir: str = "~/Documents/Kerjaan/ABSENSI BULANAN"
    kuliah_dir: str = "~/Documents/Kuliah"
    ai_declarations_dir: str = "~/Documents/Kuliah/AI Declarations"
    screenshots_dir: str = "~/Pictures/Screenshots"
    images_dir: str = "~/Pictures/Images"
    videos_dir: str = "~/Movies"
    installers_dir: str = "~/Downloads/Installers"
    archives_dir: str = "~/Documents/Archives"
    code_dir: str = "~/Documents/Code"
    other_dir: str = "~/Documents/Other"
    music_flac_dir: str = "~/Music/FLAC"
    music_dir: str = "~/Music"
    drive_sync_enabled: bool = False
    rclone_remote: str = "gdrive:Kerjaan"
    port: int = 47821
    rules: dict[str, list[str]] = field(
        default_factory=lambda: {k: list(v) for k, v in DEFAULT_RULES.items()}
    )

    def resolve_dir(self, attr: str, base_home: Path | None = None) -> Path:
        return validate_home_path(getattr(self, attr), base_home=base_home)

    def resolve_watched(self, base_home: Path | None = None) -> list[Path]:
        return [validate_home_path(d, base_home=base_home) for d in self.watched_dirs]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _clamp_num(val: Any, name: str, lo: float, hi: float, is_int: bool = False) -> Any:
    try:
        num = int(val) if is_int else float(val)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not (lo <= num <= hi):
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return num


def validate_settings(raw: dict[str, Any], base_home: Path | None = None) -> Settings:
    """Validate and normalize a raw settings dictionary."""
    base = Settings()
    if "watcher_enabled" in raw:
        base.watcher_enabled = bool(raw["watcher_enabled"])
    if "allow_auto_create_subfolders" in raw:
        base.allow_auto_create_subfolders = bool(raw["allow_auto_create_subfolders"])
    if "confidence_threshold" in raw:
        base.confidence_threshold = _clamp_num(raw["confidence_threshold"], "confidence_threshold", 0.50, 0.99)
    if "debounce_sec" in raw:
        base.debounce_sec = _clamp_num(raw["debounce_sec"], "debounce_sec", 0.5, 60.0)
    if "stability_checks" in raw:
        base.stability_checks = _clamp_num(raw["stability_checks"], "stability_checks", 2, 10, is_int=True)
    if "stability_interval_sec" in raw:
        base.stability_interval_sec = _clamp_num(raw["stability_interval_sec"], "stability_interval_sec", 0.2, 10.0)
    if "min_age_sec" in raw:
        base.min_age_sec = _clamp_num(raw["min_age_sec"], "min_age_sec", 0.0, 3600.0)
    if "port" in raw:
        base.port = _clamp_num(raw["port"], "port", 1024, 65535, is_int=True)
    if "drive_sync_enabled" in raw:
        base.drive_sync_enabled = bool(raw["drive_sync_enabled"])
    if "rclone_remote" in raw:
        base.rclone_remote = validate_remote(raw["rclone_remote"])

    if "watched_dirs" in raw:
        w = raw["watched_dirs"]
        if not isinstance(w, list) or not w:
            raise ValueError("watched_dirs must be a non-empty list")
        for item in w:
            validate_home_path(item, base_home=base_home)
        base.watched_dirs = [str(x) for x in w]

    dir_fields = (
        "kerjaan_dir", "absensi_dir", "kuliah_dir", "ai_declarations_dir",
        "screenshots_dir", "images_dir", "videos_dir", "installers_dir",
        "archives_dir", "code_dir", "other_dir", "music_flac_dir", "music_dir",
    )
    for key in dir_fields:
        if key in raw:
            validate_home_path(raw[key], base_home=base_home)
            setattr(base, key, str(raw[key]))

    if "rules" in raw:
        rules_in = raw["rules"]
        if not isinstance(rules_in, dict):
            raise ValueError("rules must be an object")
        merged = {k: list(v) for k, v in DEFAULT_RULES.items()}
        for k, vals in rules_in.items():
            if k not in merged:
                raise ValueError(f"Unknown rule group: {k}")
            if not isinstance(vals, list):
                raise ValueError(f"Rule group {k} must be a list")
            merged[k] = [str(x).strip().lower() for x in vals if str(x).strip()]
        base.rules = merged

    return base


def load_settings(path: Path = CONFIG_PATH, base_home: Path | None = None) -> Settings:
    if not path.exists():
        return Settings()
    data = json.loads(path.read_text(encoding="utf-8"))
    return validate_settings(data, base_home=base_home)


def save_settings(settings: Settings, path: Path = CONFIG_PATH, base_home: Path | None = None) -> Settings:
    validated = validate_settings(settings.to_dict(), base_home=base_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(validated.to_dict(), indent=2), encoding="utf-8")
    return validated


def get_or_create_token(path: Path = TOKEN_PATH) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        tok = path.read_text(encoding="utf-8").strip()
        if len(tok) >= 32:
            os.chmod(path, 0o600)
            return tok
    tok = secrets.token_hex(32)
    path.write_text(tok, encoding="utf-8")
    os.chmod(path, 0o600)
    return tok
