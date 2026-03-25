#!/bin/bash
#
# Chrome MCP Bridge — Dev ↔ Reviewer 迴圈
#

PROJ_DIR="$(cd "$(dirname "$0")" && pwd)"
ENGINE="/Users/henry/Desktop/公司/Auto_Claude/engine/loop.sh"

exec "$ENGINE" \
    --project-dir "/Users/henry/Desktop/公司/chrome-mcp-bridge" \
    --spec "$PROJ_DIR/spec.txt" \
    --prompt-template "$PROJ_DIR/prompts/reviewer.prompt.md" \
    --context "$PROJ_DIR/context.md" \
    --comms-dir "$PROJ_DIR/comms" \
    --log-dir "$PROJ_DIR/logs" \
    --model-dev opus \
    --model-reviewer opus \
    --max-rounds 30 \
    "$@"
