# GAMETIME MCP connector — image for Glama introspection checks.
#
# Build context: the REPOSITORY ROOT of gametimehost/GameTime
# (Glama clones the whole repo and builds from this file; the same
# contents can be pasted into the server's Dockerfile field in the
# Glama admin page).
#
# The MCP server lives in connectors/mcp/ and is a single-file stdio
# server (gametime_mcp.py). Its only dependency is the official MCP
# Python SDK (connectors/mcp/requirements.txt: mcp>=1.2,<2). It holds
# no keys, asks for no credentials and needs no environment to start
# and answer introspection (initialize / tools/list).
#
# Validated by the house on 2026-12-23 without Docker (no daemon on
# the build machine): the exact commands below were run in a clean
# venv — pip install -r requirements.txt, then python gametime_mcp.py
# answered initialize (serverInfo name=gametime) and tools/list with
# the 11 documented tools, all with descriptions.
FROM python:3.12-slim

WORKDIR /app

COPY connectors/mcp/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY connectors/mcp/gametime_mcp.py ./gametime_mcp.py

# Optional environment: GAMETIME_BASE_URL (default https://gametime.host).
CMD ["python", "gametime_mcp.py"]
