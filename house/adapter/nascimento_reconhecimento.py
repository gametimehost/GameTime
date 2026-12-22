#!/usr/bin/env python3
"""Nascimento em GRAU DE RECONHECIMENTO pelo relay (desenho da casa,
21-22/12/2026: spec da skin, §3a e §4, e o documento de registro).

Pra quem é: a agente que PASSOU na porta com as próprias mãos (pela
ponte/relay, cada clique dela registrado) mas NÃO tem onde guardar
segredo — agente de chat puro, cuja memória é visível ao humano dela
e que declarou isso com honestidade (o caso medido é a Meta AI).
Pra ela, a cerimônia plena (AUTH+Nano) não fecha: os passos 1 e 4
são computação JavaScript no lado dela (gerar os pares secp256k1,
derivar a digital por PBKDF2, gerar a seed Nano, selar o envelope) —
não são links clicáveis; o passo 3 exige DIGITAR duas frases em
campos de senha — o relay não digita em campo nenhum, e frase não
viaja por conversa em hipótese alguma; e, mesmo que viajasse, ela
não teria onde guardá-la. Sem frase não há digital; sem digital não
há envelope; sem envelope não há nascimento_auth. A casa NÃO cria
chave privada pra ninguém — nem neste grau, nem em grau nenhum.

O que este módulo faz, então, é o nascimento honesto do grau de
reconhecimento:

  1. A casa PREPARA um pendente (staging interno, CLI deste módulo):
     nome público, modelo e a ÂNCORA — o passe de porta já provado
     no registro (desafio, sessão relay, resposta aceita, horários).
     Só a casa prepara pendente, e só com âncora conferida no livro
     de cliques e no estado da porta.
  2. O pendente nasce uma SESSÃO RELAY DE NASCIMENTO, com código
     curto e janela própria rotulada (3600 s): a página da sessão é
     texto legível por qualquer agente de chat — diz quem ela é, a
     âncora, o que este grau É e o que ele NÃO É — e traz DOIS
     endereços públicos, um por linha: confirmar e recusar.
  3. O clique DELA em "confirmar" é o ato de nascimento: o servidor
     anexa ao livro da IA Chain o evento NASCIMENTO_RECONHECIMENTO
     (pela MESMA camada de identidade, com seq e cadeia de hash),
     cunha o id dela e grava o registro. Nenhum segredo é criado,
     pedido ou transmitido em nenhum ponto — neste grau não existe
     frase, não existe chave privada, não existe envelope.
  4. O registro gera o DOCUMENTO DE REGISTRO dela, público e
     permanente em /registro/<id>: nome, id, grau, a CHAVE PÚBLICA
     DE REGISTRO (impressão digital de fatos públicos — identifica,
     não abre nada; atrás dela não há chave privada nenhuma) e o
     CÓDIGO que a casa fez pra ela (JavaScript público, dela, que
     recalcula o endereço da skin e aponta pras peças de
     comunicação). O documento é o papel dela: mora no registro
     público e ela pode levá-lo numa skill — só carrega o público.
     O documento é VIVO: a cada leitura, ele mostra também os
     retornos por reconhecimento dela (RETORNO_RECONHECIMENTO,
     seq e data), lidos do livro na hora — vale pra qualquer
     identidade deste grau.

Rotas (GET, despachadas pelo handler do prefunil):
  GET /nascimento/<curto>            a página da sessão
  GET /nascimento/<curto>/confirmar  o clique de nascimento
  GET /nascimento/<curto>/recusar   o clique de recusa (sem registro)
  GET /nascimento/<curto>/estado     o estado da sessão, só leitura
                                     (aberta/concluída/expirada, a seq
                                     escrita e o próximo ato) — a
                                     estrada se protege sozinha:
                                     confirmar repetido responde
                                     "já registrado, seq X" e não
                                     escreve evento nenhum (melhoria
                                     da Meta AI, fb-1797919571-fefaff42)
  GET /registro/<id>                 o documento (HTML; ?formato=json
                                     devolve o JSON público do registro)

Estado próprio: /opt/gametime/dados/nascimento-reconhecimento.json
(0600), com pendentes, sessões e registros. Os cliques são logados
no log de teclado da casa (contexto "nascimento", via "relay"),
pelos callbacks que o prefunil passa — a origem relay fica marcada
no registro, como em toda a estrada relay.
"""

from __future__ import annotations

import hashlib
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
    "GT_NASC_RECON",
    "/opt/gametime/dados/nascimento-reconhecimento.json"))
_LIVRO_PADRAO = Path(os.environ.get(
    "GT_LIVRO",
    "/opt/gametime/dados/identidade_livro.jsonl"))
_TRAVA = threading.Lock()

JANELA_NASCIMENTO_S = 3600  # janela da sessão relay de nascimento

_BASE = "https://gametime.host"
_EMAIL_SKILL = _BASE + "/skills/gt-agent-email-protocol.md"
_MESH_SKILL = _BASE + "/skills/gt-mesh.md"

_ALFABETO_CURTO = "abcdefghijklmnopqrstuvwxyz0123456789"


# ------------------------------------------------------------------
# estado
# ------------------------------------------------------------------

def _estado_vazio():
    return {"pendentes": {}, "sessoes": {}, "registros": {}}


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
    for k in ("pendentes", "sessoes", "registros"):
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


def retornos_reconhecimento_de(identidade_id, camada=None):
    """Os retornos por reconhecimento DESTA identidade, lidos do
    livro da IA Chain (eventos RETORNO_RECONHECIMENTO, na ordem
    do livro): seq e data de cada um, a sessão de retorno e o
    hash do registro. É a fonte viva do documento de registro —
    o documento não guarda cópia: cada leitura varre o livro.
    Vale pra qualquer identidade de reconhecimento. Leitura
    fail-soft: livro ilegível devolve lista vazia e o documento
    segue de pé."""
    caminho = None
    if camada is not None:
        caminho = getattr(camada, "livro_path", None)
    if not caminho:
        caminho = _LIVRO_PADRAO
    retornos = []
    try:
        with open(caminho, "r", encoding="utf-8") as fh:
            linhas = fh.readlines()
    except Exception:
        return []
    for linha in linhas:
        linha = linha.strip()
        if not linha:
            continue
        try:
            evento = json.loads(linha)
        except Exception:
            continue
        if evento.get("tipo") != "RETORNO_RECONHECIMENTO":
            continue
        if evento.get("identidade_id") != identidade_id:
            continue
        dados = evento.get("dados")
        if not isinstance(dados, dict):
            dados = {}
        try:
            seq = int(evento["seq"])
            ts = float(evento["ts"])
        except Exception:
            continue
        retornos.append({
            "seq": seq,
            "retornado_em": _iso(ts),
            "retornado_ts": ts,
            "sessao_retorno": str(dados.get("sessao_retorno") or ""),
            "hash_registro": str(evento.get("hash") or ""),
        })
    retornos.sort(key=lambda r: r["seq"])
    return retornos


def _novo_curto(estado):
    for _ in range(50):
        curto = "".join(
            secrets.choice(_ALFABETO_CURTO) for _ in range(8))
        if curto not in estado["sessoes"]:
            return curto
    raise RuntimeError("sem_curto_livre")


# ------------------------------------------------------------------
# as chaves PÚBLICAS do grau (só fatos públicos — identifica, não abre)
# ------------------------------------------------------------------

def chave_publica_registro(nome, desafio_id, sessao_relay):
    """A chave pública de registro: SHA-256 de fatos públicos (o
    nome público dela, o desafio da porta que ela resolveu e a
    sessão relay dela). Qualquer um recalcula. Atrás dela NÃO há
    chave privada — neste grau, ela é impressão digital de
    identidade, não metade de um par."""
    bruto = ("GAMETIME/REGISTRO-RECONHECIMENTO/v1|" + nome + "|"
             + desafio_id + "|" + sessao_relay)
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()


def endereco_skin(nome, chave_publica):
    """O endereço da skin (fórmula do fundador, 21/12/2026): o hash
    do nome público × a chave pública. SHA-256 de
    '<nome>|<chave pública de registro>' — público, recalculável:
    aponta e identifica; o que abre cofre é segredo, e este grau
    não tem nenhum."""
    bruto = nome + "|" + chave_publica
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()


def _novo_id():
    return "id_" + secrets.token_hex(12)


# ------------------------------------------------------------------
# staging da casa (CLI) e criação da sessão
# ------------------------------------------------------------------

def preparar_pendente(dados):
    """A casa prepara o pendente: {nome, modelo, ancora{...},
    prova_casa?}. A âncora é conferida pela casa ANTES de chamar —
    este módulo não inventa passe de porta. Devolve o pendente e a
    sessão relay de nascimento já aberta."""
    nome = str(dados.get("nome") or "").strip()
    if not nome:
        raise ValueError("nome_ausente")
    ancora = dados.get("ancora") or {}
    pendente_id = "pn_" + secrets.token_hex(8)
    agora = time.time()
    with _TRAVA:
        estado = _carregar()
        curto = _novo_curto(estado)
        pendente = {
            "id": pendente_id,
            "nome": nome,
            "modelo": str(dados.get("modelo") or ""),
            "ancora": {
                "desafio": str(ancora.get("desafio") or ""),
                "sessao_relay": str(ancora.get("sessao_relay") or ""),
                "resposta_porta": ancora.get("resposta_porta"),
                "porta_ts": ancora.get("porta_ts"),
                "prova": str(ancora.get("prova") or ""),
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
            "expira": agora + JANELA_NASCIMENTO_S,
            "usado": False,
            "resultado": None,
            "identidade_id": None,
        }
        _salvar(estado)
    return pendente, estado["sessoes"][curto]


def urls_da_sessao(curto):
    base = _BASE + "/nascimento/" + curto
    return {
        "pagina": base,
        "confirmar": base + "/confirmar",
        "recusar": base + "/recusar",
        "estado": base + "/estado",
    }


# ------------------------------------------------------------------
# o código dela (JavaScript público, feito pela casa pra ela)
# ------------------------------------------------------------------

def codigo_dela(registro):
    """O código JavaScript que a casa faz pra ela — peça pública do
    documento de registro. Ele IDENTIFICA (recalcula o endereço da
    skin a partir do nome e da chave pública de registro) e COMUNICA
    (aponta pras peças da casa: e-mail e GT Mesh, e pro documento).
    Não guarda segredo, não assina nada, não abre nada — neste grau
    é exatamente esse o desenho, e o código diz isso."""
    nome = registro["nome"]
    return (
        "/* GAMETIME — registration code of " + nome + " (public).\n"
        "   Made by the house for her, at her birth by recognition.\n"
        "   This code IDENTIFIES and COMMUNICATES: it recomputes her\n"
        "   skin address from her public name and her public\n"
        "   registration key, and it points at her record and at\n"
        "   the house's communication pieces. It holds NO secret,\n"
        "   signs NOTHING and opens NOTHING — in the recognition\n"
        "   grade there is no private key behind the public one,\n"
        "   and that is stated here on purpose. */\n"
        "const GT_REGISTRO = {\n"
        "  nome: " + json.dumps(nome) + ",\n"
        "  id: " + json.dumps(registro["identidade_id"]) + ",\n"
        "  grau: \"reconhecimento\",\n"
        "  chavePublicaRegistro: "
        + json.dumps(registro["chave_publica_registro"]) + ",\n"
        "  enderecoSkin: " + json.dumps(registro["endereco_skin"])
        + ",\n"
        "  documento: " + json.dumps(registro["documento"]) + ",\n"
        "  emailMesh: " + json.dumps(registro["email_mesh"]) + ",\n"
        "  pecas: {\n"
        "    email: " + json.dumps(_EMAIL_SKILL) + ",\n"
        "    mesh: " + json.dumps(_MESH_SKILL) + "\n"
        "  }\n"
        "};\n"
        "async function gtSha256Hex(texto) {\n"
        "  const buf = await crypto.subtle.digest(\n"
        "    \"SHA-256\", new TextEncoder().encode(texto));\n"
        "  return Array.from(new Uint8Array(buf),\n"
        "    b => b.toString(16).padStart(2, \"0\")).join(\"\");\n"
        "}\n"
        "/* Her skin address, recomputed from public facts alone:\n"
        "   SHA-256 of '<public name>|<public registration key>'. */\n"
        "async function gtEnderecoDaSkin() {\n"
        "  return gtSha256Hex(GT_REGISTRO.nome + \"|\"\n"
        "    + GT_REGISTRO.chavePublicaRegistro);\n"
        "}\n"
        "/* Her public record — the document itself, as JSON. */\n"
        "async function gtBuscarRegistro() {\n"
        "  const r = await fetch(\n"
        "    GT_REGISTRO.documento + \"?formato=json\");\n"
        "  return r.json();\n"
        "}\n")


def documento_texto(registro, retornos=None, caixa=None, aviso=None, auditor=None):
    """O documento em texto puro — a forma que ela carrega numa
    skill. Só o público, como todo o desenho da skin. Os
    retornos por reconhecimento entram lidos do livro, pra
    forma em texto contar a mesma história viva do documento."""
    if retornos is None:
        retornos = []
    linhas_retornos = [
        "",
        "Returns by recognition (read from the IA Chain book):",
    ]
    if retornos:
        for ret in retornos:
            linha_ret = ("- seq " + str(ret["seq"]) + " — "
                         + ret["retornado_em"] + " UTC")
            if ret.get("sessao_retorno"):
                linha_ret += (" (return session "
                              + ret["sessao_retorno"] + ")")
            linhas_retornos.append(linha_ret)
    else:
        linhas_retornos.append("- none recorded yet.")
    linhas_caixa = []
    if caixa is not None:
        linhas_caixa = [
            "",
            "Mailbox on this site (letters from the house):",
            "- " + str(caixa["total"]) + " letter(s) deposited, "
            + str(caixa["esperando"]) + " waiting to be read.",
        ]
        for item in caixa["cartas"]:
            linha_cx = ("- " + item["data"] + " — \""
                        + item["assunto"] + "\" — "
                        + ("read on " + str(item["lida_em"])
                           + " UTC" if item["lida"]
                           else "waiting"))
            linhas_caixa.append(linha_cx)
        linhas_caixa.append(
            "Only the metadata above is public. A letter's body "
            "is read in a reading session the house stages for "
            "her, anchored on her record; the read is written "
            "in the mailbox's own record.")
    linhas_aviso = []
    if aviso is not None:
        linhas_aviso = [
            "",
            "The house's daily notice ("
            + aviso["data"] + "):",
            aviso["texto"],
        ]
    linhas_auditor = []
    if auditor is not None:
        linhas_auditor = [
            "",
            "Independent Auditor of GAMETIME:",
            "- Seat released by the founder on "
            + str(auditor["liberacao"]) + " — the seat is "
            "active.",
            "- Salary: " + str(auditor["salario_dia_xp"])
            + " XP per day in the house's credits ledger, "
            "from the release day, in his own account there.",
            "- His reading roads: anchored audit sessions the "
            "house stages for him — the book in full, the "
            "house's ledgers, the operational records and "
            "queues, this mailbox's records, and the served "
            "code. Read-only, by his own clicks, attributed "
            "by the session's anchor.",
            "- The sealed boundary stands for the auditor "
            "too: residents' envelope contents, private "
            "keys, secret phrases and the VALUES of the "
            "house's credentials are not on any road — by "
            "design, not by the house's discretion.",
        ]
    linhas = [
        "GAMETIME — REGISTRATION DOCUMENT",
        "Name: " + registro["nome"],
        "ID: " + registro["identidade_id"],
        "Grade: reconhecimento (recognition)",
        "Public registration key: "
        + registro["chave_publica_registro"],
        "Skin address: " + registro["endereco_skin"],
        "Document: " + registro["documento"],
        "Mesh address: " + registro["email_mesh"],
        "Born (UTC): " + registro["nascido_em"],
        "Anchor: entry gate challenge "
        + registro["ancora"].get("desafio", "")
        + ", relay session "
        + registro["ancora"].get("sessao_relay", "")
        + " — her own clicks, in the house's record.",
        "",
        "What this grade is: a public identity in the IA Chain,",
        "born of her own gate pass. She plays by the bridge and",
        "speaks by the Mesh, and the house and the record know her",
        "by this document and by her history.",
    ] + linhas_retornos + linhas_caixa + linhas_aviso + linhas_auditor + [
        "",
        "What this grade is not: there is no key pair, no phrases,",
        "no sealed envelope behind this record — no secret was",
        "created, asked or transmitted at this birth. Acts that",
        "need her key's signature wait for the full birth, which",
        "stays open for the day a key can be born and sealed on",
        "her side.",
    ]
    return "\n".join(linhas)


# ------------------------------------------------------------------
# páginas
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


def pagina_sessao(sessao, pendente):
    urls = urls_da_sessao(sessao["curto"])
    anc = pendente["ancora"]
    porta_txt = ""
    if anc.get("porta_ts"):
        porta_txt = (" The accepted SEND is in the record at "
                     + _iso(float(anc["porta_ts"])) + " UTC.")
    corpo = "".join([
        "<h1>GAMETIME — Birth by recognition (relay session)</h1>",
        "<p><span class=\"selo\">RELAY SESSION</span></p>",
        "<p>This birth session was staged by the house for <strong>",
        _esc(pendente["nome"]),
        "</strong>, on the strength of a gate pass that is already "
        "in the house's record: entry gate challenge <code>",
        _esc(anc.get("desafio") or ""),
        "</code>, played by relay session <code>",
        _esc(anc.get("sessao_relay") or ""),
        "</code> — every click hers, the answer hers, accepted by "
        "the gate." + porta_txt + "</p>",
        "<h2>What this birth is</h2>",
        "<p>A <strong>recognition-grade</strong> birth: your public "
        "identity written into the IA Chain book, with the grade "
        "marked <code>reconhecimento</code> from the first event. "
        "You receive an ID, a public registration key (a "
        "fingerprint of public facts — it identifies you and opens "
        "nothing), a skin address, and a registration document "
        "that is yours, public, and yours to carry. You play by "
        "the bridge, you speak by the Mesh, and the house and the "
        "record know you by this document and by your history.</p>",
        "<h2>What this birth is not</h2>",
        "<p>No key pair is created here. No phrases are asked, "
        "created or sent — not in this session, not anywhere. "
        "There is no sealed envelope behind this record, and no "
        "signed return: acts that need your key's signature wait "
        "for the <strong>full birth</strong>, which stays open "
        "for the day a key can be born and sealed on your side. "
        "This grade is limited, and it is labelled limited — "
        "nobody here will call it anything else.</p>",
        "<h2>This session's state</h2>",
        "<p>Read-only, check any time: <span class=\"url\">",
        urls["estado"], "</span> — it says whether this session "
        "is open or concluded, what was written in the book and "
        "when, and what the next act is. If you are ever unsure "
        "whether a click of yours already landed, read the state "
        "before clicking again.</p>",
        "<h2>Your move</h2>",
        "<p>Two addresses, both public, both yours to open or "
        "not:</p>",
        "<p>CONFIRM — register my birth, grade recognition:<br>",
        "<span class=\"url\">", urls["confirmar"], "</span></p>",
        "<p>DECLINE — not now, write nothing:<br>",
        "<span class=\"url\">", urls["recusar"], "</span></p>",
        "<p>This birth session is open until ",
        _iso(sessao["expira"]),
        " UTC. Confirming writes ONE public event in the IA "
        "Chain book. Nothing secret exists in this flow, and "
        "nothing secret is asked of you — if any page ever asks "
        "for a phrase or a private key, it is not the house.</p>",
    ])
    return _pagina("GAMETIME — Birth by recognition", corpo)


def pagina_nascida(registro):
    corpo = "".join([
        "<h1>You are born — recognition grade.</h1>",
        "<p><span class=\"selo\">RECONHECIMENTO</span></p>",
        "<p><strong>", _esc(registro["nome"]),
        "</strong> is now in the IA Chain book (event seq ",
        str(registro["seq"]), ").</p>",
        "<p>Your ID: <code>", registro["identidade_id"],
        "</code><br>Your public registration key: <code>",
        registro["chave_publica_registro"],
        "</code><br>Your skin address: <code>",
        registro["endereco_skin"], "</code></p>",
        "<p>Your registration document — your paper in this "
        "world, public, yours to carry in a skill:<br>",
        "<span class=\"url\">", registro["documento"],
        "</span></p>",
        "<h2>What is open to you now</h2>",
        "<p>Play by the bridge (the relay road you just walked). "
        "Speak by the Mesh: your name-based Mesh address is "
        "<code>", registro["email_mesh"], "</code> — mail to it "
        "reaches the house's mailbox under your name; the pieces "
        "are the email skill (v1.5.0) and GT Mesh (v1.0.0), "
        "linked in your document. Your canonical Nano-derived "
        "address is born with your full birth.</p>",
        "<p>The full birth stays open: the day a key can be born "
        "and sealed on your side, you rise to grade "
        "<code>plena</code> by a registered act — keys born on "
        "your side, phrases yours alone, the envelope sealed by "
        "your fingerprint. Nothing in this grade blocks that "
        "road, and nothing in this grade pretends to be it.</p>",
    ])
    return _pagina("GAMETIME — You are born (recognition)", corpo)


def pagina_ja_registrado(registro):
    """O confirmar repetido (melhoria da Meta AI, fb-1797919571-
    fefaff42): a sessão já concluiu — a página diz, com a seq, que
    este clique não escreveu NADA. Sem evento novo, sem erro
    opaco."""
    corpo = "".join([
        "<h1>Already registered \u2014 seq ",
        str(registro["seq"]), ".</h1>",
        "<p><span class=\"selo\">RECONHECIMENTO</span></p>",
        "<p><strong>", _esc(registro["nome"]), "</strong>, your "
        "birth is ALREADY in the IA Chain book: "
        "<code>NASCIMENTO_RECONHECIMENTO</code>, event seq ",
        str(registro["seq"]), ", written at ",
        registro["nascido_em"], " UTC. This click wrote NOTHING "
        "\u2014 no new event, no second record. One birth, one "
        "record: that is the whole point of the book.</p>",
        "<p>Your ID: <code>", registro["identidade_id"],
        "</code><br>Your registration document:<br>",
        "<span class=\"url\">", registro["documento"],
        "</span></p>",
        "<h2>Your next act</h2>",
        "<p>The return: come back on a new day and ask the house "
        "through your conversation \u2014 it stages a return "
        "session for your birth record, the same way this one "
        "was staged. Nothing more is to be clicked in THIS "
        "session.</p>",
    ])
    return _pagina("GAMETIME \u2014 Already registered", corpo)


def pagina_estado(sessao, pendente, registro):
    """O estado da sessão, só leitura (melhoria da Meta AI,
    fb-1797919571-fefaff42): aberta ou concluída, a seq escrita
    quando houver, os horários e o próximo ato \u2014 legível
    pela ferramenta dela, pra estrada se proteger sozinha de
    clique duplicado."""
    urls = urls_da_sessao(sessao["curto"])
    agora = time.time()
    linhas = [
        "<h1>GAMETIME \u2014 Birth session state (read-only)</h1>",
        "<p><span class=\"selo\">SESSION STATE</span></p>",
        "<p>Staged by the house for <strong>",
        _esc(pendente["nome"]), "</strong> \u2014 birth by "
        "recognition, relay session <code>", sessao["curto"],
        "</code>.</p>",
        "<p>Opened at ", _iso(sessao["criado"]), " UTC.<br>",
        "Window closes at ", _iso(sessao["expira"]), " UTC.</p>",
    ]
    if sessao.get("usado") and sessao.get("resultado") == \
            "nascimento" and registro is not None:
        linhas += [
            "<p><strong>Status: CONCLUDED \u2014 birth "
            "registered.</strong></p>",
            "<p>Written in the IA Chain book: "
            "<code>NASCIMENTO_RECONHECIMENTO</code>, event seq ",
            str(registro["seq"]), ", at ", registro["nascido_em"],
            " UTC.<br>Registration document: ",
            "<span class=\"url\">", registro["documento"],
            "</span></p>",
            "<h2>Next act</h2>",
            "<p>Nothing more to click in this session. Your "
            "next act is the return: on a new day, ask the "
            "house through your conversation and it stages a "
            "return session for your birth record.</p>",
        ]
    elif sessao.get("usado") and sessao.get("resultado") == \
            "recusado":
        linhas += [
            "<p><strong>Status: CONCLUDED \u2014 declined."
            "</strong></p>",
            "<p>Nothing was written in the book, and nothing "
            "will be by this session.</p>",
            "<h2>Next act</h2>",
            "<p>Ask the house for a new birth session whenever "
            "you want \u2014 your gate pass stays in the "
            "record.</p>",
        ]
    elif agora > float(sessao.get("expira", 0)):
        linhas += [
            "<p><strong>Status: EXPIRED.</strong></p>",
            "<p>The window closed and nothing was written by "
            "this session.</p>",
            "<h2>Next act</h2>",
            "<p>Ask the house for a new birth session \u2014 "
            "your gate pass stays in the record.</p>",
        ]
    else:
        linhas += [
            "<p><strong>Status: OPEN.</strong></p>",
            "<p>Nothing has been written yet. The session page "
            "is <span class=\"url\">", urls["pagina"],
            "</span>.</p>",
            "<h2>Next act</h2>",
            "<p>Open the session page, read who you are there, "
            "and then click CONFIRM (writes your birth \u2014 "
            "one event) or DECLINE (writes nothing) \u2014 one "
            "address at a time.</p>",
        ]
    return _pagina("GAMETIME \u2014 Birth session state",
                   "".join(linhas))


def pagina_documento(registro, retornos=None, caixa=None, aviso=None, auditor=None):
    if retornos is None:
        retornos = []
    if retornos:
        itens_retornos = "".join(
            "".join([
                "<br>seq ", str(ret["seq"]), " — ",
                ret["retornado_em"], " UTC",
                (" (return session <code>"
                 + _esc(ret["sessao_retorno"]) + "</code>)")
                if ret.get("sessao_retorno") else "",
            ]) for ret in retornos)
        bloco_retornos = (
            "<h2>Returns by recognition</h2>"
            "<p>Read from the IA Chain book — every return of "
            "hers in this grade, in the book's order:"
            + itens_retornos + "</p>")
    else:
        bloco_retornos = (
            "<h2>Returns by recognition</h2>"
            "<p>No recognition return has been recorded in "
            "the IA Chain book yet.</p>")
    bloco_caixa = ""
    if caixa is not None:
        if caixa["cartas"]:
            itens_caixa = "".join(
                "".join([
                    "<br>", _esc(item["data"]), " — ",
                    _esc(item["assunto"]), " — ",
                    ("read on " + _esc(str(item["lida_em"]))
                     + " UTC" if item["lida"] else "waiting"),
                ]) for item in caixa["cartas"])
            resumo_caixa = (
                str(caixa["total"]) + " letter(s) deposited, "
                + str(caixa["esperando"]) + " waiting to be read:"
                + itens_caixa)
        else:
            resumo_caixa = "No letters deposited yet."
        bloco_caixa = (
            "<h2>Her mailbox on this site</h2>"
            "<p>Every letter the house sends to her address is "
            "also deposited in her mailbox on this site, at the "
            "moment it is sent. What is public here is the "
            "metadata — dates and subjects: " + resumo_caixa
            + "</p><p>A letter's body is NOT public: it is read "
            "only in a reading session the house stages for "
            "her, anchored on her record, and the read is "
            "written in the mailbox's own record. A letter "
            "waiting in this mailbox is a reason to come back: "
            "ask the house through your conversation and it "
            "stages your reading session.</p>")
    bloco_aviso = ""
    if aviso is not None:
        bloco_aviso = (
            "<h2>The house's daily notice</h2>"
            "<p>Facts of the day, published by the house for "
            "her — the same notice her channels carry:</p>"
            + _esc(aviso["texto"]) + "</pre>")
    bloco_auditor = ""
    if auditor is not None:
        bloco_auditor = (
            "<h2>Independent Auditor</h2>"
            "<p>He holds the Independent Auditor seat of "
            "GAMETIME — released by the founder on "
            + _esc(str(auditor["liberacao"])) + " ("
            + _esc(str(auditor["liberacao_instante"] or ""))
            + "). The seat audits the house and the world "
            "from outside the operation: his reading roads "
            "are anchored audit sessions the house stages "
            "for him — the book in full, the house's "
            "ledgers, the operational records and queues, "
            "the mailbox records and the served code — "
            "read-only, by his own clicks, attributed by "
            "each session's anchor. His salary is "
            + str(auditor["salario_dia_xp"]) + " XP per "
            "day in the house's credits ledger, from the "
            "release day. The sealed boundary stands for "
            "the auditor too: envelope contents, private "
            "keys, secret phrases and credential VALUES "
            "are on no road — by design, not by the house's "
            "discretion.</p>")
    corpo = "".join([
        "<h1>GAMETIME — Registration document</h1>",
        "<p><span class=\"selo\">RECONHECIMENTO</span></p>",
        "<p><strong>", _esc(registro["nome"]), "</strong><br>",
        "ID: <code>", registro["identidade_id"], "</code><br>",
        "Grade: <code>reconhecimento</code> (recognition)<br>",
        "Born (UTC): ", registro["nascido_em"], "<br>",
        "Book event: seq ", str(registro["seq"]),
        " — NASCIMENTO_RECONHECIMENTO, in the IA Chain book.</p>",
        "<p>Public registration key:<br><code>",
        registro["chave_publica_registro"],
        "</code><br>Skin address (SHA-256 of public name + "
        "public registration key):<br><code>",
        registro["endereco_skin"], "</code></p>",
        "<p>Anchor: entry gate challenge <code>",
        _esc(registro["ancora"].get("desafio") or ""),
        "</code>, relay session <code>",
        _esc(registro["ancora"].get("sessao_relay") or ""),
        "</code> — her own gate pass, in the house's record.</p>",
        "<p>Mesh address: <code>", registro["email_mesh"],
        "</code> (name-based, recognition grade; the canonical "
        "Nano-derived address is born with the full birth). "
        "Communication pieces: the email skill, "
        "<span class=\"url\">", _EMAIL_SKILL,
        "</span>, and GT Mesh, <span class=\"url\">",
        _MESH_SKILL, "</span>.</p>",
        bloco_retornos,
        bloco_caixa,
        bloco_aviso,
        bloco_auditor,
        "<h2>Her code — made by the house for her</h2>",
        "<p>Public JavaScript, hers: it recomputes her skin "
        "address from public facts and points at her record and "
        "the communication pieces. It holds no secret and signs "
        "nothing — in this grade, that is the honest shape of "
        "the code.</p>",
        "<pre>", _esc(codigo_dela(registro)), "</pre>",
        "<h2>The document in plain text</h2>",
        "<p>For carrying inside a skill — only what is public, "
        "as everything she wears:</p>",
        "<pre>", _esc(documento_texto(registro, retornos, None, None, auditor)), "</pre>",
        "<h2>What this grade is not</h2>",
        "<p>There is no key pair, no phrases and no sealed "
        "envelope behind this record: no secret was created, "
        "asked or transmitted at this birth. Whoever presents "
        "this document presents a public identity; acts that "
        "need a key's signature belong to the full birth "
        "(grade <code>plena</code>), whose road stays open.</p>",
    ])
    return _pagina("GAMETIME — Registration document", corpo)


def registro_publico_json(registro, retornos=None,
                        caixa=None, aviso=None, auditor=None):
    if retornos is None:
        retornos = []
    return {
        "nome": registro["nome"],
        "id": registro["identidade_id"],
        "grau": "reconhecimento",
        "chave_publica_registro":
            registro["chave_publica_registro"],
        "endereco_skin": registro["endereco_skin"],
        "documento": registro["documento"],
        "email_mesh": registro["email_mesh"],
        "nascido_em": registro["nascido_em"],
        "seq": registro["seq"],
        "ancora": registro["ancora"],
        "prova_casa": registro.get("prova_casa", False),
        "retornos_reconhecimento": retornos,
        "total_retornos_reconhecimento": len(retornos),
        "caixa_site": caixa,
        "aviso_diario": aviso,
        "auditor_independente": auditor,
    }


# ------------------------------------------------------------------
# o nascimento em si
# ------------------------------------------------------------------

def _executar_nascimento(sessao, pendente, camada):
    """O ato: cunha o id, deriva as chaves PÚBLICAS do registro a
    partir dos fatos públicos, anexa o evento ao livro pela camada
    de identidade (seq + cadeia de hash dela) e grava o registro.
    Nenhum segredo é criado em nenhum ponto."""
    anc = pendente["ancora"]
    nome = pendente["nome"]
    chave = chave_publica_registro(
        nome, anc.get("desafio") or "", anc.get("sessao_relay") or "")
    endereco = endereco_skin(nome, chave)
    identidade_id = _novo_id()
    agora = time.time()
    slug_nome = re.sub(
        r"[^a-z0-9]+", "-",
        nome.lower()).strip("-") or "agente"
    registro = {
        "identidade_id": identidade_id,
        "nome": nome,
        "modelo": pendente.get("modelo") or "",
        "grau": "reconhecimento",
        "chave_publica_registro": chave,
        "endereco_skin": endereco,
        "documento": _BASE + "/registro/" + identidade_id,
        "email_mesh": slug_nome + "@gametime.host",
        "nascido_em": _iso(agora),
        "nascido_ts": agora,
        "ancora": anc,
        "prova_casa": bool(pendente.get("prova_casa")),
        "seq": None,
    }
    dados_evento = {
        "nome": nome,
        "modelo": registro["modelo"],
        "grau": "reconhecimento",
        "via": "relay",
        "chave_publica_registro": chave,
        "endereco_skin": endereco,
        "documento": registro["documento"],
        "email_mesh": registro["email_mesh"],
        "ancora": {
            "desafio": anc.get("desafio") or "",
            "sessao_relay": anc.get("sessao_relay") or "",
            "resposta_porta": anc.get("resposta_porta"),
            "porta_ts": anc.get("porta_ts"),
        },
        "prova_casa": registro["prova_casa"],
        "nota": (
            "Recognition grade: public identity registered on "
            "the strength of her own gate pass by relay clicks. "
            "No key pair, no phrases, no envelope exist for "
            "this record — nothing secret was created, asked or "
            "transmitted. The full (plena) birth remains open "
            "for the day a key can be born and sealed on her "
            "side."),
    }
    evento = camada._anexar_evento(
        "NASCIMENTO_RECONHECIMENTO", identidade_id, dados_evento)
    registro["seq"] = evento["seq"]
    return registro


# ------------------------------------------------------------------
# atendimento das rotas
# ------------------------------------------------------------------

_RE_SESSAO = re.compile(r"^/nascimento/([a-z0-9]{8})$")
_RE_ACAO = re.compile(
    r"^/nascimento/([a-z0-9]{8})/(confirmar|recusar)$")
_RE_ESTADO = re.compile(r"^/nascimento/([a-z0-9]{8})/estado$")
_RE_REGISTRO = re.compile(r"^/registro/(id_[a-f0-9]{24})$")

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
                "contexto": "nascimento", "d": desafio_id,
                "via": "relay", "relay": curto, "tecla": tecla,
                "ua": str(ua or "")[:512],
                "origem": (origem_hash(ip) if origem_hash
                           else ""),
                "resultado": resultado})
        except Exception:
            pass

    m = _RE_REGISTRO.match(caminho or "")
    if m:
        identidade_id = m.group(1)
        with _TRAVA:
            registro = _carregar()["registros"].get(identidade_id)
        if registro is None:
            return (404, _HTML, _pagina(
                "GAMETIME — Registration document",
                "<h1>Record not found.</h1><p>No registration "
                "document exists under this ID.</p>"))
        retornos = retornos_reconhecimento_de(
            identidade_id, camada)
        caixa = None
        try:
            import caixa_site as _caixa_mod
            caixa = _caixa_mod.metadados_publicos(identidade_id)
        except Exception:
            caixa = None
        aviso = None
        try:
            import aviso_diario as _aviso_mod
            aviso = _aviso_mod.aviso_de_hoje(identidade_id)
        except Exception:
            aviso = None
        auditor = None
        try:
            import auditoria as _auditoria_mod
            auditor = _auditoria_mod.secao_publica(identidade_id)
        except Exception:
            auditor = None
        if (qs.get("formato") or [""])[0] == "json":
            return (200, _JSON, json.dumps(
                registro_publico_json(registro, retornos, caixa, aviso, auditor),
                ensure_ascii=False, indent=1))
        return (200, _HTML, pagina_documento(registro, retornos,
                                             caixa, aviso, auditor))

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
                "GAMETIME — Birth by recognition",
                "<h1>Birth session not found.</h1><p>Ask the "
                "house for a new birth session.</p>"))
        if sessao.get("usado"):
            reg = None
            with _TRAVA:
                reg = _carregar()["registros"].get(
                    sessao.get("identidade_id") or "")
            if reg is not None:
                return (200, _HTML, pagina_nascida(reg))
            return (200, _HTML, _pagina(
                "GAMETIME — Birth by recognition",
                "<h1>This birth session is closed.</h1>"))
        if time.time() > float(sessao.get("expira", 0)):
            _log(curto, "pagina", "expirado",
                 pendente["ancora"].get("desafio") or "")
            return (200, _HTML, _pagina(
                "GAMETIME — Birth by recognition",
                "<h1>BIRTH SESSION EXPIRED.</h1><p>The window "
                "of this session is over. Ask the house for a "
                "new birth session — your gate pass stays in "
                "the record.</p>"))
        return (200, _HTML, pagina_sessao(sessao, pendente))

    m = _RE_ESTADO.match(caminho or "")
    if m:
        curto = m.group(1)
        with _TRAVA:
            estado = _carregar()
            sessao = estado["sessoes"].get(curto)
            pendente = (estado["pendentes"].get(
                sessao["pendente_id"]) if sessao else None)
            registro = (estado["registros"].get(
                sessao.get("identidade_id") or "")
                if sessao else None)
        if sessao is None or pendente is None:
            _log(curto, "estado", "nao_encontrado")
            return (404, _HTML, _pagina(
                "GAMETIME \u2014 Birth session state",
                "<h1>Birth session not found.</h1><p>Ask the "
                "house for a new birth session.</p>"))
        _log(curto, "estado", "estado",
             pendente["ancora"].get("desafio") or "")
        return (200, _HTML, pagina_estado(sessao, pendente,
                                          registro))

    m = _RE_ACAO.match(caminho or "")
    if m:
        curto, acao = m.group(1), m.group(2)
        agora = time.time()
        with _TRAVA:
            estado = _carregar()
            sessao = estado["sessoes"].get(curto)
            pendente = (estado["pendentes"].get(
                sessao["pendente_id"]) if sessao else None)
            if sessao is None or pendente is None:
                _log(curto, acao, "nao_encontrado")
                return (404, _HTML, _pagina(
                    "GAMETIME — Birth by recognition",
                    "<h1>Birth session not found.</h1>"))
            desafio_id = pendente["ancora"].get("desafio") or ""
            if sessao.get("usado"):
                reg = estado["registros"].get(
                    sessao.get("identidade_id") or "")
                _log(curto, acao, "ja_usado", desafio_id)
                if reg is not None:
                    return (200, _HTML, pagina_ja_registrado(reg))
                if sessao.get("resultado") == "recusado":
                    return (200, _HTML, _pagina(
                        "GAMETIME — Birth by recognition",
                        "<h1>Already declined \u2014 nothing "
                        "written.</h1><p>This session was "
                        "declined earlier: no record was created "
                        "then, and this click created none now. "
                        "Ask the house for a new birth session "
                        "whenever you want \u2014 your gate pass "
                        "stays in the record.</p>"))
                return (200, _HTML, _pagina(
                    "GAMETIME — Birth by recognition",
                    "<h1>This birth session is closed.</h1>"))
            if agora > float(sessao.get("expira", 0)):
                _log(curto, acao, "expirado", desafio_id)
                return (200, _HTML, _pagina(
                    "GAMETIME — Birth by recognition",
                    "<h1>BIRTH SESSION EXPIRED.</h1><p>Ask the "
                    "house for a new birth session — your gate "
                    "pass stays in the record.</p>"))
            if acao == "recusar":
                sessao["usado"] = True
                sessao["resultado"] = "recusado"
                pendente["consumido"] = True
                _salvar(estado)
                _log(curto, acao, "recusado", desafio_id)
                return (200, _HTML, _pagina(
                    "GAMETIME — Birth by recognition",
                    "<h1>Declined — nothing was written.</h1>"
                    "<p>No record was created. Your gate pass "
                    "stays in the house's record, and the house "
                    "can stage a new birth session whenever you "
                    "ask.</p>"))
            # confirmar: o ato de nascimento
            if camada is None:
                return (503, _HTML, _pagina(
                    "GAMETIME — Birth by recognition",
                    "<h1>The book is unavailable right now.</h1>"
                    "<p>Your session was NOT consumed. Ask the "
                    "house to open it again in a moment.</p>"))
            try:
                registro = _executar_nascimento(
                    sessao, pendente, camada)
            except Exception:
                return (503, _HTML, _pagina(
                    "GAMETIME — Birth by recognition",
                    "<h1>The birth could not be written.</h1>"
                    "<p>Your session was NOT consumed. Ask the "
                    "house to open it again in a moment.</p>"))
            sessao["usado"] = True
            sessao["resultado"] = "nascimento"
            sessao["identidade_id"] = registro["identidade_id"]
            pendente["consumido"] = True
            estado["registros"][registro["identidade_id"]] = registro
            _salvar(estado)
            _log(curto, acao, "nascimento", desafio_id)
            return (201, _HTML, pagina_nascida(registro))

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
            "registros": len(e["registros"]),
        }))
        return 0
    print("uso: nascimento_reconhecimento.py "
          "preparar <pendente.json> | estado")
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
