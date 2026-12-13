#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$(realpath "${BASH_SOURCE[0]}")")/.." && pwd)"
OUT_DIR="/Applications"
BUNDLE_SERVER=0
VERSION=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out)
      OUT_DIR="$2"
      shift 2
      ;;
    --bundle-server)
      BUNDLE_SERVER=1
      shift
      ;;
    --version)
      VERSION="$2"
      shift 2
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [[ -z "$VERSION" ]]; then
  VERSION="$(grep -E '^version\s*=' "$PROJECT_DIR/pyproject.toml" | head -n1 | sed -E 's/.*"([^"]+)".*/\1/')"
fi
VERSION="${VERSION:-1.0.0}"
PYTHON="${PYTHON:-$PROJECT_DIR/.venv/bin/python}"

mkdir -p "$OUT_DIR"
APP_DIR="$OUT_DIR/Petit Sort.app"
CONTENTS="$APP_DIR/Contents"
MACOS_DIR="$CONTENTS/MacOS"
RES_DIR="$CONTENTS/Resources"

BUILD_TMP="$(mktemp -d /tmp/petitsort.XXXXXX)"
ICONSET_DIR="$BUILD_TMP/AppIcon.iconset"
trap 'rm -rf "$BUILD_TMP"' EXIT

rm -rf "$APP_DIR"
mkdir -p "$MACOS_DIR" "$RES_DIR" "$ICONSET_DIR"

swift "$PROJECT_DIR/macos_app/make_icon.swift" "$ICONSET_DIR"
iconutil -c icns "$ICONSET_DIR" -o "$RES_DIR/AppIcon.icns"

DEV_PLIST_ENTRY=""
if [[ "$BUNDLE_SERVER" -eq 0 ]]; then
  DEV_PLIST_ENTRY="  <key>PetitSortProjectDir</key>
  <string>${PROJECT_DIR}</string>"
fi

cat > "$CONTENTS/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>Petit Sort</string>
  <key>CFBundleDisplayName</key>
  <string>Petit Sort</string>
  <key>CFBundleIdentifier</key>
  <string>com.bree.petitsort.app</string>
  <key>CFBundleVersion</key>
  <string>3</string>
  <key>CFBundleShortVersionString</key>
  <string>${VERSION}</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleExecutable</key>
  <string>Petit Sort</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
${DEV_PLIST_ENTRY}
</dict>
</plist>
EOF

ARCH="$(uname -m)"
swiftc -O -target "${ARCH}-apple-macosx13.0" \
  -framework Cocoa -framework WebKit \
  "$PROJECT_DIR/macos_app/main.swift" \
  -o "$MACOS_DIR/Petit Sort"

if command -v cargo >/dev/null 2>&1 && [[ -f "$PROJECT_DIR/rust_scanner/Cargo.toml" ]]; then
  cargo build --release --manifest-path "$PROJECT_DIR/rust_scanner/Cargo.toml"
fi

if [[ "$BUNDLE_SERVER" -eq 1 ]]; then
  "$PYTHON" -m PyInstaller --noconfirm --onedir --name petitsort-server \
    --paths "$PROJECT_DIR" \
    --add-data "$PROJECT_DIR/petitsort/static:petitsort/static" \
    --hidden-import watchdog.observers.fsevents \
    --collect-data docx \
    --collect-submodules sklearn \
    --distpath "$BUILD_TMP/dist" \
    --workpath "$BUILD_TMP/work" \
    --specpath "$BUILD_TMP" \
    "$PROJECT_DIR/petitsort/__main__.py"
  cp -R "$BUILD_TMP/dist/petitsort-server" "$RES_DIR/server"
  if [[ -x "$PROJECT_DIR/rust_scanner/target/release/petitsort-scan" ]]; then
    cp "$PROJECT_DIR/rust_scanner/target/release/petitsort-scan" "$RES_DIR/server/petitsort-scan"
  fi
  find "$RES_DIR/server" -type f \( -name '*.so' -o -name '*.dylib' -o -perm -u+x \) \
    -exec codesign --force --sign - {} \; 2>/dev/null || true
fi

codesign --force --deep --sign - "$APP_DIR"
codesign --verify --deep "$APP_DIR"
echo "Built and signed $APP_DIR"
