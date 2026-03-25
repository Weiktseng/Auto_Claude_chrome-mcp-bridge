#!/bin/bash
# Chrome MCP Bridge — Setup for clean machine
# Prerequisites: Python 3.10+, Google Chrome, pip
set -e

echo "=== Chrome MCP Bridge Setup ==="

# Check Python
python3 --version || { echo "Error: Python 3 not found"; exit 1; }

# Install dependencies
echo "Installing Python dependencies..."
pip3 install mcp websockets 2>/dev/null || pip install mcp websockets

# Verify
python3 -c "from mcp.server.fastmcp import FastMCP; import websockets; print('Dependencies OK')"

echo ""
echo "=== Setup complete ==="
echo ""
echo "Usage:"
echo "  1. Launch Chrome with debugging:"
echo "     ./launch_chrome.sh"
echo ""
echo "  2. In another terminal, test the MCP server:"
echo "     CHROME_CDP_PORT=9222 python3 src/chrome_mcp_server.py"
echo ""
echo "  3. Add to Claude Code project (.mcp.json):"
echo '     {"mcpServers": {"chrome": {"command": "python3", "args": ["src/chrome_mcp_server.py"], "env": {"CHROME_CDP_PORT": "9222"}}}}'
echo ""
echo "  4. Or use with claude --print:"
echo '     claude --print --mcp-config mcp-config.json "Navigate to google.com and take a screenshot"'
