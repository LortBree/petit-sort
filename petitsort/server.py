"""Loopback HTTP API and Petit Planet dashboard server for Petit Sort."""

from __future__ import annotations

from dataclasses import dataclass
import hmac
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from typing import Any
from urllib.parse import parse_qs, urlparse

from petitsort.classifier import HybridClassifier
from petitsort.config import (
    CONFIG_PATH,
    DB_PATH,
    MODEL_PATH,
    TOKEN_PATH,
    Settings,
    get_or_create_token,
    load_settings,
    save_settings,
    validate_settings,
)
from petitsort.db import HistoryRepo
from petitsort.organizer import Organizer
from petitsort.storage import (
    clean_uninstall,
    get_app_icon_png,
    get_storage_overview,
    inspect_app_leftovers,
    list_installed_apps,
)
from petitsort.sync import get_drive_status, sync_kerjaan
from petitsort.watcher import WatcherService

STATIC_DIR = Path(__file__).parent / "static"


@dataclass
class AppContext:
    token: str
    config_path: Path = CONFIG_PATH
    db_path: Path = DB_PATH
    model_path: Path = MODEL_PATH
    base_home: Path | None = None
    app_dirs: list[Path] | None = None
    library_root: Path | None = None

    def __post_init__(self) -> None:
        self.lock = threading.Lock()
        self.settings: Settings = load_settings(self.config_path, base_home=self.base_home)
        self.repo = HistoryRepo(self.db_path)
        self.classifier = HybridClassifier(self.model_path)
        self.watcher = WatcherService(self.make_organizer, self.get_settings)

    def get_settings(self) -> Settings:
        with self.lock:
            return self.settings

    def update_settings(self, new_settings: Settings) -> Settings:
        with self.lock:
            saved = save_settings(new_settings, self.config_path, base_home=self.base_home)
            self.settings = saved
            return saved

    def make_organizer(self) -> Organizer:
        return Organizer(
            settings=self.get_settings(),
            repo=self.repo,
            classifier=self.classifier,
            base_home=self.base_home,
        )


def _is_loopback_host(host: str | None) -> bool:
    if not host:
        return True
    hostname = host.split(":", 1)[0].strip().lower()
    return hostname in {"127.0.0.1", "localhost"}


def _is_loopback_origin(origin: str | None) -> bool:
    if not origin:
        return True
    parsed = urlparse(origin)
    return parsed.scheme == "http" and (parsed.hostname or "").lower() in {"127.0.0.1", "localhost"}


def make_handler(ctx: AppContext) -> type[BaseHTTPRequestHandler]:
    class PetitSortHandler(BaseHTTPRequestHandler):
        server_version = "PetitSort/1.0"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: Any) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_asset(self, content: bytes, ctype: str, extra_headers: dict[str, str] | None = None) -> None:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'",
            )
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(content)

        def _check_origin(self) -> bool:
            if not _is_loopback_host(self.headers.get("Host")):
                self._send_json(403, {"ok": False, "error": "forbidden_host"})
                return False
            if not _is_loopback_origin(self.headers.get("Origin")):
                self._send_json(403, {"ok": False, "error": "forbidden_origin"})
                return False
            return True

        def _check_api_token(self) -> bool:
            tok = self.headers.get("X-PetitSort-Token", "")
            if tok and hmac.compare_digest(tok, ctx.token):
                return True
            self._send_json(401, {"ok": False, "error": "unauthorized"})
            return False

        def _check_api_token_or_cookie(self) -> bool:
            tok = self.headers.get("X-PetitSort-Token", "")
            if tok and hmac.compare_digest(tok, ctx.token):
                return True
            if "Cookie" in self.headers:
                c = SimpleCookie()
                c.load(self.headers["Cookie"])
                if "petitsort_token" in c and hmac.compare_digest(c["petitsort_token"].value, ctx.token):
                    return True
            self._send_json(401, {"ok": False, "error": "unauthorized"})
            return False

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return {}
            if length > 262_144:
                raise ValueError("Payload too large")
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            return data

        def do_GET(self) -> None:
            if not self._check_origin():
                return
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/health":
                self._send_json(200, {"ok": True})
                return

            if path == "/":
                qs = parse_qs(parsed.query)
                q_tok = (qs.get("token") or [""])[0]
                cookie_tok = ""
                if "Cookie" in self.headers:
                    c = SimpleCookie()
                    c.load(self.headers["Cookie"])
                    if "petitsort_token" in c:
                        cookie_tok = c["petitsort_token"].value

                active_tok = ""
                if q_tok and hmac.compare_digest(q_tok, ctx.token):
                    active_tok = q_tok
                elif cookie_tok and hmac.compare_digest(cookie_tok, ctx.token):
                    active_tok = cookie_tok

                if not active_tok:
                    self.send_response(401)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b"Unauthorized: open via Petit Sort.app or include ?token=")
                    return

                html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
                html = html.replace("__PETITSORT_TOKEN__", active_tok)
                headers = {"Set-Cookie": f"petitsort_token={active_tok}; HttpOnly; SameSite=Strict; Path=/"}
                self._send_asset(html.encode("utf-8"), "text/html; charset=utf-8", extra_headers=headers)
                return

            if path == "/style.css":
                self._send_asset((STATIC_DIR / "style.css").read_bytes(), "text/css; charset=utf-8")
                return

            if path == "/app.js":
                self._send_asset((STATIC_DIR / "app.js").read_bytes(), "application/javascript; charset=utf-8")
                return

            if path == "/api/storage/app-icon":
                if not self._check_api_token_or_cookie():
                    return
                qs = parse_qs(parsed.query)
                app_raw = (qs.get("app_path") or [""])[0]
                if not app_raw:
                    self._send_json(400, {"ok": False, "error": "app_path is required"})
                    return
                try:
                    png = get_app_icon_png(Path(app_raw), app_dirs=ctx.app_dirs, base_home=ctx.base_home)
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                    return
                if not png:
                    self._send_json(404, {"ok": False, "error": "icon_not_found"})
                    return
                self._send_asset(png, "image/png", extra_headers={"Cache-Control": "public, max-age=86400"})
                return

            if not self._check_api_token():
                return

            if path == "/api/status":
                settings = ctx.get_settings()
                self._send_json(200, {
                    "ok": True,
                    "watcher_enabled": settings.watcher_enabled,
                    "watcher_running": ctx.watcher.is_running,
                    "allow_auto_create_subfolders": settings.allow_auto_create_subfolders,
                    "model": ctx.classifier.model_info(),
                    "drive": get_drive_status(settings),
                    "drive_sync_enabled": settings.drive_sync_enabled,
                })
                return

            if path == "/api/history":
                self._send_json(200, {"ok": True, "moves": ctx.repo.list_moves(limit=60)})
                return

            if path == "/api/queue":
                q = ctx.make_organizer().get_queue()
                self._send_json(200, {"ok": True, **q})
                return

            if path == "/api/settings":
                self._send_json(200, {"ok": True, "settings": ctx.get_settings().to_dict()})
                return

            if path == "/api/storage/overview":
                qs = parse_qs(parsed.query)
                fresh = (qs.get("fresh") or ["0"])[0] == "1"
                ov = get_storage_overview(
                    ctx.get_settings(), base_home=ctx.base_home, force_refresh=fresh
                )
                self._send_json(200, {"ok": True, **ov})
                return

            if path == "/api/storage/apps":
                qs = parse_qs(parsed.query)
                fresh = (qs.get("fresh") or ["0"])[0] == "1"
                apps = list_installed_apps(
                    app_dirs=ctx.app_dirs, base_home=ctx.base_home, force_refresh=fresh
                )
                self._send_json(200, {"ok": True, "apps": apps})
                return

            if path == "/api/storage/inspect":
                qs = parse_qs(parsed.query)
                app_raw = (qs.get("app_path") or [""])[0]
                if not app_raw:
                    self._send_json(400, {"ok": False, "error": "app_path is required"})
                    return
                try:
                    res = inspect_app_leftovers(
                        Path(app_raw),
                        app_dirs=ctx.app_dirs,
                        library_root=ctx.library_root,
                        base_home=ctx.base_home,
                    )
                    self._send_json(200, res)
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                return

            self._send_json(404, {"ok": False, "error": "not_found"})

        def do_PUT(self) -> None:
            if not self._check_origin() or not self._check_api_token():
                return
            if urlparse(self.path).path != "/api/settings":
                self._send_json(404, {"ok": False, "error": "not_found"})
                return
            try:
                body = self._read_json_body()
                old_watched = ctx.get_settings().watched_dirs
                current = ctx.get_settings().to_dict()
                current.update(body)
                validated = validate_settings(current, base_home=ctx.base_home)
                saved = ctx.update_settings(validated)
                if saved.watcher_enabled:
                    if not ctx.watcher.is_running:
                        ctx.watcher.start()
                    elif saved.watched_dirs != old_watched:
                        ctx.watcher.stop()
                        ctx.watcher.start()
                elif ctx.watcher.is_running:
                    ctx.watcher.stop()
                self._send_json(200, {"ok": True, "settings": saved.to_dict()})
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})

        def do_POST(self) -> None:
            if not self._check_origin() or not self._check_api_token():
                return
            path = urlparse(self.path).path
            try:
                body = self._read_json_body()
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return

            if path == "/api/watcher/toggle":
                settings = ctx.get_settings()
                target = bool(body["enabled"]) if "enabled" in body else not settings.watcher_enabled
                data = settings.to_dict()
                data["watcher_enabled"] = target
                saved = ctx.update_settings(validate_settings(data, base_home=ctx.base_home))
                if target:
                    ctx.watcher.start()
                else:
                    ctx.watcher.stop()
                self._send_json(200, {
                    "ok": True,
                    "watcher_enabled": saved.watcher_enabled,
                    "watcher_running": ctx.watcher.is_running,
                })
                return

            if path == "/api/run":
                dry_run = bool(body.get("dry_run", False))
                res = ctx.make_organizer().scan_all(dry_run=dry_run, check_stability=True)
                self._send_json(200, {"ok": True, **res})
                return

            if path == "/api/folders":
                try:
                    res = ctx.make_organizer().create_subfolder(
                        str(body.get("parent_kind") or "kuliah"),
                        str(body.get("name") or ""),
                    )
                    self._send_json(200, res)
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                return

            if path == "/api/sort-selected":
                try:
                    res = ctx.make_organizer().sort_selected(body.get("items") or [])
                    self._send_json(200, res)
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                return

            if path == "/api/train":
                try:
                    res = ctx.classifier.train(ctx.get_settings(), base_home=ctx.base_home)
                    self._send_json(200, {"ok": True, **res})
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                return

            if path == "/api/undo":
                tx_id = body.get("tx_id")
                res = ctx.make_organizer().undo(tx_id=int(tx_id) if tx_id is not None else None)
                self._send_json(200 if res["ok"] else 400, res)
                return

            if path == "/api/sync":
                dry_run = bool(body.get("dry_run", False))
                res = sync_kerjaan(ctx.get_settings(), dry_run=dry_run, base_home=ctx.base_home)
                self._send_json(200 if res.get("ok") else 400, res)
                return

            if path == "/api/storage/uninstall":
                try:
                    app_raw = str(body.get("app_path") or "")
                    selected = body.get("selected_paths") or []
                    res = clean_uninstall(
                        Path(app_raw),
                        selected_paths=selected,
                        app_dirs=ctx.app_dirs,
                        library_root=ctx.library_root,
                        base_home=ctx.base_home,
                    )
                    self._send_json(200 if res["ok"] else 400, res)
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                return

            self._send_json(404, {"ok": False, "error": "not_found"})

    return PetitSortHandler


def create_server(
    port: int | None = None,
    config_path: Path = CONFIG_PATH,
    db_path: Path = DB_PATH,
    model_path: Path = MODEL_PATH,
    token_path: Path = TOKEN_PATH,
    base_home: Path | None = None,
    app_dirs: list[Path] | None = None,
    library_root: Path | None = None,
) -> tuple[ThreadingHTTPServer, AppContext]:
    token = get_or_create_token(token_path)
    ctx = AppContext(
        token=token,
        config_path=config_path,
        db_path=db_path,
        model_path=model_path,
        base_home=base_home,
        app_dirs=app_dirs,
        library_root=library_root,
    )
    bind_port = port if port is not None else ctx.get_settings().port
    server = ThreadingHTTPServer(("127.0.0.1", bind_port), make_handler(ctx))
    return server, ctx


def run_server(port: int | None = None) -> None:
    server, ctx = create_server(port=port)
    if ctx.get_settings().watcher_enabled:
        ctx.watcher.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ctx.watcher.stop()
        server.server_close()
