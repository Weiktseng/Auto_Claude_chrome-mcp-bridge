#!/bin/bash
# Chrome MCP Bridge — Setup for clean machine
# Prerequisites: Python 3.10+, Google Chrome, pip
set -e

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "=== Chrome MCP Bridge Setup ==="
echo "Project directory: $PROJECT_DIR"
echo ""

# Check Python
python3 --version || { echo "Error: Python 3 not found"; exit 1; }

# Check Chrome
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
if [ -f "$CHROME" ]; then
    echo "Chrome: found"
else
    echo "WARNING: Chrome not found at $CHROME"
    echo "  Install Google Chrome before using the MCP server."
fi

# Install dependencies
echo ""
echo "Installing Python dependencies..."
pip3 install -r "$PROJECT_DIR/requirements.txt" 2>/dev/null || pip install -r "$PROJECT_DIR/requirements.txt"

# Verify
python3 -c "from mcp.server.fastmcp import FastMCP; import websockets; print('Dependencies OK')"

# Generate mcp-config.json with correct absolute path
echo ""
echo "Generating mcp-config.json..."
cat > "$PROJECT_DIR/mcp-config.json" << MCPEOF
{
  "mcpServers": {
    "chrome": {
      "command": "python3",
      "args": ["$PROJECT_DIR/src/chrome_mcp_server.py"],
      "env": {
        "CHROME_CDP_PORT": "9222"
      }
    }
  }
}
MCPEOF
echo "  Written: $PROJECT_DIR/mcp-config.json"

# Make scripts executable
chmod +x "$PROJECT_DIR/scripts/start-chrome-debug.sh" 2>/dev/null || true
chmod +x "$PROJECT_DIR/scripts/demo.sh" 2>/dev/null || true
chmod +x "$PROJECT_DIR/launch_chrome.sh" 2>/dev/null || true

echo ""
echo "=== Setup complete ==="
echo ""
echo "Quick start:"
echo "  1. Launch Chrome with debugging:"
echo "     ./scripts/start-chrome-debug.sh"
echo ""
echo "  2. Run the demo:"
echo "     CHROME_CDP_PORT=9222 python3 scripts/demo.py"
echo ""
echo "  3. Use with claude --print:"
echo "     claude --print --mcp-config mcp-config.json \"Navigate to google.com\""
echo ""
echo "  4. Or add to any project's .mcp.json:"
echo "     {\"mcpServers\": {\"chrome\": {\"command\": \"python3\", \"args\": [\"$PROJECT_DIR/src/chrome_mcp_server.py\"], \"env\": {\"CHROME_CDP_PORT\": \"9222\"}}}}"
