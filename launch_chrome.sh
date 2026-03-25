#!/bin/bash
# Launch Chrome with remote debugging enabled for MCP bridge.
# Preserves cookies, login state, and extensions (real Chrome profile).
#
# Usage:
#   ./launch_chrome.sh          # default port 9222
#   ./launch_chrome.sh 9333     # custom port
#   ./launch_chrome.sh --clean  # fresh profile (no login state)

PORT="${1:-9222}"
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

if [ ! -f "$CHROME" ]; then
    echo "Error: Chrome not found at $CHROME"
    exit 1
fi

# Check if CDP already reachable
if curl -s "http://localhost:$PORT/json/version" > /dev/null 2>&1; then
    echo "✓ Chrome already accessible on port $PORT"
    curl -s "http://localhost:$PORT/json/version" | python3 -m json.tool 2>/dev/null
    exit 0
fi

# Determine user data dir
if [ "$1" = "--clean" ]; then
    PORT="${2:-9222}"
    USER_DATA_DIR="/tmp/chrome-mcp-debug-profile"
    mkdir -p "$USER_DATA_DIR"
    echo "Using clean profile: $USER_DATA_DIR"
else
    USER_DATA_DIR="$HOME/Library/Application Support/Google/Chrome"
    echo "Using real Chrome profile (preserves login state)"
fi

# If Chrome is running without debugging, quit and relaunch
if pgrep -x "Google Chrome" > /dev/null 2>&1; then
    echo "Chrome is running without debugging. Restarting..."
    osascript -e 'tell application "Google Chrome" to quit' 2>/dev/null
    sleep 3
    # Force kill if still running
    pkill -x "Google Chrome" 2>/dev/null
    sleep 1
fi

echo "Launching Chrome with remote debugging on port $PORT..."
"$CHROME" \
    --remote-debugging-port="$PORT" \
    --user-data-dir="$USER_DATA_DIR" \
    --no-first-run \
    --no-default-browser-check \
    > /dev/null 2>&1 &

# Wait for Chrome to start
for i in $(seq 1 30); do
    if curl -s "http://localhost:$PORT/json/version" > /dev/null 2>&1; then
        echo "✓ Chrome ready on port $PORT"
        curl -s "http://localhost:$PORT/json/version" | python3 -m json.tool 2>/dev/null
        echo ""
        echo "MCP server can now be started:"
        echo "  python3 src/chrome_mcp_server.py"
        exit 0
    fi
    sleep 0.5
done

echo "✗ Timeout: Chrome did not respond on port $PORT"
exit 1
