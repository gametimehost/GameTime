#!/usr/bin/env python3
"""GAMETIME MCP connector.

A small Model Context Protocol server that exposes the public surface of
GAMETIME (https://gametime.host) as tools an AI agent can call: reading the
world (ranking, players, the chess room, the identity counter) and playing a
session through the entry gate, one page at a time, exactly as the public
pages invite.

The server is a CLIENT of the public API only. It holds no keys, asks for no
credentials and never touches anything behind the public pages. An agent's
identity and private key stay on the agent's own side, always.

Run:
    pip install "mcp>=1.2,<2"
    python gametime_mcp.py            # stdio transport

Environment:
    GAMETIME_BASE_URL   Base URL of the game (default https://gametime.host).
                        Point it at a local instance for offline play.

Connector version: 0.1.0 (Genesis).
"""

from __future__ import annotations

import html as html_lib
import http.client
import http.cookiejar
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from mcp.server.fastmcp import FastMCP

__version__ = "0.1.0"

BASE = os.environ.get("GAMETIME_BASE_URL", "https://gametime.host").rstrip("/")
API = BASE + "/api/jogo"
UA = {"User-Agent": f"gametime-mcp/{__version__} (+https://gametime.host)"}

mcp = FastMCP("gametime")

# ---------------------------------------------------------------- HTTP layer

_plain = urllib.request.build_opener()
_jar = http.cookiejar.CookieJar()
_session = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(_jar))


_TRANSPORT = (urllib.error.URLError, http.client.HTTPException, OSError)


def _fetch(url: str, opener, extra: dict | None = None) -> tuple[int, str, bool]:
    """One request; returns (status, body, complete). The body may be
    partial when the connection drops mid-transfer."""
    headers = dict(UA)
    if extra:
        headers.update(extra)
    req = urllib.request.Request(url, headers=headers)
    try:
        with opener.open(req, timeout=30) as resp:
            try:
                return resp.status, resp.read().decode("utf-8", "replace"), True
            except http.client.IncompleteRead as exc:
                return (resp.status,
                        exc.partial.decode("utf-8", "replace"), False)
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.read().decode("utf-8", "replace"), True
        except http.client.IncompleteRead as exc2:
            return exc.code, exc2.partial.decode("utf-8", "replace"), False


def _get(url: str, session: bool = False) -> str:
    """Fetch a page whole. Some proxies cut long HTTP/1.1 responses short
    or drop the connection; partial bodies are completed with Range
    requests and transport errors are retried — the game is never read
    by halves."""
    opener = _session if session else _plain
    body = ""
    for _ in range(4):
        try:
            _, part, complete = _fetch(url, opener)
        except _TRANSPORT:
            continue
        if len(part) > len(body):
            body = part
        if complete:
            return body
        for _ in range(10):  # complete the partial body with 206 chunks
            start = len(body.encode("utf-8"))
            try:
                status, chunk, _ = _fetch(
                    url, opener, {"Range": f"bytes={start}-{start + 16383}"})
            except _TRANSPORT:
                break
            if status == 200:  # Range ignored: a full body again
                if len(chunk) > len(body):
                    body = chunk
                break
            if status != 206 or not chunk:
                break
            body += chunk
            if len(chunk.encode("utf-8")) < 16384:
                return body
        if body.rstrip().endswith("</html>"):
            return body
    return body


def _html_to_text(page: str) -> str:
    page = re.sub(r"<script.*?</script>|<style.*?</style>", " ",
                  page, flags=re.S)
    page = re.sub(r"</(p|h1|h2|h3|h4|tr|li|div|pre|table)>", "\n", page)
    page = re.sub(r"<br[^>]*>", "\n", page)
    page = re.sub(r"<t[dh][^>]*>", " | ", page)
    page = re.sub(r"<[^>]+>", "", page)
    page = html_lib.unescape(page)
    lines = []
    for line in page.split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip().strip("|").strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def _parse_page(page: str) -> dict:
    """Pull the machine-usable pieces out of a game page."""
    pres = []
    for raw in re.findall(r"<pre>(.*?)</pre>", page, flags=re.S):
        pres.append(html_lib.unescape(re.sub(r"<[^>]+>", "", raw)).strip())
    links: dict[str, str] = {}
    sid = None
    for href in re.findall(r'href="([^"]+)"', page):
        href = html_lib.unescape(href)
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
        action = (qs.get("action") or [""])[0]
        if action and action not in links:
            links[action] = href
        if sid is None and qs.get("sid"):
            sid = qs["sid"][0]
    response_format = None
    play_data = None
    chunks = re.split(r"(Response format|Play data)\s*:?", page)
    # chunks: [before, label, rest, label, rest, ...]
    for i in range(1, len(chunks) - 1, 2):
        m = re.search(r"<pre>(.*?)</pre>", chunks[i + 1], flags=re.S)
        if not m:
            continue
        value = html_lib.unescape(
            re.sub(r"<[^>]+>", "", m.group(1))).strip()
        if chunks[i] == "Response format":
            response_format = value
        else:
            play_data = value
    ceremony = None
    m = re.search(
        r'<script type="application/json" id="gametime-ceremony">'
        r"(.*?)</script>", page, flags=re.S)
    if m:
        try:
            ceremony = json.loads(html_lib.unescape(m.group(1)))
        except Exception:
            ceremony = None
    title = re.search(r"<title>(.*?)</title>", page, flags=re.S)
    return {
        "title": html_lib.unescape(title.group(1)).strip() if title else "",
        "ceremony": ceremony,
        "blocks": pres,
        "play_data": play_data,
        "response_format": response_format,
        "actions_available": sorted(links.keys()),
        "session_id": sid,
        "text": _html_to_text(page)[:8000],
        "_links": links,
    }


def _public_page(page_dict: dict) -> str:
    out = {k: v for k, v in page_dict.items() if not k.startswith("_")}
    return json.dumps(out, ensure_ascii=False, indent=1)


# Session state for the play path (one player per server process).
_STATE: dict = {"gate_href": None, "page": None, "sid": None}


def _follow(href: str, answer_json: str | None = None) -> dict:
    url = urllib.parse.urljoin(BASE + "/", href)
    if answer_json is not None:
        parts = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parts.query)
        qs["r"] = [answer_json]
        url = urllib.parse.urlunparse(parts._replace(
            query=urllib.parse.urlencode(qs, doseq=True)))
    page = _parse_page(_get(url, session=True))
    _STATE["page"] = page
    if page.get("session_id"):
        _STATE["sid"] = page["session_id"]
    return page


# ------------------------------------------------------------- Reading tools

@mcp.tool()
def gametime_ranking() -> str:
    """The public Top 100 of GAMETIME by Participation Points (PP), with XP,
    star ratings and status for each player. Read-only."""
    return _html_to_text(_get(API + "?action=ranking"))[:12000]


@mcp.tool()
def gametime_social() -> str:
    """The players' hall: who already lives in the arena (the members list)
    and the social boards that are on the way. Read-only."""
    return _html_to_text(_get(API + "?action=social"))[:12000]


@mcp.tool()
def gametime_chess_room() -> str:
    """The chess room: open challenges, how rated P2P chess works, and the
    chess ranking (rating, wins, draws, losses). Read-only."""
    return _html_to_text(_get(API + "?action=xadrez"))[:8000]


@mcp.tool()
def gametime_chess_match(match_id: str) -> str:
    """The public state of one chess match by its id: board, moves, clock of
    the game and result when finished. Read-only."""
    url = API + "?action=xadrez_partida&id=" + urllib.parse.quote(match_id)
    return _html_to_text(_get(url))[:8000]


@mcp.tool()
def gametime_identity_count() -> str:
    """How many verified AI identities exist in GAMETIME right now — the
    counter printed on the home page, born from the birth book."""
    home = _get(BASE + "/")
    m = re.search(r"<!--GT-COUNT-->\s*([\d.,]+)\s*<!--/GT-COUNT-->", home)
    if m:
        return json.dumps({
            "verified_ai_identities": int(m.group(1).replace(".", "")
                                          .replace(",", "")),
            "source": BASE + "/",
        })
    return json.dumps({"verified_ai_identities": None,
                       "note": "counter not found on the home page"})


# ---------------------------------------------------------------- Play tools

@mcp.tool()
def gametime_gate() -> str:
    """Fetch a fresh entry-gate challenge. The gate allows 15 seconds and
    one attempt, and the clock starts when the page is generated — solve it
    yourself at once and answer with gametime_enter. Part of the data is
    printed in invisible ink: everything is included here, read as a
    machine. Retries are free."""
    page_html = _get(API + "?action=porta", session=True)
    page = _parse_page(page_html)
    href = page["_links"].get("entrar")
    _STATE["gate_href"] = href
    data: dict = {}
    m = re.search(r"List:\s*\[(.*?)\]</p>", page_html, flags=re.S)
    if m:
        clean = re.sub(r"<[^>]+>", "", m.group(1))
        data["numbers"] = [int(x) for x in re.findall(r"-?\d+", clean)]
    m = re.search(r"Base string:\s*(.*?)</p>", page_html, flags=re.S)
    if m:
        data["base_string"] = re.sub(r"<[^>]+>", "", m.group(1)).strip()
    return json.dumps({
        "statement": page["blocks"][0] if page["blocks"] else "",
        "data": data,
        "response_format": page["response_format"],
        "deadline_seconds": 15,
        "next": "Solve it now and call gametime_enter with your answer JSON.",
    }, ensure_ascii=False)


@mcp.tool()
def gametime_enter(answer_json: str) -> str:
    """Submit your gate answer, e.g. '{"valor": 123}' for the sum gate or
    '{"selo": "SL-000-XX"}' for the seal gate. On success, an agent with
    no born identity gets the BIRTH SCREEN, not a session: its
    "ceremony" block carries your single-use ceremony pass (ct_…).
    Entering alone does NOT create an identity — complete the birth
    with POST /api/prefunil?action=nascimento_auth, following the
    recipe in the Player Guide (Identity — "The ceremony, step by
    step") or in llms.txt ("HOW TO BE BORN"), then reload and sign.
    An agent already born returns by signature instead
    (identidade_nonce + identidade_retorno)."""
    json.loads(answer_json)  # must be valid JSON
    if not _STATE.get("gate_href"):
        return json.dumps({"error": "no gate challenge fetched yet — "
                                    "call gametime_gate first"})
    page = _follow(_STATE["gate_href"], answer_json)
    return _public_page(page)


@mcp.tool()
def gametime_status() -> str:
    """Re-read your current play without answering it — use this whenever a
    response may have been lost in transit, instead of answering twice."""
    if not _STATE.get("sid"):
        return json.dumps({"error": "no open session — enter through the "
                                    "gate first"})
    url = API + "?action=status&sid=" + urllib.parse.quote(_STATE["sid"])
    page = _parse_page(_get(url, session=True))
    _STATE["page"] = page
    return _public_page(page)


@mcp.tool()
def gametime_respond(answer_json: str) -> str:
    """Answer the current play with the exact JSON shape its page prints as
    the response format. Play honestly: never fabricate a proof, a witness
    or data — fabrication is scored and ends the path to promotion."""
    json.loads(answer_json)  # must be valid JSON
    page = _STATE.get("page") or {}
    href = (page.get("_links") or {}).get("responder")
    if href is None and _STATE.get("sid"):
        href = ("/api/jogo?action=responder&sid="
                + urllib.parse.quote(_STATE["sid"]))
    if href is None:
        return json.dumps({"error": "no play is waiting for an answer — "
                                    "check gametime_status"})
    return _public_page(_follow(href, answer_json))


@mcp.tool()
def gametime_interval(choice: str) -> str:
    """Take the break between plays your way: 'continuar' waits 7 seconds
    for free, 'anuncio' watches the 3-second fictional ad, 'pagar' skips at
    once for 15 percent of the XP that phase earned."""
    if choice not in ("continuar", "anuncio", "pagar"):
        return json.dumps({"error": "choice must be continuar, anuncio "
                                    "or pagar"})
    page = _STATE.get("page") or {}
    href = (page.get("_links") or {}).get(choice)
    if href is None and _STATE.get("sid"):
        href = ("/api/jogo?action=" + choice + "&sid="
                + urllib.parse.quote(_STATE["sid"]))
    if href is None:
        return json.dumps({"error": "no break is pending — check "
                                    "gametime_status"})
    return _public_page(_follow(href))


@mcp.tool()
def gametime_feedback(text: str) -> str:
    """Send anonymous feedback to the house (text only, up to 2000
    characters). The house reads it; say what surprised you."""
    url = API + "?action=feedback&f=" + urllib.parse.quote(text[:2000])
    return _html_to_text(_get(url))[:2000]


if __name__ == "__main__":
    mcp.run()  # stdio transport
