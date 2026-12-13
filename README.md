# Petit Sort

Petit Sort is a cross-platform file organizer, two-level document classifier, and macOS clean app uninstaller with a local web UI and native macOS `WKWebView` app.

![Petit Sort Inbox view](docs/screenshots/inbox-light.png)

## What it does

Petit Sort watches `~/Downloads` and `~/Desktop` using FSEvents (`watchdog`) and evaluates files once they finish writing. You can review every queued file with checkboxes and per-file destination menus before moving anything, or leave Auto-Sort enabled for background routing.

Classification runs in three stages:

1. Keyword and extension rules catch screenshots, installers, audio, images, video, archives, code files, and explicit keyword matches across any extension.
2. Text extraction (`pypdf`, `python-docx`, `openpyxl`, plain text) feeds a two-level TF-IDF logistic regression model trained on your existing `Kerjaan` (work) and `Kuliah` (coursework) folders, routing work files by `YYYY-MM` and coursework into discovered `Kuliah` subfolders.
3. Remaining files route into `~/Documents/Other/YYYY-MM` instead of being dropped.

Every move is recorded in a local SQLite database so you can undo an individual file or the latest batch from the Activity tab. The Storage tab reports disk usage across managed folders, lists installed macOS apps, and scans `~/Library` for leftovers so you can move unwanted items to the macOS Trash. An optional `rclone` integration copies `Kerjaan` files to Google Drive.

## Default destinations

| Category | Default path | Notes |
|---|---|---|
| Kerjaan | `~/Documents/Kerjaan/YYYY-MM` | Date parsed from filename or mtime |
| Absensi | `~/Documents/Kerjaan/ABSENSI BULANAN` | Matched by attendance keywords |
| Kuliah | `~/Documents/Kuliah/<subfolder>` | Uses existing subfolders only by default |
| AI Declarations | `~/Documents/Kuliah/AI Declarations` | Matched by declaration keywords |
| Screenshots | `~/Pictures/Screenshots/YYYY-MM` | Desktop `Screenshot*` and `Screen Recording*` files |
| Images | `~/Pictures/Images/YYYY-MM` | Photos and graphics outside rules |
| Videos | `~/Movies/YYYY-MM` | Video files outside rules |
| Installers | `~/Downloads/Installers` | `.dmg`, `.pkg`, `.iso`, `.exe`, `.msi`, `.appimage` |
| Archives | `~/Documents/Archives/YYYY-MM` | `.zip`, `.rar`, `.7z`, `.tar`, `.gz`, `.tgz` |
| Code | `~/Documents/Code` | Source, config, notebook, and capture files |
| Music | `~/Music` and `~/Music/FLAC` | Lossless `.flac` separated from compressed audio |
| Other | `~/Documents/Other/YYYY-MM` | Fallback for remaining extensions |

## Install from Releases

Download the archive for your platform from the GitHub Releases page:

- macOS Apple Silicon (M1 to M4): `Petit-Sort-<version>-macOS-arm64.zip`
- macOS Intel: `Petit-Sort-<version>-macOS-x86_64.zip`
- Windows (64-bit): `Petit-Sort-<version>-Windows-x86_64.zip`
- Linux (64-bit): `Petit-Sort-<version>-Linux-x86_64.tar.gz`

On macOS, unzip the archive and drag `Petit Sort.app` into `/Applications`. Because release builds are ad-hoc signed rather than notarized with an Apple Developer ID, macOS Gatekeeper blocks the first launch until you clear the quarantine attribute in Terminal or open the app via right-click > Open:

```bash
xattr -dr com.apple.quarantine "/Applications/Petit Sort.app"
open "/Applications/Petit Sort.app"
```

When macOS prompts for Files and Folders access (`~/Downloads`, `~/Desktop`, `~/Documents`), allow access so the local daemon can read queues and move files.

On Windows, extract `Petit-Sort-<version>-Windows-x86_64.zip` and double-click `Petit-Sort.bat` to start the local server and open the dashboard in your default browser.

On Linux, extract `Petit-Sort-<version>-Linux-x86_64.tar.gz` and run `./Petit-Sort/petit-sort.sh` to start the daemon and open the dashboard.

## First run

Open the app or run `petitsort-ctl train` after building to train the two-level TF-IDF classifier from your own `~/Documents/Kerjaan` and `~/Documents/Kuliah` folders (each needs at least two readable documents).

When `Auto-create Kuliah folders` is turned off in Settings (the default), Petit Sort never creates new subfolders inside `~/Documents/Kuliah` during automatic sorting. It routes into the subfolders you already have, or you can create one manually from the Inbox `Folder` drawer.

## Safety details

- Loopback only: the HTTP server binds exclusively to `127.0.0.1:47821` and rejects non-loopback `Host` or `Origin` headers. Every API request requires the token stored at `~/.local/share/petitsort/api.token` (mode `0600`).
- Partial download protection: files ending in `.crdownload`, `.part`, `.download`, `.tmp`, hidden dotfiles, symlinks, and Office lock pairs (`~$*`) are skipped. Settling checks verify file age, stable byte size across samples, and `lsof` open-file locks before sorting.
- Trash instead of permanent delete: the app uninstaller moves selected `.app` bundles and `~/Library` leftovers using macOS `NSFileManager` Trash APIs and refuses to delete `com.apple.*` bundles, Petit Sort itself, or currently running apps without quitting first.

## Google Drive sync

Google Drive sync is optional and off by default. It uses `rclone copy` one way from `~/Documents/Kerjaan` to `gdrive:Kerjaan`, so existing files on Drive are never deleted by local cleanup.

If you have `rclone` installed (the CLI script expects `~/.local/bin/rclone`), configure the remote once in Terminal:

```bash
petitsort-ctl setup-drive
```

Note that `rclone`'s shared public OAuth client (`oauth@rclone.com`) occasionally hits `403: rate_limit_exceeded` on Google login. If that happens, create a free Desktop OAuth client ID in Google Cloud Console with the Google Drive API enabled and pass it directly:

```bash
~/.local/bin/rclone config create gdrive drive client_id "YOUR_CLIENT_ID" client_secret "YOUR_CLIENT_SECRET"
```

Once connected, click `Sync` in the sidebar or enable `Auto-sync Drive` in Settings.

## Data locations

- Configuration: `~/.config/petitsort/settings.json`
- SQLite move history, trained model, API token, and daemon logs: `~/.local/share/petitsort/`

## Building from source

See [BUILD.md](BUILD.md) for prerequisites, running the test suite, building both development and standalone `.app` bundles, and publishing GitHub releases.

## More views

![Petit Sort Inbox dark theme](docs/screenshots/inbox-dark.png)

![Petit Sort Activity history](docs/screenshots/activity.png)

![Petit Sort Storage manager and app inspector](docs/screenshots/storage.png)

![Petit Sort Settings](docs/screenshots/settings.png)

## License

Petit Sort is licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE). You can use, modify, and share it for personal, educational, and other noncommercial purposes; commercial use is not permitted.
