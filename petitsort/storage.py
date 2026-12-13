"""Storage overview, installed app catalog, deep ~/Library leftover scanner, and safe Trash uninstall."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import time
from typing import Any

from petitsort.config import DATA_DIR, Settings
from petitsort.guard import SafetyGuard

LIBRARY_LEFTOVER_DIRS = (
    "Application Support",
    "Caches",
    "Preferences",
    "Saved Application State",
    "Containers",
    "Logs",
    "HTTPStorages",
    "WebKit",
    "LaunchAgents",
)

PROTECTED_BUNDLE_PREFIXES = ("com.apple.",)
PROTECTED_BUNDLE_IDS = frozenset({"com.bree.petitsort.app"})
PROTECTED_APP_NAMES = frozenset({"Safari.app", "Petit Sort.app"})
GENERIC_NAMES = frozenset({
    "app", "helper", "client", "server", "music", "notes", "mail",
    "test", "tools", "data", "files", "sync", "cloud", "stats",
})


def find_rust_scanner() -> str | None:
    """Locate compiled Rust parallel scanner binary (`petitsort-scan`)."""
    bin_name = "petitsort-scan.exe" if os.name == "nt" else "petitsort-scan"
    candidates = [
        Path(sys.executable).resolve().parent / bin_name,
        Path(__file__).resolve().parent.parent / "rust_scanner" / "target" / "release" / bin_name,
        Path.home() / ".local" / "bin" / bin_name,
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return shutil.which(bin_name)


def _py_walk_bytes(root: Path) -> int:
    total = 0
    stack = [root]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def _batch_du_bytes(paths: list[Path]) -> dict[str, int]:
    """Measure directory/file disk usage using Rust scanner when available, falling back to du/scandir."""
    existing = [p for p in paths if p.exists()]
    if not existing:
        return {}
    sizes: dict[str, int] = {}
    scanner = find_rust_scanner()
    if scanner:
        try:
            proc = subprocess.run(
                [scanner, *(str(p) for p in existing)],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=45.0,
                shell=False,
            )
            for line in (proc.stdout or "").splitlines():
                parts = line.split("\t", 1)
                if len(parts) == 2 and parts[0].strip().isdigit():
                    sizes[parts[1].strip()] = int(parts[0].strip())
        except (OSError, subprocess.SubprocessError):
            pass

    if not sizes and os.name != "nt":
        try:
            proc = subprocess.run(
                ["du", "-sk", *(str(p) for p in existing)],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=15.0,
                shell=False,
            )
            for line in (proc.stdout or "").splitlines():
                parts = line.split("\t", 1)
                if len(parts) == 2 and parts[0].strip().isdigit():
                    kb = int(parts[0].strip())
                    sizes[parts[1].strip()] = kb * 1024
        except (OSError, subprocess.SubprocessError):
            pass

    for p in existing:
        key = str(p)
        if key not in sizes:
            try:
                if p.is_file():
                    sizes[key] = p.stat().st_size
                elif p.is_dir() and not scanner:
                    sizes[key] = _py_walk_bytes(p)
                else:
                    sizes[key] = 0
            except OSError:
                sizes[key] = 0
    return sizes


def _default_app_dirs(base_home: Path | None = None) -> list[Path]:
    home = base_home or Path.home()
    return [Path("/Applications"), home / "Applications"]


def _read_app_meta(app_path: Path) -> dict[str, Any]:
    plist_path = app_path / "Contents" / "Info.plist"
    name = app_path.stem
    bundle_id = ""
    version = ""
    if plist_path.is_file():
        try:
            with plist_path.open("rb") as fh:
                info = plistlib.load(fh)
            name = str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or name)
            bundle_id = str(info.get("CFBundleIdentifier") or "")
            version = str(info.get("CFBundleShortVersionString") or info.get("CFBundleVersion") or "")
        except Exception:
            pass

    protected = (
        app_path.name in PROTECTED_APP_NAMES
        or bundle_id in PROTECTED_BUNDLE_IDS
        or any(bundle_id.startswith(pref) for pref in PROTECTED_BUNDLE_PREFIXES)
    )
    can_trash = False
    if not protected:
        try:
            st = app_path.stat()
            parent_w = os.access(app_path.parent, os.W_OK)
            uid_fn = getattr(os, "getuid", None)
            owner_ok = (st.st_uid == uid_fn()) if uid_fn is not None else os.access(app_path, os.W_OK)
            can_trash = bool(parent_w and (owner_ok or os.access(app_path, os.W_OK)))
        except OSError:
            can_trash = False

    return {
        "name": name,
        "app_name": app_path.name,
        "path": str(app_path),
        "bundle_id": bundle_id,
        "version": version,
        "protected": protected,
        "can_trash": can_trash,
        "requires_admin": (not can_trash) and (not protected),
    }


STORAGE_CACHE_PATH = DATA_DIR / "storage_cache.json"
STORAGE_CACHE_TTL_SEC = 24 * 3600


def _read_storage_cache(section: str) -> Any | None:
    try:
        if not STORAGE_CACHE_PATH.is_file():
            return None
        payload = json.loads(STORAGE_CACHE_PATH.read_text(encoding="utf-8"))
        entry = payload.get(section)
        if not isinstance(entry, dict):
            return None
        if (time.time() - float(entry.get("cached_at", 0))) > STORAGE_CACHE_TTL_SEC:
            return None
        return entry.get("data")
    except (OSError, ValueError, TypeError):
        return None


def _write_storage_cache(section: str, data: Any) -> None:
    try:
        STORAGE_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {}
        if STORAGE_CACHE_PATH.is_file():
            try:
                loaded = json.loads(STORAGE_CACHE_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    payload = loaded
            except (OSError, ValueError):
                payload = {}
        payload[section] = {"cached_at": time.time(), "data": data}
        STORAGE_CACHE_PATH.write_text(json.dumps(payload), encoding="utf-8")
    except OSError:
        pass


def invalidate_storage_cache() -> None:
    try:
        if STORAGE_CACHE_PATH.is_file():
            STORAGE_CACHE_PATH.unlink()
    except OSError:
        pass


def get_storage_overview(
    settings: Settings, base_home: Path | None = None, force_refresh: bool = False
) -> dict[str, Any]:
    use_cache = base_home is None
    if use_cache and not force_refresh:
        cached = _read_storage_cache("overview")
        if isinstance(cached, dict) and "disk" in cached and "folders" in cached:
            return cached

    home = (base_home or Path.home()).resolve()
    disk_target = str(home if base_home else (Path(home.anchor) if home.anchor else Path("/")))
    usage = shutil.disk_usage(disk_target)
    used_pct = round((usage.used / usage.total) * 100, 1) if usage.total else 0.0

    user_targets = [
        ("Downloads", home / "Downloads"),
        ("Kerjaan", settings.resolve_dir("kerjaan_dir", base_home)),
        ("Kuliah", settings.resolve_dir("kuliah_dir", base_home)),
        ("Installers", settings.resolve_dir("installers_dir", base_home)),
        ("Screenshots", settings.resolve_dir("screenshots_dir", base_home)),
    ]
    caches_path = home / "Library" / "Caches"
    # Measure Caches separately so slow/restricted cache entries cannot zero out user folders.
    sizes = _batch_du_bytes([p for _, p in user_targets])
    sizes.update(_batch_du_bytes([caches_path]))
    targets = [*user_targets, ("User Caches", caches_path)]
    folders = [
        {
            "label": label,
            "path": str(p),
            "size_bytes": sizes.get(str(p), 0),
            "exists": p.exists(),
        }
        for label, p in targets
    ]
    result = {
        "disk": {
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "used_pct": used_pct,
        },
        "folders": folders,
    }
    if use_cache:
        _write_storage_cache("overview", result)
    return result


def list_installed_apps(
    app_dirs: list[Path] | None = None,
    base_home: Path | None = None,
    force_refresh: bool = False,
) -> list[dict[str, Any]]:
    use_cache = app_dirs is None and base_home is None
    if use_cache and not force_refresh:
        cached = _read_storage_cache("apps")
        if isinstance(cached, list):
            return cached

    dirs = app_dirs if app_dirs is not None else _default_app_dirs(base_home)
    app_paths: list[Path] = []
    for d in dirs:
        if not d.exists() or not d.is_dir():
            continue
        for entry in sorted(d.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_dir() and not entry.is_symlink() and entry.suffix.lower() == ".app":
                app_paths.append(entry)

    sizes = _batch_du_bytes(app_paths)
    apps: list[dict[str, Any]] = []
    for p in app_paths:
        meta = _read_app_meta(p)
        meta["size_bytes"] = sizes.get(str(p), 0)
        apps.append(meta)

    apps.sort(key=lambda a: a["size_bytes"], reverse=True)
    if use_cache:
        _write_storage_cache("apps", apps)
    return apps


def _validate_app_path(app_path: Path, allowed_dirs: list[Path]) -> Path:
    resolved = app_path.resolve()
    if resolved.suffix.lower() != ".app" or not resolved.is_dir() or resolved.is_symlink():
        raise ValueError(f"Invalid app bundle path: {app_path}")
    for d in allowed_dirs:
        if d.exists() and resolved.parent == d.resolve():
            return resolved
    raise ValueError(f"App must reside directly in allowed Applications folder: {app_path}")


def _is_running_app(app_path: Path) -> bool:
    try:
        proc = subprocess.run(
            ["pgrep", "-f", str(app_path)],
            capture_output=True,
            text=True,
            timeout=3.0,
            shell=False,
        )
        return proc.returncode == 0 and bool((proc.stdout or "").strip())
    except (OSError, subprocess.SubprocessError):
        return False


def _matches_leftover(entry_name: str, bundle_id: str, names: set[str]) -> bool:
    low = entry_name.lower()
    if low.startswith("com.apple.") or low.startswith("group.com.apple."):
        return False
    bid = bundle_id.lower().strip()
    if len(bid) >= 5 and (
        low == bid
        or low.startswith(bid + ".")
        or low.startswith(bid + "-")
        or low == f"group.{bid}"
    ):
        return True
    for n in names:
        nl = n.lower().strip()
        if len(nl) < 4 or nl in GENERIC_NAMES:
            continue
        if low in {nl, f"{nl}.plist", f"{nl}.savedstate", f"{nl}.log", f"{nl}.binarycookies"}:
            return True
    return False


def _kind_for_location(loc: str) -> str:
    if loc in {"Caches", "Saved Application State", "Logs", "HTTPStorages", "WebKit"}:
        return "Cache/Temp"
    if loc in {"Preferences", "LaunchAgents"}:
        return "Prefs/Agent"
    return "User Data"


def inspect_app_leftovers(
    app_path: Path,
    app_dirs: list[Path] | None = None,
    library_root: Path | None = None,
    base_home: Path | None = None,
) -> dict[str, Any]:
    dirs = app_dirs if app_dirs is not None else _default_app_dirs(base_home)
    resolved_app = _validate_app_path(app_path, dirs)
    meta = _read_app_meta(resolved_app)
    running = _is_running_app(resolved_app)

    lib_root = (library_root or ((base_home or Path.home()) / "Library")).resolve()
    names = {meta["name"], resolved_app.stem}

    found: list[tuple[Path, str]] = []
    for loc in LIBRARY_LEFTOVER_DIRS:
        folder = lib_root / loc
        if not folder.exists() or not folder.is_dir():
            continue
        try:
            for entry in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
                if entry.name.startswith(".") or entry.is_symlink():
                    continue
                if _matches_leftover(entry.name, meta["bundle_id"], names):
                    found.append((entry, loc))
        except OSError:
            continue

    all_paths = [resolved_app] + [p for p, _ in found]
    sizes = _batch_du_bytes(all_paths)
    meta["size_bytes"] = sizes.get(str(resolved_app), 0)

    items: list[dict[str, Any]] = [
        {
            "path": str(resolved_app),
            "name": resolved_app.name,
            "kind": "App Bundle",
            "location": str(resolved_app.parent),
            "size_bytes": meta["size_bytes"],
            "can_trash": meta["can_trash"] and (not running),
            "default_checked": meta["can_trash"] and (not running),
        }
    ]

    for p, loc in found:
        kind = _kind_for_location(loc)
        can_t = (not meta["protected"]) and os.access(p.parent, os.W_OK)
        items.append({
            "path": str(p),
            "name": p.name,
            "kind": kind,
            "location": f"~/Library/{loc}",
            "size_bytes": sizes.get(str(p), 0),
            "can_trash": can_t,
            "default_checked": can_t and kind != "User Data",
        })

    total_reclaim = sum(it["size_bytes"] for it in items if it["can_trash"])
    return {
        "ok": True,
        "app": meta,
        "is_running": running,
        "items": items,
        "total_reclaim_bytes": total_reclaim,
    }


def clean_uninstall(
    app_path: Path,
    selected_paths: list[str],
    app_dirs: list[Path] | None = None,
    library_root: Path | None = None,
    base_home: Path | None = None,
) -> dict[str, Any]:
    """Server-verified clean uninstall: only trashes allowlisted items from inspect_app_leftovers."""
    if not isinstance(selected_paths, list) or not selected_paths:
        raise ValueError("Select at least one item to move to Trash")

    inspection = inspect_app_leftovers(
        app_path, app_dirs=app_dirs, library_root=library_root, base_home=base_home
    )
    app_meta = inspection["app"]
    if app_meta["protected"]:
        raise ValueError(f"Protected app cannot be uninstalled: {app_meta['app_name']}")

    allowed = {it["path"]: it for it in inspection["items"]}
    trashed: list[dict[str, Any]] = []
    errors: list[str] = []
    reclaimed = 0

    for raw_p in selected_paths:
        norm = str(Path(raw_p).resolve())
        if norm not in allowed:
            raise ValueError(f"Path not in verified leftover allowlist: {raw_p}")
        item = allowed[norm]
        if item["kind"] == "App Bundle" and inspection["is_running"]:
            errors.append(f"{app_meta['name']} is currently running; quit it before trashing the app bundle.")
            continue
        if not item["can_trash"]:
            errors.append(f"Permission required to trash {item['name']} (owned by root/system).")
            continue
        if SafetyGuard.trash_path(Path(norm)):
            trashed.append({"path": norm, "name": item["name"], "size_bytes": item["size_bytes"]})
            reclaimed += int(item["size_bytes"])
        else:
            errors.append(f"Failed to move {item['name']} to Trash.")

    if trashed and app_dirs is None and base_home is None:
        invalidate_storage_cache()

    return {
        "ok": len(trashed) > 0 and not errors,
        "trashed": trashed,
        "reclaimed_bytes": reclaimed,
        "errors": errors,
        "error": "; ".join(errors) if errors else "",
    }


def _find_icns_path(app_path: Path) -> Path | None:
    resources = app_path / "Contents" / "Resources"
    if not resources.is_dir():
        return None
    plist_path = app_path / "Contents" / "Info.plist"
    if plist_path.is_file():
        try:
            with plist_path.open("rb") as fh:
                data = plistlib.load(fh)
            for key in ("CFBundleIconFile", "CFBundleIconName"):
                val = data.get(key)
                if isinstance(val, str) and val.strip():
                    name = val.strip()
                    cand = resources / (name if name.lower().endswith(".icns") else f"{name}.icns")
                    if cand.is_file():
                        return cand
        except Exception:
            pass
    for item in sorted(resources.glob("*.icns")):
        if item.is_file():
            return item
    return None


def get_app_icon_png(
    app_path: Path,
    app_dirs: list[Path] | None = None,
    base_home: Path | None = None,
    cache_dir: Path | None = None,
) -> bytes | None:
    """Extract and cache a 64x64 PNG icon for an installed .app bundle using sips."""
    dirs = app_dirs if app_dirs is not None else _default_app_dirs(base_home)
    resolved = _validate_app_path(app_path, dirs)
    icns = _find_icns_path(resolved)
    if not icns:
        return None
    try:
        mtime_ns = icns.stat().st_mtime_ns
    except OSError:
        return None

    cdir = cache_dir or (DATA_DIR / "icon_cache")
    cdir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(f"{resolved}:{mtime_ns}".encode("utf-8")).hexdigest()[:16]
    png_path = cdir / f"{digest}.png"
    if png_path.is_file():
        try:
            return png_path.read_bytes()
        except OSError:
            pass

    if shutil.which("sips") is None:
        return None
    try:
        proc = subprocess.run(
            ["sips", "-s", "format", "png", "-z", "64", "64", str(icns), "--out", str(png_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5.0,
            shell=False,
        )
        if proc.returncode == 0 and png_path.is_file():
            return png_path.read_bytes()
    except (OSError, subprocess.SubprocessError):
        pass
    return None
