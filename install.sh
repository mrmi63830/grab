#!/bin/sh
# Install the grab and ograb launchers on macOS / Linux.
#
# Usage:
#   chmod +x install.sh
#   ./install.sh
#
# Launchers go to ~/.local/bin (override with GRAB_BIN_DIR).
set -eu

APP_DIR="${GRAB_BIN_DIR:-$HOME/.local/bin}"
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ENTRY="$ROOT/grab.py"
OGRAB="$ROOT/ograb.py"

if [ ! -f "$ENTRY" ]; then
    echo "grab.py not found next to install.sh" >&2
    exit 1
fi

PYTHON=""
for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
        if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
            PYTHON=$(command -v "$candidate")
            break
        fi
    fi
done
if [ -z "$PYTHON" ]; then
    echo "python 3.10 or newer not found on PATH" >&2
    exit 1
fi

mkdir -p "$APP_DIR"

make_launcher() {
    name="$1"
    script="$2"
    target="$APP_DIR/$name"
    cat > "$target" <<EOF
#!/bin/sh
exec "$PYTHON" "$script" "\$@"
EOF
    chmod +x "$target"
    echo "Installed: $target"
}

make_launcher grab "$ENTRY"
if [ -f "$OGRAB" ]; then
    make_launcher ograb "$OGRAB"
fi

echo
echo "Checking yt-dlp and ffmpeg ..."
"$PYTHON" "$ENTRY" setup --yes || true

case ":$PATH:" in
    *":$APP_DIR:"*) ;;
    *)
        echo
        echo "$APP_DIR is not on your PATH. Add this line to your shell profile:"
        echo "  export PATH=\"$APP_DIR:\$PATH\""
        ;;
esac

echo "Open a new terminal, then run:  grab   or   ograb"
