#!/bin/bash
#
# Start Chrome with remote debugging enabled, preserving the user's profile
# (cookies, login state, extensions).
#
# Usage:
#   ./scripts/start-chrome-debug.sh          # default port 9222
#   ./scripts/start-chrome-debug.sh 9333     # custom port
#

PORT="${1:-9222}"
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME_PROFILE="$HOME/Library/Application Support/Google/Chrome"
DEBUG_DIR="/tmp/chrome-mcp-debug-profile"

# Check if CDP is already available
if curl -sf "http://localhost:$PORT/json/version" > /dev/null 2>&1; then
    echo "Chrome CDP already running on port $PORT"
    curl -s "http://localhost:$PORT/json/version" | python3 -c "import sys,json; d=json.load(sys.stdin); print(f\"  Browser: {d['Browser']}\")"
    exit 0
fi

# Kill any existing debug Chrome
if [ -f "/tmp/chrome-mcp-debug.pid" ]; then
    OLD_PID=$(cat /tmp/chrome-mcp-debug.pid)
    kill "$OLD_PID" 2>/dev/null
    sleep 1
fi

# Safety: refuse to wipe debug dir if Chrome is actively using it
if [ -d "$DEBUG_DIR" ]; then
    if pgrep -f -- "--user-data-dir=$DEBUG_DIR" > /dev/null 2>&1; then
        echo "ERROR: Chrome is still running with debug profile at $DEBUG_DIR"
        echo "Close it first, or use a different port."
        exit 1
    fi
    rm -rf "$DEBUG_DIR"
fi
mkdir -p "$DEBUG_DIR"

# Check if normal Chrome is running (profile lock conflict)
if pgrep -x "Google Chrome" > /dev/null 2>&1; then
    echo "WARNING: Chrome is already running. The debug instance may not load your profile."
    echo "  For full profile access (cookies/logins), close Chrome first, then re-run this script."
    echo ""
fi

ln -sf "$CHROME_PROFILE/Default" "$DEBUG_DIR/Default"
ln -sf "$CHROME_PROFILE/Local State" "$DEBUG_DIR/Local State"

echo "Starting Chrome with remote debugging on port $PORT..."
"$CHROME" \
    --remote-debugging-port="$PORT" \
    --user-data-dir="$DEBUG_DIR" \
    --no-first-run \
    --no-default-browser-check \
    "about:blank" > /dev/null 2>&1 &
CHROME_PID=$!
echo "$CHROME_PID" > /tmp/chrome-mcp-debug.pid

# Wait for CDP to be ready
echo -n "Waiting for CDP..."
for i in $(seq 1 30); do
    if curl -sf "http://localhost:$PORT/json/version" > /dev/null 2>&1; then
        echo " ready!"
        curl -s "http://localhost:$PORT/json/version" | python3 -c "import sys,json; d=json.load(sys.stdin); print(f\"  Browser: {d['Browser']}\")"
        echo "  PID: $CHROME_PID"
        echo "  CDP: http://localhost:$PORT"
        exit 0
    fi
    echo -n "."
    sleep 1
done

echo " FAILED (timeout after 30s)"
exit 1
