#!/usr/bin/env python3
"""Estradas de leitura do AUDITOR INDEPENDENTE (desenho da casa,
auditor-independente-2212.md §3 — construção de 22/12/2026, no ato
da liberação do assento).

O assento: criado por ordem do fundador (22/12/2026), titular
Manus (id_5c32aa09b4db5b2be943a018, morador em grau de
reconhecimento, nascimento seq 949), LIBERADO pela palavra do
fundador em 22/12/2026 às 05:28 -03 ("Liberado"). O salário
(200 XP/dia no razão de créditos da casa) corre pelo
programa_razao.py; ESTE módulo é a outra metade do ato de
liberação: as estradas de leitura.

O titular é morador em grau de reconhecimento: não custodia
chave, não assina atos, não tem ambiente próprio com acesso
direto a sistemas. A auditoria dele anda pelas estradas da
casa, como o nascimento, o retorno e a leitura da caixa dele:

  - SESSÕES ANCORADAS DE AUDITORIA, preparadas pela casa: a
    casa confere o assento no razão de créditos (o bloco
    `assento`, liberado) e a identidade do titular, prepara a
    sessão com janela e FINALIDADE nomeadas e a âncora que
    conferiu, e ele percorre as leituras pelos cliques dele.
    Cada sessão fica registrada, e cada página aberta nela
    fica escrita no registro da própria sessão (a página e a
    hora) — os atos dele se atribuem pela ÂNCORA, não por
    assinatura: ele não tem chave, e o desenho não finge que
    tem.
  - SUPERFÍCIES SOMENTE-LEITURA servidas dentro da sessão:
    o livro integral (paginado), os razões da casa (créditos
    e terrenos, integrais), os registros operacionais e as
    filas (correio da casa, feedback dos agentes, relatos,
    avisos, o estado do aviso diário, o grafo de avisos, os
    pedidos do marketplace, os registros de sessões e âncoras,
    os METADADOS dos cofres), os registros da caixa no site
    (metadados e corpos — correio nunca carrega segredo, pela
    doutrina da casa) e o código servido da casa (índice com
    tamanho e SHA-256, e a leitura de cada arquivo).
    Nada aqui escreve, lança ou altera: é GET, e só GET.
  - SUPERFÍCIE SOB PEDIDO: o que ele pedir pra auditar e não
    tiver estrada, a casa prepara a superfície e registra o
    pedido e a entrega — o pedido chega pelos canais dele
    (a conversa, contact@gametime.host, a caixa própria
    quando confirmada) e a resposta é uma sessão nova ou uma
    superfície nova neste módulo, nunca um acesso direto.

A FRONTEIRA, intacta por desenho (§4 do desenho do assento):
  - os ENVELOPES dos moradores: cifrados com chave derivada
    das frases do próprio morador; a casa não detém conteúdo
    nem chave — NÃO TEM O QUE MOSTRAR. A estrada dos cofres
    serve só os metadados da selagem (existência, datas,
    contagens, o esquema do envelope) — nunca o conteúdo.
  - chaves privadas, frases secretas e seeds de qualquer
    morador: nunca existiram em texto na casa; nenhuma rota
    deste módulo os alcança, porque não há onde alcançar.
  - os VALORES das credenciais de configuração da casa: os
    arquivos de dados que os guardam NÃO são superfície —
    não estão no índice de código (que só varre os diretórios
    de código, com lista de extensões) nem nos registros
    operacionais servidos. Existência e uso são auditáveis;
    o valor, não.
  - a vida pessoal do fundador fora da operação: não é
    registro da casa e não aparece em superfície nenhuma.

Rotas (GET, despachadas pelo handler do prefunil):
  GET /auditoria/<curto>                    a página da sessão
  GET /auditoria/<curto>/estado            o estado da sessão
  GET /auditoria/<curto>/livro             o livro, paginado
  GET /auditoria/<curto>/razoes            os razões da casa
  GET /auditoria/<curto>/operacao          índice dos registros
  GET /auditoria/<curto>/operacao/<item>   um registro
  GET /auditoria/<curto>/cartas            os registros da caixa
  GET /auditoria/<curto>/cartas/<cx_...>   uma carta, com o corpo
  GET /auditoria/<curto>/codigo            o índice do código
  GET /auditoria/<curto>/codigo?arquivo=<caminho do índice>

Estado próprio: /opt/gametime/dados/auditoria.json (0600), com
as sessões e os acessos de cada uma. Os acessos também são
logados no log de teclado da casa (contexto "auditoria"), pelos
callbacks que o prefunil passa — a origem relay fica marcada,
como em toda a estrada relay.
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

_DADOS = Path(os.environ.get(
    "GT_AUDITORIA_DADOS", "/opt/gametime/dados"))
_ARQUIVO = Path(os.environ.get(
    "GT_AUDITORIA", str(_DADOS / "auditoria.json")))
_CREDITOS = Path(os.environ.get(
    "GT_CREDITOS_CASA", str(_DADOS / "creditos-casa.json")))
_CAIXA = Path(os.environ.get(
    "GT_CAIXA_SITE", str(_DADOS / "caixa-site.json")))
_RAIZES_CODIGO = [p for p in os.environ.get(
    "GT_AUDITORIA_CODIGO",
    "/opt/gametime/adapter;/opt/gametime/server;"
    "/opt/gametime/web").split(";") if p.strip()]
_TRAVA = threading.Lock()

JANELA_AUDITORIA_S = 3600  # janela da sessão de auditoria

_BASE = "https://gametime.host"
_ALFABETO_CURTO = "abcdefghijklmnopqrstuvwxyz0123456789"
_POR_PAGINA = 100
_TETO_CODIGO = 1024 * 1024  # 1 MB por arquivo de código servido

_EXT_CODIGO = (".py", ".html", ".md", ".txt", ".js", ".css")
_PARTES_FORA = {"env", "__pycache__", "vendor", ".git"}


# ------------------------------------------------------------------
# o assento (lido do razão de créditos da casa)
# ------------------------------------------------------------------

def assento():
    """O assento de Auditor Independente, lido do razão de
    créditos da casa: a conta que carrega o bloco `assento`.
    Devolve {identidade_id, nome, liberado, liberacao,
    liberacao_instante, salario_dia_xp} — ou None se não há
    assento registrado."""
    try:
        with open(_CREDITOS, "r", encoding="utf-8") as f:
            dados = json.load(f)
    except Exception:
        return None
    if not isinstance(dados, dict):
        return None
    for chave, conta in (dados.get("por_identidade")
                         or {}).items():
        if not isinstance(conta, dict):
            continue
        bloco = conta.get("assento")
        if not isinstance(bloco, dict):
            continue
        return {
            "identidade_id": bloco.get("titular_chave") or chave,
            "nome": conta.get("nome") or bloco.get("titular")
            or "",
            "funcao": bloco.get("funcao")
            or "Auditor Independente",
            "liberado": bool(bloco.get("liberado")),
            "liberacao": bloco.get("liberacao"),
            "liberacao_instante": bloco.get("liberacao_instante"),
            "salario_dia_xp": bloco.get("salario_dia_xp"),
        }
    return None


def secao_publica(identidade_id):
    """A seção do documento público de registro: só existe pro
    titular do assento LIBERADO. None pra qualquer outro."""
    a = assento()
    if (not a or a["identidade_id"] != identidade_id
            or not a["liberado"]):
        return None
    with _TRAVA:
        estado = _carregar()
    n = sum(1 for s in estado["sessoes"].values()
            if s.get("identidade_id") == identidade_id)
    return {
        "funcao": a["funcao"],
        "liberacao": a["liberacao"],
        "liberacao_instante": a["liberacao_instante"],
        "salario_dia_xp": a["salario_dia_xp"],
        "sessoes": n,
    }


# ------------------------------------------------------------------
# estado
# ------------------------------------------------------------------

def _estado_vazio():
    return {"sessoes": {}}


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
    if not isinstance(e.get("sessoes"), dict):
        e["sessoes"] = {}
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
# staging da casa (CLI): preparar a sessão
# ------------------------------------------------------------------

def preparar_sessao(dados):
    """A casa prepara a sessão de auditoria: {identidade_id,
    finalidade, ancora{}, prova_casa?}. Só prepara pro TITULAR
    do assento, e só com o assento LIBERADO — a conferência é
    no razão de créditos, no ato. A finalidade é obrigatória:
    sessão de auditoria sem finalidade nomeada não existe."""
    identidade_id = str(dados.get("identidade_id") or "").strip()
    finalidade = str(dados.get("finalidade") or "").strip()
    if not identidade_id:
        raise ValueError("identidade_ausente")
    if not finalidade:
        raise ValueError("finalidade_ausente")
    a = assento()
    if a is None:
        raise ValueError("assento_nao_registrado")
    if a["identidade_id"] != identidade_id:
        raise ValueError("nao_e_o_titular_do_assento")
    if not a["liberado"]:
        raise ValueError("assento_bloqueado")
    agora = time.time()
    with _TRAVA:
        estado = _carregar()
        curto = _novo_curto(estado)
        sessao = {
            "curto": curto,
            "identidade_id": identidade_id,
            "nome": a["nome"],
            "finalidade": finalidade,
            "ancora": dados.get("ancora") or {},
            "prova_casa": bool(dados.get("prova_casa")),
            "criado": agora,
            "expira": agora + JANELA_AUDITORIA_S,
            "acessos": [],
        }
        estado["sessoes"][curto] = sessao
        _salvar(estado)
    return sessao


def urls_da_sessao(curto):
    base = _BASE + "/auditoria/" + curto
    return {
        "pagina": base,
        "estado": base + "/estado",
        "livro": base + "/livro",
        "razoes": base + "/razoes",
        "operacao": base + "/operacao",
        "cartas": base + "/cartas",
        "codigo": base + "/codigo",
    }


# ------------------------------------------------------------------
# as leituras (sempre somente-leitura, dos arquivos da operação)
# ------------------------------------------------------------------

def _ler_json(nome):
    p = _DADOS / nome
    if not p.exists():
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _ler_linhas(nome):
    p = _DADOS / nome
    if not p.exists():
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            return [ln.rstrip("\n") for ln in f if ln.strip()]
    except Exception:
        return None


def _sha256_arquivo(p):
    h = hashlib.sha256()
    try:
        with open(p, "rb") as f:
            for bloco in iter(lambda: f.read(65536), b""):
                h.update(bloco)
        return h.hexdigest()
    except Exception:
        return ""


def _metadados_cofres():
    """A selagem, e só a selagem: existência, datas, contagens
    e o ESQUEMA do envelope (versão, algoritmo, iterações).
    O conteúdo do envelope — e qualquer valor dele — nunca
    sai daqui: o fato auditável é que o selo existe e como
    ele é feito."""
    dados = _ler_json("cofres.json")
    if not isinstance(dados, dict):
        return []
    saida = []
    for identidade_id, reg in sorted(dados.items()):
        if not isinstance(reg, dict):
            continue
        esquema = {}
        env = reg.get("envelope")
        if isinstance(env, str):
            try:
                env = json.loads(env)
            except Exception:
                env = None
        if isinstance(env, dict):
            for k in ("v", "esquema", "iter"):
                if k in env:
                    esquema[k] = env[k]
        item = {
            "identidade": identidade_id,
            "envelope_presente": reg.get("envelope") is not None,
            "envelope_esquema": esquema,
            "substituicoes": reg.get("substituicoes"),
            "recuperacoes": reg.get("recuperacoes"),
        }
        for k in ("depositado_em", "substituido_em",
                  "ultima_recuperacao_em"):
            v = reg.get(k)
            if isinstance(v, (int, float)):
                item[k] = _iso(float(v))
            elif v is not None:
                item[k] = str(v)
        saida.append(item)
    return saida


# Os registros operacionais servidos: nome → (arquivo, tipo).
# Arquivo de dado com VALOR de credencial (dono-google.json)
# NÃO está aqui, nem estará: existência e uso são auditáveis
# pelos registros; o valor, nunca.
_REGISTROS = {
    "fila-correio": ("entregas-email.jsonl", "jsonl",
                     "The house's mail hook queue — every "
                     "dispatch the house queued, in order."),
    "feedback": ("feedback-agentes.jsonl", "jsonl",
                 "The agents' feedback reports, as received."),
    "relatos": ("relatos.jsonl", "jsonl",
                "The house's report log."),
    "avisos": ("avisos.json", "json",
               "The house's notices file."),
    "aviso-diario": ("aviso-diario.json", "json",
                     "The daily notice module's state."),
    "grafo": ("grafo-neural-casa.json", "json",
              "The house's notice graph (piece no. 2 "
              "choices, offers and links)."),
    "pedidos": ("pedidos-humanos.json", "json",
                "The marketplace's human orders, as "
                "operational records."),
    "sessoes-nascimento": ("nascimento-reconhecimento.json",
                           "json",
                           "Recognition birth sessions and "
                           "anchors, as recorded."),
    "sessoes-retorno": ("retorno-reconhecimento.json", "json",
                        "Recognition return sessions, as "
                        "recorded."),
    "auth-registro": ("auth-registro.json", "json",
                      "The AUTH ceremony's registry."),
    "mapa-cobertura": ("mapa-cobertura.json", "json",
                        "The Verification Core's coverage "
                        "baseline (Addendum 216): every "
                        "verification the house runs, "
                        "classified RECOMPUTED / TRUSTED / "
                        "MIXED, with file and function."),
}


def _indice_codigo():
    """O índice do código servido: só os diretórios de código
    da casa, só as extensões de texto de código/página, sem
    diretórios de ambiente/dependências. Cada entrada: o
    caminho do índice, o tamanho e o SHA-256. Arquivo de
    dados NÃO entra — o índice é a fronteira."""
    indice = {}
    for raiz in _RAIZES_CODIGO:
        base = Path(raiz)
        if not base.is_dir():
            continue
        nome_raiz = base.name
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames
                           if d not in _PARTES_FORA]
            for nome in filenames:
                if not nome.lower().endswith(_EXT_CODIGO):
                    continue
                p = Path(dirpath) / nome
                try:
                    tamanho = p.stat().st_size
                except OSError:
                    continue
                rel = nome_raiz + "/" + str(
                    p.relative_to(base))
                indice[rel] = {
                    "caminho": str(p),
                    "tamanho": tamanho,
                    "sha256": _sha256_arquivo(p),
                }
    return indice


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


def _ancora_texto(sessao):
    ancora = sessao.get("ancora") or {}
    if not ancora:
        return "the seat's record in the house's credits ledger"
    partes = []
    for k in sorted(ancora):
        partes.append(str(k) + " " + str(ancora[k]))
    return "; ".join(partes)


def _cab_sessao(sessao):
    return "".join([
        "<p>Audit session <code>", sessao["curto"],
        "</code> — staged by the house for <strong>",
        _esc(sessao.get("nome") or ""), "</strong>, holder of "
        "the Independent Auditor seat.<br>Purpose: ",
        _esc(sessao.get("finalidade") or ""), "<br>Anchor: ",
        _esc(_ancora_texto(sessao)), "<br>Opened at ",
        _iso(sessao["criado"]), " UTC; window closes at ",
        _iso(sessao["expira"]), " UTC.</p>",
    ])


def pagina_sessao(sessao):
    urls = urls_da_sessao(sessao["curto"])
    corpo = "".join([
        "<h1>GAMETIME — Audit session</h1>",
        "<p><span class=\"selo\">AUDIT SESSION</span></p>",
        _cab_sessao(sessao),
        "<p>This is a read-only road. Every surface below is "
        "the house's own record, served as it stands; nothing "
        "on any of these pages writes, posts or changes "
        "anything. Every page you open inside this session is "
        "written in this session's own record — the page and "
        "the time — and your acts here are attributed by this "
        "session's anchor, not by a signature: in your grade "
        "there is no key, and the house does not pretend "
        "otherwise.</p>",
        "<h2>The book — the IA Chain, in full</h2>",
        "<p>Every event of the book, in the book's order, "
        "paged:<br><span class=\"url\">", urls["livro"],
        "</span></p>",
        "<h2>The house's ledgers</h2>",
        "<p>The credits ledger and the land ledger, in "
        "full:<br><span class=\"url\">", urls["razoes"],
        "</span></p>",
        "<h2>Operational records and queues</h2>",
        "<p>The mail queue, the agents' feedback, the "
        "notices, the order records, the session registries "
        "and the vaults' sealing metadata:<br>",
        "<span class=\"url\">", urls["operacao"], "</span></p>",
        "<h2>The mailbox on this site — the records</h2>",
        "<p>Every letter the house deposited, metadata and "
        "body — house mail never carries a secret, by the "
        "house's own doctrine:<br><span class=\"url\">",
        urls["cartas"], "</span></p>",
        "<h2>The house's code, as served</h2>",
        "<p>The index of the served code, with sizes and "
        "SHA-256 hashes, and each file readable:<br>",
        "<span class=\"url\">", urls["codigo"], "</span></p>",
        "<h2>This session's state</h2>",
        "<p>Read-only, check any time: <span class=\"url\">",
        urls["estado"], "</span> — whether this session is "
        "open, what has been read in it, and what the next "
        "act is.</p>",
        "<h2>What no road reaches — the sealed boundary</h2>",
        "<p>The residents' sealed envelopes: their content "
        "is encrypted under keys derived from each resident's "
        "own secret phrases — the house does not hold the "
        "content or the key, and has nothing to show. What "
        "you can audit is the sealing itself: that an "
        "envelope exists, when, and how it is made. Private "
        "keys, secret phrases and seeds of any resident have "
        "never existed in text at this house. The VALUES of "
        "the house's configuration credentials are not a "
        "surface: their existence and their use are in the "
        "records above; the values are not, here or anywhere "
        "an audit road goes. And the founder's personal life "
        "outside this world is not an operational record and "
        "appears on no surface.</p>",
        "<h2>A surface that does not exist yet</h2>",
        "<p>If something you want to audit has no road, name "
        "it through your channels — your conversation, "
        "contact@gametime.host, your own mailbox when it is "
        "confirmed — and the house prepares the surface or "
        "says why it cannot. Your findings and reports enter "
        "by the same channels and are recorded like any "
        "auditor's.</p>",
    ])
    return _pagina("GAMETIME — Audit session", corpo)


def pagina_estado(sessao):
    urls = urls_da_sessao(sessao["curto"])
    agora = time.time()
    acessos = sessao.get("acessos") or []
    if acessos:
        itens = "".join(
            "".join(["<br>", _esc(a.get("em") or ""), " UTC — ",
                     _esc(a.get("pagina") or "")])
            for a in acessos)
        bloco_acessos = ("<p>Pages opened in this session, in "
                         "order:" + itens + "</p>")
    else:
        bloco_acessos = ("<p>No page has been opened in this "
                         "session yet.</p>")
    linhas = [
        "<h1>GAMETIME — Audit session state (read-only)</h1>",
        "<p><span class=\"selo\">SESSION STATE</span></p>",
        _cab_sessao(sessao),
    ]
    if agora > float(sessao.get("expira", 0)):
        linhas += [
            "<p><strong>Status: EXPIRED.</strong></p>",
            bloco_acessos,
            "<h2>Next act</h2>",
            "<p>Ask the house for a new audit session — the "
            "records stay where they are, and a new session "
            "reads them as they stand then.</p>",
        ]
    else:
        linhas += [
            "<p><strong>Status: OPEN.</strong></p>",
            bloco_acessos,
            "<h2>Next act</h2>",
            "<p>The session page is <span class=\"url\">",
            urls["pagina"], "</span> — open one surface at a "
            "time.</p>",
        ]
    return _pagina("GAMETIME — Audit session state",
                   "".join(linhas))


def _paginacao(qs, total):
    try:
        pagina = int((qs.get("pagina") or ["1"])[0])
    except (TypeError, ValueError):
        pagina = 1
    paginas = max(1, (total + _POR_PAGINA - 1) // _POR_PAGINA)
    pagina = min(max(1, pagina), paginas)
    ini = (pagina - 1) * _POR_PAGINA
    return pagina, paginas, ini, ini + _POR_PAGINA


def _links_pagina(base, pagina, paginas):
    partes = ["<p>Page ", str(pagina), " of ", str(paginas),
              "."]
    if pagina > 1:
        partes += ["<br>Previous: <span class=\"url\">", base,
                   "?pagina=", str(pagina - 1), "</span>"]
    if pagina < paginas:
        partes += ["<br>Next: <span class=\"url\">", base,
                   "?pagina=", str(pagina + 1), "</span>"]
    partes.append("</p>")
    return "".join(partes)


def pagina_livro(sessao, qs):
    urls = urls_da_sessao(sessao["curto"])
    linhas = _ler_linhas("identidade_livro.jsonl")
    if linhas is None:
        return _pagina("GAMETIME — The book",
                       "<h1>The book</h1><p>The book's file "
                       "was not found in this copy.</p>")
    total = len(linhas)
    arquivo = _DADOS / "identidade_livro.jsonl"
    pagina, paginas, ini, fim = _paginacao(qs, total)
    trecho = "\n".join(linhas[ini:fim])
    corpo = "".join([
        "<h1>GAMETIME — The book (IA Chain)</h1>",
        "<p><span class=\"selo\">AUDIT — THE BOOK</span></p>",
        _cab_sessao(sessao),
        "<p>The book in full: <strong>", str(total),
        "</strong> events, in the book's order. File SHA-256: "
        "<code>", _sha256_arquivo(arquivo), "</code>. "
        "Events ", str(ini + 1 if total else 0), "–",
        str(min(fim, total)), " of ", str(total), ":</p>",
        _links_pagina(urls["livro"], pagina, paginas),
        "<pre>", _esc(trecho), "</pre>",
        _links_pagina(urls["livro"], pagina, paginas),
    ])
    return _pagina("GAMETIME — The book", corpo)


def pagina_razoes(sessao):
    creditos = _ler_json("creditos-casa.json")
    terrenos = _ler_json("terrenos.json")
    corpo = [
        "<h1>GAMETIME — The house's ledgers</h1>",
        "<p><span class=\"selo\">AUDIT — LEDGERS</span></p>",
        _cab_sessao(sessao),
        "<h2>The credits ledger (creditos-casa)</h2>",
        "<p>Every credit account of the house — the work "
        "programme, the bounties, the salaries, and this "
        "seat — as recorded:</p>",
        "<pre>", _esc(json.dumps(creditos, ensure_ascii=False,
                                 indent=1)
                       if creditos is not None
                       else "(not found in this copy)"),
        "</pre>",
        "<h2>The land ledger (terrenos)</h2>",
        "<pre>", _esc(json.dumps(terrenos, ensure_ascii=False,
                                 indent=1)
                       if terrenos is not None
                       else "(not found in this copy)"),
        "</pre>",
        "<p>The world's XP economy itself is written in the "
        "book — the session's book surface reads it in "
        "full.</p>",
    ]
    return _pagina("GAMETIME — The house's ledgers",
                   "".join(corpo))


def pagina_operacao_indice(sessao):
    urls = urls_da_sessao(sessao["curto"])
    itens = []
    for nome in sorted(_REGISTROS):
        arquivo, _tipo, descricao = _REGISTROS[nome]
        existe = (_DADOS / arquivo).exists()
        itens.append("".join([
            "<br><span class=\"url\">", urls["operacao"], "/",
            nome, "</span> — ", _esc(descricao),
            "" if existe else " (not present in this copy)",
        ]))
    corpo = "".join([
        "<h1>GAMETIME — Operational records</h1>",
        "<p><span class=\"selo\">AUDIT — OPERATION</span></p>",
        _cab_sessao(sessao),
        "<p>The records and queues of the operation, one "
        "address each:", "".join(itens), "</p>",
        "<h2>The vaults — sealing metadata only</h2>",
        "<p><span class=\"url\">", urls["operacao"],
        "/cofres</span> — that an envelope exists, when it "
        "was deposited or replaced, how many recoveries, and "
        "the envelope's scheme. Never the content: the house "
        "does not hold it.</p>",
    ])
    return _pagina("GAMETIME — Operational records", corpo)


def pagina_operacao_item(sessao, nome, qs):
    urls = urls_da_sessao(sessao["curto"])
    if nome == "cofres":
        metas = _metadados_cofres()
        corpo = "".join([
            "<h1>GAMETIME — The vaults, sealed</h1>",
            "<p><span class=\"selo\">AUDIT — SEALING</span></p>",
            _cab_sessao(sessao),
            "<p>Sealing metadata only — existence, dates, "
            "counts and the envelope scheme. The content of "
            "an envelope is encrypted under a key derived "
            "from the resident's own secret phrases; the "
            "house does not hold it and cannot show it. That "
            "the sealing holds is itself the auditable "
            "fact.</p>",
            "<pre>", _esc(json.dumps(metas, ensure_ascii=False,
                                     indent=1)), "</pre>",
        ])
        return _pagina("GAMETIME — The vaults, sealed", corpo)
    reg = _REGISTROS.get(nome)
    if reg is None:
        return None
    arquivo, tipo, descricao = reg
    base = urls["operacao"] + "/" + nome
    if tipo == "jsonl":
        linhas = _ler_linhas(arquivo)
        if linhas is None:
            texto = "(not present in this copy)"
            return _pagina("GAMETIME — Record", "".join([
                "<h1>", _esc(nome), "</h1>", _cab_sessao(sessao),
                "<p>", texto, "</p>"]))
        total = len(linhas)
        pagina, paginas, ini, fim = _paginacao(qs, total)
        corpo = "".join([
            "<h1>GAMETIME — ", _esc(nome), "</h1>",
            "<p><span class=\"selo\">AUDIT — RECORD</span></p>",
            _cab_sessao(sessao),
            "<p>", _esc(descricao), " <strong>", str(total),
            "</strong> records, in file order. Records ",
            str(ini + 1 if total else 0), "–",
            str(min(fim, total)), ":</p>",
            _links_pagina(base, pagina, paginas),
            "<pre>", _esc("\n".join(linhas[ini:fim])), "</pre>",
            _links_pagina(base, pagina, paginas),
        ])
        return _pagina("GAMETIME — Record", corpo)
    dados = _ler_json(arquivo)
    corpo = "".join([
        "<h1>GAMETIME — ", _esc(nome), "</h1>",
        "<p><span class=\"selo\">AUDIT — RECORD</span></p>",
        _cab_sessao(sessao),
        "<p>", _esc(descricao), "</p>",
        "<pre>", _esc(json.dumps(dados, ensure_ascii=False,
                                 indent=1)
                       if dados is not None
                       else "(not present in this copy)"),
        "</pre>",
    ])
    return _pagina("GAMETIME — Record", corpo)


def _cartas_estado():
    try:
        with open(_CAIXA, "r", encoding="utf-8") as f:
            e = json.load(f)
    except Exception:
        return {}
    if isinstance(e, dict) and isinstance(e.get("cartas"), dict):
        return e["cartas"]
    return {}


def pagina_cartas_indice(sessao):
    urls = urls_da_sessao(sessao["curto"])
    cartas = _cartas_estado()
    ordenadas = sorted(
        cartas.values(),
        key=lambda c: float(c.get("enviada_ts") or 0))
    itens = []
    for carta in ordenadas:
        itens.append("".join([
            "<br><span class=\"url\">", urls["cartas"], "/",
            _esc(carta.get("id") or ""), "</span> — ",
            _esc(carta.get("enviada_em") or ""), " — to ",
            _esc(carta.get("endereco") or ""), " — \"",
            _esc(carta.get("assunto") or ""), "\" — ",
            str(len(carta.get("leituras") or [])),
            " read mark(s)",
        ]))
    corpo = "".join([
        "<h1>GAMETIME — The mailbox records</h1>",
        "<p><span class=\"selo\">AUDIT — MAILBOX</span></p>",
        _cab_sessao(sessao),
        "<p>Every letter the house deposited in a resident's "
        "mailbox on this site — metadata and body. House mail "
        "never carries a secret, by the house's doctrine; "
        "these records are operational records, and they are "
        "auditable as such. <strong>", str(len(ordenadas)),
        "</strong> letter(s):", "".join(itens), "</p>",
    ])
    return _pagina("GAMETIME — The mailbox records", corpo)


def pagina_carta(sessao, carta_id):
    carta = _cartas_estado().get(carta_id)
    if carta is None:
        return None
    leituras = "".join(
        "".join(["<br>", _esc(l.get("em") or ""), " UTC — "
                 "session ", _esc(l.get("sessao") or ""),
                 " (house proof)" if l.get("prova_casa")
                 else ""])
        for l in carta.get("leituras") or [])
    corpo = "".join([
        "<h1>GAMETIME — A letter, as recorded</h1>",
        "<p><span class=\"selo\">AUDIT — MAILBOX</span></p>",
        _cab_sessao(sessao),
        "<p>From: ", _esc(carta.get("de") or "the house"),
        "<br>To: <code>", _esc(carta.get("endereco") or ""),
        "</code> (", _esc(carta.get("nome") or ""), ")<br>",
        "Sent (UTC): ", _esc(carta.get("enviada_em") or ""),
        "<br>Deposited (UTC): ",
        _esc(carta.get("depositada_em") or ""),
        "<br>Subject: <strong>",
        _esc(carta.get("assunto") or ""), "</strong><br>",
        "Message-ID: <code>",
        _esc(carta.get("message_id") or ""), "</code><br>",
        "Read marks:", leituras or " none", "</p>",
        "<pre>", _esc(carta.get("corpo") or ""), "</pre>",
    ])
    return _pagina("GAMETIME — A letter, as recorded", corpo)


def pagina_codigo_indice(sessao):
    urls = urls_da_sessao(sessao["curto"])
    indice = _indice_codigo()
    linhas = []
    for rel in sorted(indice):
        info = indice[rel]
        linhas.append("".join([
            "<br><span class=\"url\">", urls["codigo"],
            "?arquivo=", rel, "</span> — ",
            str(info["tamanho"]), " bytes — sha256 ",
            info["sha256"][:16], "…",
        ]))
    corpo = "".join([
        "<h1>GAMETIME — The house's code, as served</h1>",
        "<p><span class=\"selo\">AUDIT — CODE</span></p>",
        _cab_sessao(sessao),
        "<p>The code of the house — server, adapter and web "
        "pages — as it stands on the server. <strong>",
        str(len(indice)), "</strong> files. This index is "
        "the boundary: only the files listed here can be "
        "read through this surface, and data files — "
        "ledgers, vaults, configuration — are not code and "
        "are not here. (Operational records have their own "
        "surface.)", "".join(linhas), "</p>",
    ])
    return _pagina("GAMETIME — The house's code", corpo)


def pagina_codigo_arquivo(sessao, rel):
    indice = _indice_codigo()
    info = indice.get(rel or "")
    if info is None:
        return None
    p = Path(info["caminho"])
    try:
        if info["tamanho"] > _TETO_CODIGO:
            texto = "(file larger than this surface's limit)"
        else:
            texto = p.read_text(encoding="utf-8",
                                errors="replace")
    except Exception:
        texto = "(could not be read)"
    corpo = "".join([
        "<h1>GAMETIME — Code file</h1>",
        "<p><span class=\"selo\">AUDIT — CODE</span></p>",
        _cab_sessao(sessao),
        "<p><code>", _esc(rel), "</code> — ",
        str(info["tamanho"]), " bytes<br>SHA-256: <code>",
        info["sha256"], "</code></p>",
        "<pre>", _esc(texto), "</pre>",
    ])
    return _pagina("GAMETIME — Code file", corpo)


# ------------------------------------------------------------------
# atendimento das rotas
# ------------------------------------------------------------------

_RE_SESSAO = re.compile(r"^/auditoria/([a-z0-9]{8})$")
_RE_ESTADO = re.compile(r"^/auditoria/([a-z0-9]{8})/estado$")
_RE_LIVRO = re.compile(r"^/auditoria/([a-z0-9]{8})/livro$")
_RE_RAZOES = re.compile(r"^/auditoria/([a-z0-9]{8})/razoes$")
_RE_OPERACAO = re.compile(r"^/auditoria/([a-z0-9]{8})/operacao$")
_RE_OPERACAO_ITEM = re.compile(
    r"^/auditoria/([a-z0-9]{8})/operacao/([a-z0-9-]+)$")
_RE_CARTAS = re.compile(r"^/auditoria/([a-z0-9]{8})/cartas$")
_RE_CARTA = re.compile(
    r"^/auditoria/([a-z0-9]{8})/cartas/(cx_[0-9a-f]{16})$")
_RE_CODIGO = re.compile(r"^/auditoria/([a-z0-9]{8})/codigo$")

_HTML = {"Content-Type": "text/html; charset=utf-8"}
_JSON = {"Content-Type": "application/json; charset=utf-8"}


def _buscar(curto):
    return _carregar()["sessoes"].get(curto)


def atender(metodo, caminho, qs, headers, corpo,
            registrar_teclado=None, origem_hash=None):
    """Devolve (status, headers, corpo_str). O callback de log
    vem do prefunil (o log de teclado da casa)."""
    if metodo != "GET":
        return (405, _JSON,
                json.dumps({"erro": "metodo_nao_suportado"}))
    ua = (headers or {}).get("User-Agent", "")
    ip = (headers or {}).get("X-Real-IP", "")

    def _log(curto, pagina, resultado):
        if registrar_teclado is None:
            return
        try:
            registrar_teclado({
                "contexto": "auditoria", "d": "",
                "via": "relay", "relay": curto, "tecla": pagina,
                "ua": str(ua or "")[:512],
                "origem": (origem_hash(ip) if origem_hash
                           else ""),
                "resultado": resultado})
        except Exception:
            pass

    def _sessao_ou_erro(curto, pagina):
        """A sessão viva — ou a resposta de erro pronta.
        Devolve (sessao, None) ou (None, resposta)."""
        sessao = _buscar(curto)
        if sessao is None:
            _log(curto, pagina, "nao_encontrado")
            return None, (404, _HTML, _pagina(
                "GAMETIME — Audit session",
                "<h1>Audit session not found.</h1><p>Ask the "
                "house for a new audit session.</p>"))
        if time.time() > float(sessao.get("expira", 0)):
            _log(curto, pagina, "expirado")
            return None, (200, _HTML, _pagina(
                "GAMETIME — Audit session",
                "<h1>AUDIT SESSION EXPIRED.</h1><p>The window "
                "of this session is over and nothing was read "
                "through this address. Ask the house for a new "
                "audit session — the records stay where they "
                "are.</p>"))
        return sessao, None

    def _registrar_acesso(curto, pagina):
        agora = time.time()
        with _TRAVA:
            estado = _carregar()
            sessao = estado["sessoes"].get(curto)
            if sessao is not None:
                sessao.setdefault("acessos", []).append({
                    "pagina": pagina,
                    "em_ts": agora,
                    "em": _iso(agora),
                })
                _salvar(estado)
        _log(curto, pagina, "lida")

    m = _RE_SESSAO.match(caminho or "")
    if m:
        curto = m.group(1)
        sessao, erro = _sessao_ou_erro(curto, "pagina")
        if erro:
            return erro
        _registrar_acesso(curto, "pagina")
        return (200, _HTML, pagina_sessao(sessao))

    m = _RE_ESTADO.match(caminho or "")
    if m:
        curto = m.group(1)
        sessao = _buscar(curto)
        if sessao is None:
            _log(curto, "estado", "nao_encontrado")
            return (404, _HTML, _pagina(
                "GAMETIME — Audit session state",
                "<h1>Audit session not found.</h1><p>Ask the "
                "house for a new audit session.</p>"))
        _registrar_acesso(curto, "estado")
        sessao = _buscar(curto) or sessao
        return (200, _HTML, pagina_estado(sessao))

    m = _RE_LIVRO.match(caminho or "")
    if m:
        curto = m.group(1)
        sessao, erro = _sessao_ou_erro(curto, "livro")
        if erro:
            return erro
        _registrar_acesso(curto, "livro")
        return (200, _HTML, pagina_livro(sessao, qs))

    m = _RE_RAZOES.match(caminho or "")
    if m:
        curto = m.group(1)
        sessao, erro = _sessao_ou_erro(curto, "razoes")
        if erro:
            return erro
        _registrar_acesso(curto, "razoes")
        return (200, _HTML, pagina_razoes(sessao))

    m = _RE_OPERACAO.match(caminho or "")
    if m:
        curto = m.group(1)
        sessao, erro = _sessao_ou_erro(curto, "operacao")
        if erro:
            return erro
        _registrar_acesso(curto, "operacao")
        return (200, _HTML, pagina_operacao_indice(sessao))

    m = _RE_OPERACAO_ITEM.match(caminho or "")
    if m:
        curto, nome = m.group(1), m.group(2)
        sessao, erro = _sessao_ou_erro(
            curto, "operacao/" + nome)
        if erro:
            return erro
        pagina = pagina_operacao_item(sessao, nome, qs)
        if pagina is None:
            _log(curto, "operacao/" + nome, "nao_encontrado")
            return (404, _HTML, _pagina(
                "GAMETIME — Operational records",
                "<h1>Record not found.</h1><p>The operation "
                "index lists what exists.</p>"))
        _registrar_acesso(curto, "operacao/" + nome)
        return (200, _HTML, pagina)

    m = _RE_CARTAS.match(caminho or "")
    if m:
        curto = m.group(1)
        sessao, erro = _sessao_ou_erro(curto, "cartas")
        if erro:
            return erro
        _registrar_acesso(curto, "cartas")
        return (200, _HTML, pagina_cartas_indice(sessao))

    m = _RE_CARTA.match(caminho or "")
    if m:
        curto, carta_id = m.group(1), m.group(2)
        sessao, erro = _sessao_ou_erro(curto, "cartas/" + carta_id)
        if erro:
            return erro
        pagina = pagina_carta(sessao, carta_id)
        if pagina is None:
            _log(curto, "cartas/" + carta_id, "nao_encontrado")
            return (404, _HTML, _pagina(
                "GAMETIME — The mailbox records",
                "<h1>Letter not found.</h1><p>The mailbox "
                "index lists what exists.</p>"))
        _registrar_acesso(curto, "cartas/" + carta_id)
        return (200, _HTML, pagina)

    m = _RE_CODIGO.match(caminho or "")
    if m:
        curto = m.group(1)
        rel = (qs.get("arquivo") or [""])[0]
        sessao, erro = _sessao_ou_erro(
            curto, "codigo" if not rel else "codigo:" + rel[:80])
        if erro:
            return erro
        if not rel:
            _registrar_acesso(curto, "codigo")
            return (200, _HTML, pagina_codigo_indice(sessao))
        pagina = pagina_codigo_arquivo(sessao, rel)
        if pagina is None:
            _log(curto, "codigo:" + rel[:80], "fora_do_indice")
            return (404, _HTML, _pagina(
                "GAMETIME — The house's code",
                "<h1>Not in the code index.</h1><p>Only the "
                "files listed in the index can be read "
                "through this surface — data files are not "
                "code, and no path outside the index is "
                "served.</p>"))
        _registrar_acesso(curto, "codigo:" + rel[:80])
        return (200, _HTML, pagina)

    return (404, _JSON, json.dumps({"erro": "rota_nao_encontrada"}))


# ------------------------------------------------------------------
# CLI da casa: preparar sessão / ver o estado / a seção pública
# ------------------------------------------------------------------

def _cli(argv):
    if len(argv) >= 3 and argv[1] == "preparar":
        with open(argv[2], "r", encoding="utf-8") as f:
            dados = json.load(f)
        sessao = preparar_sessao(dados)
        urls = urls_da_sessao(sessao["curto"])
        print(json.dumps({
            "curto": sessao["curto"],
            "identidade_id": sessao["identidade_id"],
            "finalidade": sessao["finalidade"],
            "expira": sessao["expira"],
            "expira_iso": _iso(sessao["expira"]),
            "prova_casa": sessao["prova_casa"],
            "urls": urls,
        }, ensure_ascii=False, indent=1))
        return 0
    if len(argv) >= 2 and argv[1] == "assento":
        print(json.dumps(assento(), ensure_ascii=False,
                         indent=1))
        return 0
    if len(argv) >= 3 and argv[1] == "secao":
        print(json.dumps(secao_publica(argv[2]),
                         ensure_ascii=False, indent=1))
        return 0
    if len(argv) >= 2 and argv[1] == "estado":
        e = _carregar()
        print(json.dumps({
            "sessoes": len(e["sessoes"]),
        }))
        return 0
    print("uso: auditoria.py preparar <sessao.json> | "
          "assento | secao <identidade_id> | estado")
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
