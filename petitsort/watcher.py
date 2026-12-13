"""FSEvents watchdog service with debounced stability checks."""

from __future__ import annotations

from pathlib import Path
import threading
from typing import Callable

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from petitsort.config import Settings
from petitsort.guard import SafetyGuard
from petitsort.organizer import Organizer


class _DebouncedHandler(FileSystemEventHandler):
    def __init__(
        self,
        get_settings: Callable[[], Settings],
        on_ready: Callable[[Path], None],
    ) -> None:
        super().__init__()
        self._get_settings = get_settings
        self._on_ready = on_ready
        self._lock = threading.Lock()
        self._timers: dict[str, threading.Timer] = {}

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(Path(event.src_path))

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(Path(event.src_path))

    def on_moved(self, event: FileSystemEvent) -> None:
        if not event.is_directory and getattr(event, "dest_path", None):
            self._schedule(Path(event.dest_path))

    def _schedule(self, path: Path) -> None:
        ignored, _ = SafetyGuard.is_ignored(path)
        if ignored:
            return
        key = str(path)
        delay = self._get_settings().debounce_sec
        with self._lock:
            old = self._timers.pop(key, None)
            if old is not None:
                old.cancel()
            timer = threading.Timer(delay, self._fire, args=[path])
            timer.daemon = True
            self._timers[key] = timer
            timer.start()

    def _fire(self, path: Path) -> None:
        with self._lock:
            self._timers.pop(str(path), None)
        self._on_ready(path)

    def cancel_all(self) -> None:
        with self._lock:
            for t in self._timers.values():
                t.cancel()
            self._timers.clear()


class WatcherService:
    """Manages the macOS FSEvents observer lifecycle."""

    def __init__(self, organizer_factory: Callable[[], Organizer], get_settings: Callable[[], Settings]) -> None:
        self._organizer_factory = organizer_factory
        self._get_settings = get_settings
        self._lock = threading.Lock()
        self._observer: Observer | None = None
        self._handler: _DebouncedHandler | None = None

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._observer is not None and self._observer.is_alive()

    def _handle_ready(self, path: Path) -> None:
        if not self.is_running:
            return
        org = self._organizer_factory()
        if not org.settings.watcher_enabled:
            return
        org.process_file(path, dry_run=False, check_stability=True, trigger_sync=True)

    def start(self) -> bool:
        with self._lock:
            if self._observer is not None and self._observer.is_alive():
                return True
            settings = self._get_settings()
            handler = _DebouncedHandler(self._get_settings, self._handle_ready)
            observer = Observer()
            scheduled = 0
            for d in settings.resolve_watched():
                if d.exists() and d.is_dir():
                    observer.schedule(handler, str(d), recursive=False)
                    scheduled += 1
            if scheduled == 0:
                return False
            observer.start()
            self._handler = handler
            self._observer = observer
            return True

    def stop(self) -> bool:
        with self._lock:
            if self._handler is not None:
                self._handler.cancel_all()
                self._handler = None
            if self._observer is not None:
                self._observer.stop()
                self._observer.join(timeout=5.0)
                self._observer = None
            return True
