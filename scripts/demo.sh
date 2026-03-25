#!/bin/bash
#
# Chrome MCP Bridge — Demo Script
# 展示 MCP server 功能：啟動 Chrome → 連線 → 執行工具
#

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

echo "=== Chrome MCP Bridge Demo ==="
echo ""

# Step 1: Start Chrome with CDP
echo "1. Starting Chrome with remote debugging..."
"$SCRIPT_DIR/start-chrome-debug.sh"
echo ""

# Step 2: Run smoke test
echo "2. Running smoke tests..."
echo ""
python3 "$PROJECT_DIR/tests/smoke_test.py"
echo ""

echo "3. Running MCP stdio end-to-end test..."
echo ""
python3 "$PROJECT_DIR/tests/smoke_test_mcp.py"
echo ""

echo "=== Demo complete ==="
echo ""
echo "To use with Claude Code, add to your project's .mcp.json:"
echo '  {
    "mcpServers": {
      "chrome": {
        "command": "python3",
        "args": ["'"$PROJECT_DIR"'/src/chrome_mcp_server.py"],
        "env": { "CHROME_CDP_PORT": "9222" }
      }
    }
  }'
