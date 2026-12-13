# Building Petit Sort

This guide covers setting up a local development environment, running tests, building macOS `.app` bundles, and triggering automated GitHub Releases.

## Prerequisites

- macOS 13.0 or later with Xcode Command Line Tools (`xcode-select --install` for `swift`, `swiftc`, `iconutil`, and `codesign`), or Windows 10/11 / Linux x86_64
- Python 3.12
- Rust and Cargo (`rustc` 1.75+ / `cargo`) for the parallel directory size scanner (`rust_scanner/`)

## Clone and install dependencies

```bash
git clone https://github.com/LortBree/petit-sort.git
cd petit-sort
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Run the test suite

```bash
PYTHONPATH=. .venv/bin/pytest -v
```

All 9 tests in `tests/` exercise the file safety guard, 2-level classifier, queue and undo flows, HTTP API auth, and clean uninstaller leftover scanner using temporary directories.

## Run from source

Start the backend server and FSEvents watcher directly from the virtual environment:

```bash
PYTHONPATH=. .venv/bin/python -m petitsort serve
```

Or use the control script to manage the detached background daemon and CLI subcommands (`start`, `stop`, `restart`, `status`, `train`, `run`, `dry-run`, `undo`, `sync`, `setup-drive`, `app`):

```bash
scripts/petitsort-ctl start
scripts/petitsort-ctl status
```

## Build the Rust disk scanner

Compile the standalone Rust directory size scanner before running Storage rescans or packaging:

```bash
cargo build --release --manifest-path rust_scanner/Cargo.toml
```

This produces `rust_scanner/target/release/petitsort-scan` (or `petitsort-scan.exe` on Windows), which `petitsort/storage.py` picks up automatically.

## Build the development app (macOS)

The default build script compiles the Swift `WKWebView` launcher and Rust scanner, generates `AppIcon.icns`, writes `PetitSortProjectDir` into `Info.plist` so the app uses your `.venv` Python environment, ad-hoc signs `/Applications/Petit Sort.app`, and verifies the signature:

```bash
bash scripts/build-app.sh
```

You can also install symlinks (`petitsort-ctl` and `petitsort`) into `~/.local/bin` and write the optional `launchd` plist with:

```bash
bash scripts/install-launchd.sh
```

Note that on macOS Ventura and later, launching Python via `launchd` may lack TCC permissions for `~/Downloads` and `~/Documents`; `scripts/petitsort-ctl start` detaches from your Terminal session cleanly, and opening `/Applications/Petit Sort.app` attributes permissions to the signed app bundle.

## Build a standalone bundle

To produce a self-contained `Petit Sort.app` that does not require a local Python virtual environment on the target Mac, install PyInstaller and pass `--bundle-server` and `--out`:

```bash
.venv/bin/pip install pyinstaller
bash scripts/build-app.sh --bundle-server --out dist
```

This freezes `petitsort/__main__.py` together with `petitsort/static`, `scikit-learn`, `python-docx`, and `watchdog.observers.fsevents` into `dist/Petit Sort.app/Contents/Resources/server/petitsort-server`, ad-hoc signs each embedded binary, and deep-signs the app bundle.

Smoke test the bundled server and package the `.app` with `ditto` (preserving symlinks and permissions):

```bash
"dist/Petit Sort.app/Contents/Resources/server/petitsort-server" serve --port 47898 &
curl -fsS http://127.0.0.1:47898/api/health
kill %1
ditto -c -k --keepParent "dist/Petit Sort.app" "Petit-Sort-1.0.0-macOS-$(uname -m).zip"
```

## Publishing a release

Pushing a version tag matching `v*` triggers [release.yml](.github/workflows/release.yml):

```bash
git tag v1.0.0
git push origin v1.0.0
```

GitHub Actions builds and smoke-tests four bundles across `macos-15` (`arm64`), `macos-15-intel` (`x86_64`), `windows-latest` (`x86_64`), and `ubuntu-latest` (`x86_64`), then creates a GitHub Release with all archives attached. You can also trigger builds manually via `workflow_dispatch` to download test artifacts before tagging.

## Project layout

| Path | Purpose |
|---|---|
| `petitsort/` | Python package: classifier, organizer, guard, storage, SQLite DB, sync, watcher, HTTP server, CLI |
| `petitsort/static/` | HTML, CSS, and JS for the 2-pane UI served by `127.0.0.1` |
| `rust_scanner/` | Zero-dependency Rust parallel disk usage CLI (`petitsort-scan`) |
| `macos_app/` | Swift `WKWebView` launcher (`main.swift`) and CoreGraphics icon generator (`make_icon.swift`) |
| `scripts/` | `build-app.sh`, `petitsort-ctl`, and `install-launchd.sh` |
| `tests/` | `pytest` unit and HTTP API integration tests |
| `docs/screenshots/` | Sanitized demo screenshots used in `README.md` |
| `.github/workflows/` | Multi-platform build and release workflow (macOS, Windows, Linux) |

## Regenerating the app icon

The icon is drawn procedurally by `macos_app/make_icon.swift` using CoreGraphics. To test icon output directly as an `.iconset`:

```bash
mkdir -p /tmp/petitsort-icon/AppIcon.iconset
swift macos_app/make_icon.swift /tmp/petitsort-icon/AppIcon.iconset
iconutil -c icns /tmp/petitsort-icon/AppIcon.iconset -o /tmp/petitsort-icon/AppIcon.icns
```

Run `bash scripts/build-app.sh` afterward to rebuild `/Applications/Petit Sort.app` with the updated icon.
