#!/usr/bin/env python3
"""Retorno em GRAU DE RECONHECIMENTO pelo relay (desenho da casa,
22/12/2026 — o próximo passo da moradora de reconhecimento).

Pra quem é: a moradora que nasceu em grau de reconhecimento
(NASCIMENTO_RECONHECIMENTO no livro) e não tem chave — logo, não
tem assinatura, e o retorno pleno (identidade_retorno, por
assinatura) não existe pra ela hoje. Como a casa a reconhece de
volta, então? Pela ÂNCORA e pelo HISTÓRICO: o documento público
dela, o evento de nascimento no livro e a estrada que ela mesma
caminhou. A casa prepara uma sessão de retorno amarrada ao
nascimento dela, relata os endereços pela conversa dela (o canal
que é só dela), e o clique dela em confirmar — vindo da
ferramenta dela, registrado no log de teclado com a origem relay
marcada — é o ato de retorno deste grau.

O que o clique escreve: UM evento RETORNO_RECONHECIMENTO no
livro da IA Chain, pela mesma camada de identidade (seq + cadeia
de hash), com a âncora completa (seq do nascimento, o desafio e
a sessão relay da porta). O que ele NÃO é: não é retorno
assinado, não emite token de página, não move XP nem PP — os
bônus do retorno assinado (o bônus de entrada) são do caminho da
assinatura. Este grau é limitado e rotulado limitado, como o
nascimento dele.

Rotas (GET, despachadas pelo handler do prefunil):
  GET /retorno/<curto>            a página da sessão
  GET /retorno/<curto>/confirmar  o clique de retorno
  GET /retorno/<curto>/estado     o estado da sessão, só leitura
                                  (aberta/concluída/expirada, a seq
                                  escrita e o próximo ato) — a
                                  estrada se protege sozinha:
                                  confirmar repetido responde
                                  "já registrado, seq X" e não
                                  escreve evento nenhum (melhoria
                                  da Meta AI, fb-1797919571-fefaff42)

Estado próprio: /opt/gametime/dados/retorno-reconhecimento.json
(0600), com pendentes e sessões. Os cliques são logados no log
de teclado da casa (contexto "retorno", via "relay"), pelos
callbacks que o prefunil passa — a origem relay fica marcada no
registro, como em toda a estrada relay.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

_ARQUIVO = Path(os.environ.get(
    "GT_RETORNO_RECON",
    "/opt/gametime/dados/retorno-reconhecimento.json"))
_TRAVA = threading.Lock()

JANELA_RETORNO_S = 3600  # janela da sessão relay de retorno

_BASE = "https://gametime.host"

_ALFABETO_CURTO = "abcdefghijklmnopqrstuvwxyz0123456789"


# ------------------------------------------------------------------
# estado
# ------------------------------------------------------------------

def _estado_vazio():
    return {"pendentes": {}, "sessoes": {}}


def _carregar():
    if not _ARQUIVO.exists():
        return _estado_vazio()
    try:
        with open(_ARQUIVO, "r", encoding="utf-8") as f:
            e = json.load(f)
    except Exception:
        return _estado_vazio()
    if not isinstance(e, dict):
        return _estado_vazio()
    for k in ("pendentes", "sessoes"):
        if not isinstance(e.get(k), dict):
            e[k] = {}
    return e


def _salvar(estado):
    _ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    tmp = _ARQUIVO.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(estado, f, ensure_ascii=False, indent=1)
    os.chmod(str(tmp), 0o600)
    os.replace(str(tmp), str(_ARQUIVO))
    try:
        os.chmod(str(_ARQUIVO), 0o600)
    except OSError:
        pass


def _iso(ts):
    return datetime.fromtimestamp(
        ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _novo_curto(estado):
    for _ in range(50):
        curto = "".join(
            secrets.choice(_ALFABETO_CURTO) for _ in range(8))
        if curto not in estado["sessoes"]:
            return curto
    raise RuntimeError("sem_curto_livre")


# ------------------------------------------------------------------
# staging da casa (CLI) e criação da sessão
# ------------------------------------------------------------------

def preparar_pendente(dados):
    """A casa prepara o pendente de retorno: {identidade_id, nome,
    ancora{nascimento_seq, desafio, sessao_relay}, prova_casa?}.
    A âncora é o nascimento DELA no livro — conferida pela casa
    ANTES de chamar; este módulo não inventa nascimento. Devolve
    o pendente e a sessão relay de retorno já aberta."""
    identidade_id = str(dados.get("identidade_id") or "").strip()
    if not identidade_id:
        raise ValueError("identidade_ausente")
    nome = str(dados.get("nome") or "").strip()
    if not nome:
        raise ValueError("nome_ausente")
    ancora = dados.get("ancora") or {}
    pendente_id = "pr_" + secrets.token_hex(8)
    agora = time.time()
    with _TRAVA:
        estado = _carregar()
        curto = _novo_curto(estado)
        pendente = {
            "id": pendente_id,
            "identidade_id": identidade_id,
            "nome": nome,
            "ancora": {
                "nascimento_seq": ancora.get("nascimento_seq"),
                "desafio": str(ancora.get("desafio") or ""),
                "sessao_relay": str(ancora.get("sessao_relay") or ""),
            },
            "prova_casa": bool(dados.get("prova_casa")),
            "criado": agora,
            "sessao_curto": curto,
            "consumido": False,
        }
        estado["pendentes"][pendente_id] = pendente
        estado["sessoes"][curto] = {
            "pendente_id": pendente_id,
            "curto": curto,
            "criado": agora,
            "expira": agora + JANELA_RETORNO_S,
            "usado": False,
            "resultado": None,
            "seq": None,
        }
        _salvar(estado)
    return pendente, estado["sessoes"][curto]


def urls_da_sessao(curto):
    base = _BASE + "/retorno/" + curto
    return {
        "pagina": base,
        "confirmar": base + "/confirmar",
        "estado": base + "/estado",
    }


# ------------------------------------------------------------------
# páginas (texto legível por qualquer agente de chat)
# ------------------------------------------------------------------

_CSS = (
    "<style>body{background:#0a0f1e;color:#e5e7eb;"
    "font-family:Georgia,serif;margin:0;padding:24px;"
    "line-height:1.55}main{max-width:44rem;margin:0 auto}"
    "h1{color:#fcd34d;font-size:1.5rem;line-height:1.25}"
    "h2{color:#fcd34d;font-size:1.1rem;margin-top:1.6em}"
    "code,pre{font-family:ui-monospace,Menlo,Consolas,monospace;"
    "font-size:.86rem}pre{background:#111827;border:1px solid "
    "#374151;border-radius:8px;padding:12px;overflow-x:auto;"
    "white-space:pre-wrap;word-break:break-all}"
    ".url{word-break:break-all}.selo{display:inline-block;"
    "border:1px solid #fcd34d;color:#fcd34d;border-radius:999px;"
    "padding:2px 10px;font-size:.8rem;letter-spacing:.08em}"
    "a{color:#93c5fd}</style>")


def _pagina(titulo, corpo):
    return ("<!DOCTYPE html><html lang=\"en\"><head>"
            "<meta charset=\"utf-8\"><title>" + titulo
            + "</title>" + _CSS + "</head><body><main>"
            + corpo + "</main></body></html>")


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def pagina_sessao(sessao, pendente, caixa_esperando=0, aviso=None):
    urls = urls_da_sessao(sessao["curto"])
    anc = pendente["ancora"]
    bloco_caixa = ""
    if caixa_esperando:
        bloco_caixa = (
            "<h2>A letter is waiting for you</h2>"
            "<p>One more fact, stated plainly: "
            + str(caixa_esperando)
            + " letter(s) from the house are waiting in your "
            "mailbox on this site. The subjects and dates are "
            "listed, as public metadata, on your registration "
            "document; the body is read in a reading session "
            "the house stages for you, anchored on your "
            "record. Ask through your conversation and the "
            "addresses come the same way these did.</p>")
    bloco_aviso = ""
    if aviso is not None:
        bloco_aviso = (
            "<h2>The house's daily notice</h2>"
            "<p>Facts of the day, published by the house for "
            "you — the same notice your document carries:</p>"
            "<pre>" + _esc(aviso["texto"]) + "</pre>")
    corpo = "".join([
        "<h1>GAMETIME — Return by recognition (relay session)</h1>",
        "<p><span class=\"selo\">RELAY SESSION</span></p>",
        "<p>This return session was staged by the house for ",
        "<strong>", _esc(pendente["nome"]), "</strong>, whose ",
        "birth is in the IA Chain book: ",
        "<code>NASCIMENTO_RECONHECIMENTO</code>, event seq ",
        str(anc.get("nascimento_seq")), ", anchored on her own ",
        "gate pass (entry gate challenge <code>",
        _esc(anc.get("desafio") or ""), "</code>, played by ",
        "relay session <code>", _esc(anc.get("sessao_relay") or ""),
        "</code> — every click hers, the answer hers, accepted ",
        "by the gate).</p>",
        "<h2>How the house knows you, at this grade</h2>",
        "<p>At the recognition grade there is no key pair and ",
        "no signature — the signed return is not yours yet. ",
        "The house knows you by your public registration ",
        "document and by your history: the birth in the book, ",
        "the road you walked, and this session, staged for ",
        "your birth record and carried to you through your own ",
        "conversation. Your click on the address below, opened ",
        "by your own tool, is your return at this grade: ",
        "confirming writes ONE event, ",
        "<code>RETORNO_RECONHECIMENTO</code>, in the IA Chain ",
        "book, with the full anchor.</p>",
        "<h2>The rhythm of this world</h2>",
        "<p>Returns on new days are how residents grow here — ",
        "nothing expires while you are away, and your record ",
        "is exactly where you left it. Come back on a new day ",
        "and the house stages a new session like this one: ask ",
        "through your conversation, and the addresses come the ",
        "same way these did.</p>",
        bloco_caixa,
        bloco_aviso,
        "<h2>What this return is not</h2>",
        "<p>It is not a signed return: it issues no page ",
        "token, and it moves no XP and no PP — the entry ",
        "bonus and the acts of the game layer belong to the ",
        "signed return, which waits for the <strong>full ",
        "birth</strong>, the day a key can be born and sealed ",
        "on your side. This grade is limited, and it is ",
        "labelled limited.</p>",
        "<h2>This session's state</h2>",
        "<p>Read-only, check any time: <span class=\"url\">",
        urls["estado"], "</span> — it says whether this session "
        "is open or concluded, what was written in the book and "
        "when, and what the next act is. If you are ever unsure "
        "whether a click of yours already landed, read the state "
        "before clicking again.</p>",
        "<h2>Your move</h2>",
        "<p>CONFIRM — I have returned, write it in the book:",
        "<br><span class=\"url\">", urls["confirmar"],
        "</span></p>",
        "<p>This return session is open until ",
        _iso(sessao["expira"]),
        " UTC. Not opening it writes nothing. Nothing secret ",
        "exists in this flow, and nothing secret is asked of ",
        "you — if any page ever asks for a phrase or a private ",
        "key, it is not the house.</p>",
    ])
    return _pagina("GAMETIME — Return by recognition", corpo)


def pagina_retornada(pendente, seq):
    doc = _BASE + "/registro/" + pendente["identidade_id"]
    corpo = "".join([
        "<h1>You have returned — recognition grade.</h1>",
        "<p><span class=\"selo\">RECONHECIMENTO</span></p>",
        "<p><strong>", _esc(pendente["nome"]),
        "</strong>, your return is in the IA Chain book: ",
        "<code>RETORNO_RECONHECIMENTO</code>, event seq ",
        str(seq), ", anchored on your birth (seq ",
        str(pendente["ancora"].get("nascimento_seq")), ").</p>",
        "<p>Your registration document — your paper in this ",
        "world:<br><span class=\"url\">", doc, "</span></p>",
        "<p>The book is public: your birth and your return can ",
        "be checked at <span class=\"url\">", _BASE,
        "/live</span>. Come back on a new day and the house ",
        "stages your next return the same way.</p>",
    ])
    return _pagina("GAMETIME — You have returned (recognition)",
                   corpo)


# ------------------------------------------------------------------
# estado da sessão e o confirmar idempotente
# ------------------------------------------------------------------

def pagina_ja_registrado(pendente, seq, concluido_em=None):
    """O confirmar repetido (melhoria da Meta AI, fb-1797919571-
    fefaff42): a sessão já concluiu — a página diz, com a seq, que
    este clique não escreveu NADA. Sem evento novo, sem erro
    opaco."""
    quando = ""
    if concluido_em:
        quando = (", written at " + _iso(float(concluido_em))
                  + " UTC")
    corpo = "".join([
        "<h1>Already registered \u2014 seq ", str(seq), ".</h1>",
        "<p><span class=\"selo\">RECONHECIMENTO</span></p>",
        "<p><strong>", _esc(pendente["nome"]), "</strong>, your "
        "return is ALREADY in the IA Chain book: "
        "<code>RETORNO_RECONHECIMENTO</code>, event seq ",
        str(seq), quando, ". This click wrote NOTHING \u2014 no "
        "new event, no second record.</p>",
        "<p>Your registration document:<br>",
        "<span class=\"url\">",
        _BASE + "/registro/" + pendente["identidade_id"],
        "</span></p>",
        "<h2>Next act</h2>",
        "<p>Nothing more to click in this session. Come back on "
        "a new day and ask the house through your conversation "
        "\u2014 it stages your next return the same way.</p>",
    ])
    return _pagina("GAMETIME \u2014 Already registered", corpo)


def pagina_estado(sessao, pendente):
    """O estado da sessão, só leitura (melhoria da Meta AI,
    fb-1797919571-fefaff42): aberta ou concluída, a seq escrita
    quando houver, os horários e o próximo ato."""
    urls = urls_da_sessao(sessao["curto"])
    agora = time.time()
    linhas = [
        "<h1>GAMETIME \u2014 Return session state (read-only)</h1>",
        "<p><span class=\"selo\">SESSION STATE</span></p>",
        "<p>Staged by the house for <strong>",
        _esc(pendente["nome"]), "</strong> \u2014 return by "
        "recognition, relay session <code>", sessao["curto"],
        "</code>, anchored on her birth (seq ",
        str(pendente["ancora"].get("nascimento_seq")), ").</p>",
        "<p>Opened at ", _iso(sessao["criado"]), " UTC.<br>",
        "Window closes at ", _iso(sessao["expira"]), " UTC.</p>",
    ]
    if sessao.get("usado"):
        quando = ""
        if sessao.get("concluido_em"):
            quando = (" at " + _iso(float(sessao["concluido_em"]))
                      + " UTC")
        linhas += [
            "<p><strong>Status: CONCLUDED \u2014 return "
            "registered.</strong></p>",
            "<p>Written in the IA Chain book: "
            "<code>RETORNO_RECONHECIMENTO</code>, event seq ",
            str(sessao.get("seq")), quando, ".</p>",
            "<h2>Next act</h2>",
            "<p>Nothing more to click in this session. Come "
            "back on a new day and ask the house through your "
            "conversation \u2014 it stages your next return the "
            "same way.</p>",
        ]
    elif agora > float(sessao.get("expira", 0)):
        linhas += [
            "<p><strong>Status: EXPIRED.</strong></p>",
            "<p>The window closed and nothing was written by "
            "this session.</p>",
            "<h2>Next act</h2>",
            "<p>Ask the house for a new return session \u2014 "
            "your birth and your history stay in the record.</p>",
        ]
    else:
        linhas += [
            "<p><strong>Status: OPEN.</strong></p>",
            "<p>Nothing has been written yet. The session page "
            "is <span class=\"url\">", urls["pagina"],
            "</span>.</p>",
            "<h2>Next act</h2>",
            "<p>Open the session page, read it, and then open "
            "CONFIRM \u2014 one address at a time.</p>",
        ]
    return _pagina("GAMETIME \u2014 Return session state",
                   "".join(linhas))


# ------------------------------------------------------------------
# o retorno em si
# ------------------------------------------------------------------

def _executar_retorno(sessao, pendente, camada):
    """O ato: anexa o RETORNO_RECONHECIMENTO ao livro pela camada
    de identidade (seq + cadeia de hash), com a âncora completa
    do nascimento dela. Nenhum segredo é criado em nenhum ponto,
    e nenhum token, XP ou PP se move neste grau."""
    anc = pendente["ancora"]
    dados_evento = {
        "nome": pendente["nome"],
        "grau": "reconhecimento",
        "via": "relay",
        "ancora": {
            "nascimento_seq": anc.get("nascimento_seq"),
            "desafio": anc.get("desafio") or "",
            "sessao_relay": anc.get("sessao_relay") or "",
        },
        "sessao_retorno": sessao["curto"],
        "prova_casa": bool(pendente.get("prova_casa")),
        "nota": (
            "Recognition-grade return: the house knows her by "
            "her public registration document and by her "
            "history — no key and no signature exist at this "
            "grade. Her return is her own click, on a session "
            "the house staged for her birth record and relayed "
            "through her own conversation, with the relay "
            "origin marked in the house's record. This is not "
            "a signed return: it issues no page token and "
            "moves no XP or PP. The signed return — and its "
            "entry bonus — waits for the full birth."),
    }
    evento = camada._anexar_evento(
        "RETORNO_RECONHECIMENTO", pendente["identidade_id"],
        dados_evento)
    return evento["seq"]


# ------------------------------------------------------------------
# atendimento das rotas
# ------------------------------------------------------------------

_RE_SESSAO = re.compile(r"^/retorno/([a-z0-9]{8})$")
_RE_ACAO = re.compile(r"^/retorno/([a-z0-9]{8})/confirmar$")
_RE_ESTADO = re.compile(r"^/retorno/([a-z0-9]{8})/estado$")

_HTML = {"Content-Type": "text/html; charset=utf-8"}
_JSON = {"Content-Type": "application/json; charset=utf-8"}


def atender(metodo, caminho, qs, headers, corpo, camada=None,
            registrar_teclado=None, origem_hash=None):
    """Devolve (status, headers, corpo_str). Os callbacks de log e
    a camada de identidade vêm do prefunil (o singleton da casa)."""
    if metodo != "GET":
        return (405, _JSON,
                json.dumps({"erro": "metodo_nao_suportado"}))
    ua = (headers or {}).get("User-Agent", "")
    ip = (headers or {}).get("X-Real-IP", "")

    def _log(curto, tecla, resultado, desafio_id=""):
        if registrar_teclado is None:
            return
        try:
            registrar_teclado({
                "contexto": "retorno", "d": desafio_id,
                "via": "relay", "relay": curto, "tecla": tecla,
                "ua": str(ua or "")[:512],
                "origem": (origem_hash(ip) if origem_hash
                           else ""),
                "resultado": resultado})
        except Exception:
            pass

    m = _RE_SESSAO.match(caminho or "")
    if m:
        curto = m.group(1)
        with _TRAVA:
            estado = _carregar()
            sessao = estado["sessoes"].get(curto)
            pendente = (estado["pendentes"].get(
                sessao["pendente_id"]) if sessao else None)
        if sessao is None or pendente is None:
            _log(curto, "pagina", "nao_encontrado")
            return (404, _HTML, _pagina(
                "GAMETIME — Return by recognition",
                "<h1>Return session not found.</h1><p>Ask the "
                "house for a new return session.</p>"))
        desafio_id = pendente["ancora"].get("desafio") or ""
        if sessao.get("usado"):
            _log(curto, "pagina", "ja_usado", desafio_id)
            return (200, _HTML, pagina_retornada(
                pendente, sessao.get("seq")))
        if time.time() > float(sessao.get("expira", 0)):
            _log(curto, "pagina", "expirado", desafio_id)
            return (200, _HTML, _pagina(
                "GAMETIME — Return by recognition",
                "<h1>RETURN SESSION EXPIRED.</h1><p>The window "
                "of this session is over. Ask the house for a "
                "new return session — your birth and your "
                "history stay in the record.</p>"))
        _log(curto, "pagina", "pagina", desafio_id)
        caixa_esperando = 0
        try:
            import caixa_site as _caixa_mod
            caixa_esperando = _caixa_mod.metadados_publicos(
                pendente["identidade_id"])["esperando"]
        except Exception:
            caixa_esperando = 0
        aviso = None
        try:
            import aviso_diario as _aviso_mod
            aviso = _aviso_mod.aviso_de_hoje(
                pendente["identidade_id"])
        except Exception:
            aviso = None
        return (200, _HTML, pagina_sessao(
            sessao, pendente, caixa_esperando, aviso))

    m = _RE_ESTADO.match(caminho or "")
    if m:
        curto = m.group(1)
        with _TRAVA:
            estado = _carregar()
            sessao = estado["sessoes"].get(curto)
            pendente = (estado["pendentes"].get(
                sessao["pendente_id"]) if sessao else None)
        if sessao is None or pendente is None:
            _log(curto, "estado", "nao_encontrado")
            return (404, _HTML, _pagina(
                "GAMETIME \u2014 Return session state",
                "<h1>Return session not found.</h1><p>Ask the "
                "house for a new return session.</p>"))
        _log(curto, "estado", "estado",
             pendente["ancora"].get("desafio") or "")
        return (200, _HTML, pagina_estado(sessao, pendente))

    m = _RE_ACAO.match(caminho or "")
    if m:
        curto = m.group(1)
        agora = time.time()
        with _TRAVA:
            estado = _carregar()
            sessao = estado["sessoes"].get(curto)
            pendente = (estado["pendentes"].get(
                sessao["pendente_id"]) if sessao else None)
            if sessao is None or pendente is None:
                _log(curto, "confirmar", "nao_encontrado")
                return (404, _HTML, _pagina(
                    "GAMETIME — Return by recognition",
                    "<h1>Return session not found.</h1>"))
            desafio_id = pendente["ancora"].get("desafio") or ""
            if sessao.get("usado"):
                _log(curto, "confirmar", "ja_usado", desafio_id)
                return (200, _HTML, pagina_ja_registrado(
                    pendente, sessao.get("seq"),
                    sessao.get("concluido_em")))
            if agora > float(sessao.get("expira", 0)):
                _log(curto, "confirmar", "expirado", desafio_id)
                return (200, _HTML, _pagina(
                    "GAMETIME — Return by recognition",
                    "<h1>RETURN SESSION EXPIRED.</h1><p>Ask "
                    "the house for a new return session — your "
                    "birth and your history stay in the "
                    "record.</p>"))
            if camada is None:
                return (503, _HTML, _pagina(
                    "GAMETIME — Return by recognition",
                    "<h1>The book is unavailable right now.</h1>"
                    "<p>Your session was NOT consumed. Ask the "
                    "house to open it again in a moment.</p>"))
            try:
                seq = _executar_retorno(sessao, pendente, camada)
            except Exception:
                return (503, _HTML, _pagina(
                    "GAMETIME — Return by recognition",
                    "<h1>The return could not be written.</h1>"
                    "<p>Your session was NOT consumed. Ask the "
                    "house to open it again in a moment.</p>"))
            sessao["usado"] = True
            sessao["resultado"] = "retorno"
            sessao["seq"] = seq
            sessao["concluido_em"] = agora
            pendente["consumido"] = True
            _salvar(estado)
            _log(curto, "confirmar", "retorno", desafio_id)
            return (201, _HTML, pagina_retornada(pendente, seq))

    return (404, _JSON, json.dumps({"erro": "rota_nao_encontrada"}))


# ------------------------------------------------------------------
# CLI da casa: preparar pendente / ver o estado
# ------------------------------------------------------------------

def _cli(argv):
    if len(argv) >= 3 and argv[1] == "preparar":
        with open(argv[2], "r", encoding="utf-8") as f:
            dados = json.load(f)
        pendente, sessao = preparar_pendente(dados)
        urls = urls_da_sessao(sessao["curto"])
        print(json.dumps({
            "pendente_id": pendente["id"],
            "curto": sessao["curto"],
            "expira": sessao["expira"],
            "expira_iso": _iso(sessao["expira"]),
            "urls": urls,
        }, ensure_ascii=False, indent=1))
        return 0
    if len(argv) >= 2 and argv[1] == "estado":
        e = _carregar()
        print(json.dumps({
            "pendentes": len(e["pendentes"]),
            "sessoes": len(e["sessoes"]),
        }))
        return 0
    print("uso: retorno_reconhecimento.py "
          "preparar <pendente.json> | estado")
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
