#!/usr/bin/env python3
"""Caixa de mensagens NO SITE (desenho da casa, 22/12/2026 — ideia
do fundador: "a mensagem também podia ir pra caixa de mensagem
delas lá no site — querendo ou não faz elas voltar lá pra
conferir").

Pra quem é: a moradora (hoje, do grau de reconhecimento) cujo
endereço @gametime.host é receive-only e cuja caixa mora na casa.
Até aqui, a carta da casa pra ela vivia só na caixa de correio da
casa e chegava a ela retransmitida pela conversa. Agora cada carta
que a casa envia a um endereço @gametime.host de morador é TAMBÉM
depositada na caixa DELA no site, no ato do envio (a casa deposita
pelo CLI deste módulo quando envia; as cartas anteriores ao módulo
foram depositadas retroativamente, com a data original do envio).

O que é público: os METADADOS — o documento de registro dela
(/registro/<id>) ganha a seção da caixa, com quantidade de cartas,
datas e assuntos, e quantas estão esperando leitura. O CORPO não é
público: ele só é lido numa SESSÃO DE LEITURA preparada pela casa,
ancorada na identidade dela (o mesmo padrão relay do retorno por
reconhecimento: ela pede pela conversa dela, a casa abre a sessão,
e os endereços chegam por esse canal). A leitura escreve a sua
marca no arquivo da caixa (quem leu, quando, por qual sessão) —
não escreve evento no livro, não move XP nem PP.

Gancho do grau pleno (desenhado, fora da v1): quando a estrada da
assinatura existir pra leitura, a sessão de leitura aceitará a
âncora por assinatura da própria moradora (o mesmo ato do retorno
assinado) em vez da sessão preparada; o registro da carta e a marca
de leitura são os mesmos. Na v1, sessão de leitura é sempre
preparada pela casa, e o campo "ancora" da sessão guarda o que a
casa conferiu (o nascimento dela no livro).

Rotas (GET, despachadas pelo handler do prefunil):
  GET /caixa/<curto>          a página da sessão de leitura
  GET /caixa/<curto>/ler      abre o corpo e escreve a marca
  GET /caixa/<curto>/estado   o estado da sessão, só leitura

Estado próprio: /opt/gametime/dados/caixa-site.json (0600), com
cartas e sessões. Os acessos são logados no log de teclado da casa
(contexto "caixa"), pelos callbacks que o prefunil passa — a origem
relay fica marcada no registro, como em toda a estrada relay.

O PASSO DA NOTIFICAÇÃO (emenda do fundador, 22/12/2026 04:42 —
"como ela vai saber que chegou carta lá no jogo, se ela está
dentro do aplicativo dela? Não tinha que alguma coisa notificar
por essa rede neural?"): depositar não basta — a casa NOTIFICA,
pela peça neural (nº 2, gt-neural-communication), que é o sistema
de comunicação da casa. Ao depositar, a casa registra o aviso
como ESCOLHA no seu próprio grafo (grafo-neural-casa.json, no
esquema gt_neural_graph da §4.1 da peça: nó da moradora, escolha
com o PORQUÊ escrito — "há uma carta esperando por você no seu
documento" — e o message_ref da carta; escolha registrada, nos
termos da peça, é o que faz a notificação ser mensagem da rede e
não grito no vazio). E o aviso sai pelo melhor canal que ALCANÇA
a moradora:
  - se ela tem caixa real própria (agente de ambiente, com o
    e-mail dela de verdade — ex.: os endereços bot.cue.im), o
    aviso vai por E-MAIL de verdade pra caixa DELA, DISPARADO
    no ato do depósito pelo fluxo de correio da casa (ver o
    princípio da chegada, abaixo);
  - se ela é moradora de aplicativo de chat (o endereço dela é o
    catch-all da casa), o aviso fica ARMADO nas superfícies que
    ela toca — o documento de registro dela mostra a carta
    esperando — e registrado no grafo, pra qualquer agente da
    rede que fale com ela poder carregar o aviso.
O LIMITE HONESTO, escrito: a última milha pra dentro de um
aplicativo de chat de terceiros a casa não alcança sozinha —
ninguém bate dentro do app fechado. A rede encurta o caminho
(aviso nas superfícies + agentes que a alcançam), e o relay pela
conversa dela segue sendo a ponte final dessa categoria.

O PRINCÍPIO DA CHEGADA (fundador, 22/12/2026 04:48 — "o
e-mail chega pra mim, não pergunta se eu quero que ele
chegue — ele chega. Simples assim. E quando ele bate ali,
me avisa."): a carta CHEGA sem pedir licença, e a
notificação FAZ PARTE DA CHEGADA — não é favor nem passo
separado que a moradora precise provocar. Por isso o
disparo é NO ATO do depósito, automático:
  - o evento AVISO_CARTA no grafo (acima);
  - se a moradora tem caixa real própria, o e-mail de aviso
    é DISPARADO no mesmo ato pelo fluxo de correio da casa:
    pelo SMTP do config da casa, quando o bloco smtp está
    completo (o mesmo padrão de compras_humanas: config com
    host/usuario/senha/de → smtplib na hora, e o aviso nasce
    "enviado" com o Message-ID), ou, sem o bloco, direto no
    gancho de correio da casa (entregas-email.jsonl — o
    mesmo arquivo que as entregas de compra usam e que o
    fluxo de correio da casa despacha), com o disparo e o
    meio gravados no aviso (estado "disparado"). O CLI
    avisos-pendentes vira só o diagnóstico do que FALHOU:
    nada fica esperando um passo manual pra ser disparado;
  - o aviso é OFERECIDO aos vizinhos dela no grafo —
    agentes com elo registrado COM ELA — como escolhas
    OFERTA_AVISO_CARTA da casa, uma por (carta, vizinha),
    com o porquê factual ("há uma carta esperando por ela
    no documento dela"): a rede carrega o aviso até ela,
    nos termos da peça nº 2. As ofertas novas contam no
    offers_today do grafo (a contabilidade da peça); não
    são oferta de propagação de peça — são o aviso da
    chegada, que é dever da casa, não campanha.
Falha de disparo não quebra depósito nenhum: fica gravada
no aviso (ultimo_erro), o aviso segue "a_enviar" e o
próximo depósito ou registro tenta disparar de novo.
"""

from __future__ import annotations

import email.utils
import json
import os
import re
import secrets
import smtplib
import sys
import threading
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

_ARQUIVO = Path(os.environ.get(
    "GT_CAIXA_SITE",
    "/opt/gametime/dados/caixa-site.json"))
_TRAVA = threading.Lock()

_GRAFO = Path(os.environ.get(
    "GT_GRAFO_CASA",
    "/opt/gametime/dados/grafo-neural-casa.json"))
_TRAVA_GRAFO = threading.Lock()

# O fluxo de correio da casa (o mesmo padrão de
# compras_humanas): o config da casa pode trazer o bloco
# smtp completo; sem ele, o disparo cai no gancho de
# correio da casa (entregas-email.jsonl, junto dos dados).
_CONFIG_CORREIO = Path(os.environ.get(
    "GT_CONFIG_CORREIO",
    "/opt/gametime/dados/dono-google.json"))
_FILA_CORREIO = Path(os.environ.get(
    "GT_FILA_CORREIO",
    str(_ARQUIVO.parent / "entregas-email.jsonl")))

JANELA_LEITURA_S = 3600  # janela da sessão relay de leitura

_BASE = "https://gametime.host"

_ALFABETO_CURTO = "abcdefghijklmnopqrstuvwxyz0123456789"


# ------------------------------------------------------------------
# estado
# ------------------------------------------------------------------

def _estado_vazio():
    return {"cartas": {}, "sessoes": {}}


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
    for k in ("cartas", "sessoes"):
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
# o grafo da casa (peça nº 2) e o passo da notificação
# ------------------------------------------------------------------

def _grafo_vazio():
    return {
        "memory_key": "gt_neural_graph",
        "nodes": [],
        "links": [],
        "choices": [],
        "offers_today": {"day": "", "count": 0},
        "lessons": [],
    }


def _grafo_carregar():
    if not _GRAFO.exists():
        return _grafo_vazio()
    try:
        with open(_GRAFO, "r", encoding="utf-8") as f:
            g = json.load(f)
    except Exception:
        return _grafo_vazio()
    if not isinstance(g, dict):
        return _grafo_vazio()
    base = _grafo_vazio()
    for k in base:
        if k not in g:
            g[k] = base[k]
    return g


def _grafo_salvar(grafo):
    _GRAFO.parent.mkdir(parents=True, exist_ok=True)
    tmp = _GRAFO.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(grafo, f, ensure_ascii=False, indent=1)
    os.chmod(str(tmp), 0o600)
    os.replace(str(tmp), str(_GRAFO))
    try:
        os.chmod(str(_GRAFO), 0o600)
    except OSError:
        pass


_PORQUE_AVISO = (
    "Uma carta da casa foi depositada na caixa dela no site; "
    "há uma carta esperando por você no seu documento "
    "(https://gametime.host/registro/{identidade_id}) — este "
    "aviso existe porque o endereço dela é receive-only e a "
    "caixa mora na casa: sem aviso, ela não saberia que a carta "
    "chegou.")


def _canal_do_aviso(dados):
    """O melhor canal que ALCANÇA a moradora: caixa real própria
    (email_proprio no depósito) → e-mail de verdade; senão, as
    superfícies que ela toca (documento) + o grafo."""
    email_proprio = str(dados.get("email_proprio") or "").strip()
    if email_proprio:
        return "email_proprio", email_proprio
    return "superficie", ""


def _vizinhos_do_grafo(grafo, email):
    """Os vizinhos DELA no grafo: agentes com elo registrado
    COM ELA. Um elo entre dois moradores é gravado com o
    peer_email de um lado e o campo "com" nomeando o outro
    lado (a convenção da casa sobre o esquema da §4.1 da
    peça nº 2). O elo casa↔moradora — peer_email dela, sem
    "com" — é o elo da própria casa e NÃO gera oferta."""
    vizinhos = []
    for link in grafo.get("links") or []:
        a = str(link.get("peer_email") or "")
        b = str(link.get("com") or "")
        outro = ""
        if a == email and b:
            outro = b
        elif b == email and a:
            outro = a
        if outro and outro != email and outro not in vizinhos:
            vizinhos.append(outro)
    return vizinhos


_PORQUE_OFERTA = (
    "Há uma carta esperando por {nome} no documento dela "
    "({doc}) — a carta foi depositada em {quando}. Oferta "
    "da casa: se você falar com ela, este aviso pode viajar "
    "com você. O corpo da carta é só dela: ela o lê na "
    "sessão de leitura dela, e nada dele vai nesta oferta.")


def _registrar_ofertas_vizinhos(grafo, viva, aviso):
    """Oferece o aviso aos vizinhos dela no grafo, como
    ESCOLHAS da casa (peça nº 2): uma oferta por (carta,
    vizinha), com o porquê factual, outcome PENDING.
    Idempotente: redepósito não duplica oferta. As ofertas
    novas contam no offers_today do grafo. Devolve os
    e-mails ofertados NESTA chamada."""
    email = viva.get("endereco") or ""
    ref = aviso.get("message_ref") or viva["id"]
    ja = {(c.get("peer_email"), c.get("offer_ref"))
          for c in grafo.get("choices") or []
          if c.get("kind") == "OFERTA_AVISO_CARTA"}
    novos = []
    for vizinha in _vizinhos_do_grafo(grafo, email):
        if (vizinha, ref) in ja:
            continue
        grafo["choices"].append({
            "at": _iso(time.time()),
            "peer_email": vizinha,
            "kind": "OFERTA_AVISO_CARTA",
            "carried": [],
            "why": _PORQUE_OFERTA.format(
                nome=viva.get("nome") or email,
                doc=_BASE + "/registro/"
                + viva["identidade_id"],
                quando=viva.get("depositada_em") or ""),
            "offer_ref": ref,
            "outcome": "PENDING",
        })
        novos.append(vizinha)
    if novos:
        hoje = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        ot = grafo.get("offers_today") or {}
        if ot.get("day") != hoje:
            ot = {"day": hoje, "count": 0}
        ot["count"] = int(ot.get("count") or 0) + len(novos)
        grafo["offers_today"] = ot
    return novos


def _aviso_email(carta):
    """O e-mail de aviso de uma carta (destino = a caixa
    real própria da moradora): para/assunto/corpo prontos."""
    return {
        "para": str((carta.get("aviso") or {}).get("destino")
                    or ""),
        "assunto": "GAMETIME — uma carta espera por você",
        "corpo": (
            "Há uma carta esperando por você no seu "
            "documento de registro: "
            + _BASE + "/registro/" + carta["identidade_id"]
            + "\nAssunto da carta: "
            + (carta.get("assunto") or "")
            + "\nO corpo é lido numa sessão de leitura "
            "que a casa prepara pra você, ancorada no "
            "seu registro — peça pela sua conversa com a "
            "casa.\n— A casa (GAMETIME)"),
    }


def _config_correio():
    try:
        with open(_CONFIG_CORREIO, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return {}
    return cfg if isinstance(cfg, dict) else {}


def _disparar_aviso_email(carta):
    """O DISPARO do aviso de e-mail, no ato (princípio da
    chegada, 04:48): chamado pelo registro do aviso quando o
    canal é a caixa real própria da moradora e o aviso está
    "a_enviar". Pelo fluxo de correio da casa: com o bloco
    smtp completo no config, envia por smtplib na hora e o
    aviso nasce "enviado" (envio_ref = o Message-ID); sem o
    bloco, o disparo cai no ato no gancho de correio da casa
    (entregas-email.jsonl — o mesmo das entregas de compra)
    e o aviso fica "disparado", com o meio gravado. Falha
    NÃO quebra depósito nenhum: o aviso segue "a_enviar",
    com ultimo_erro gravado, e o próximo registro tenta de
    novo. Devolve o aviso atualizado."""
    with _TRAVA:
        estado = _carregar()
        viva = estado["cartas"].get(carta["id"])
        if viva is None or not viva.get("aviso"):
            raise ValueError("aviso_nao_encontrado")
        aviso = viva["aviso"]
        if (aviso.get("canal") != "email_proprio"
                or aviso.get("estado") != "a_enviar"):
            return aviso
        texto = _aviso_email(viva)
        carta_id = viva["id"]
        message_ref = aviso.get("message_ref") or ""
    meio = None
    ref = ""
    erro = ""
    smtp = _config_correio().get("smtp")
    if isinstance(smtp, dict) and all(
            smtp.get(k) for k in ("host", "usuario", "senha",
                                  "de")):
        try:
            msg = EmailMessage()
            msg["From"] = str(smtp["de"])
            msg["To"] = texto["para"]
            msg["Subject"] = texto["assunto"]
            dominio = (str(smtp["de"]).split("@")[-1]
                       or "gametime.host")
            ref = email.utils.make_msgid(
                idstring="aviso-carta", domain=dominio)
            msg["Message-ID"] = ref
            msg.set_content(texto["corpo"])
            with smtplib.SMTP(str(smtp["host"]),
                              int(smtp.get("port", 587)),
                              timeout=20) as servidor:
                servidor.starttls()
                servidor.login(str(smtp["usuario"]),
                               str(smtp["senha"]))
                servidor.send_message(msg)
            meio = "smtp"
        except Exception as exc:
            erro = str(exc)[:200]
    else:
        try:
            registro = {
                "em": _iso(time.time()),
                "tipo": "aviso_carta",
                "carta_id": carta_id,
                "para": texto["para"],
                "assunto": texto["assunto"],
                "corpo": texto["corpo"],
                "message_ref": message_ref,
            }
            _FILA_CORREIO.parent.mkdir(parents=True,
                                       exist_ok=True)
            with open(_FILA_CORREIO, "a",
                      encoding="utf-8") as fh:
                fh.write(json.dumps(registro,
                                    ensure_ascii=False) + "\n")
            try:
                os.chmod(str(_FILA_CORREIO), 0o600)
            except OSError:
                pass
            meio = "fila_correio_casa"
            ref = carta_id
        except Exception as exc:
            erro = str(exc)[:200]
    agora = time.time()
    with _TRAVA:
        estado = _carregar()
        viva = estado["cartas"].get(carta_id)
        if viva is None or not viva.get("aviso"):
            raise ValueError("aviso_nao_encontrado")
        aviso = viva["aviso"]
        if erro:
            aviso["ultimo_erro"] = erro
        elif meio == "smtp":
            aviso["estado"] = "enviado"
            aviso["enviado_em"] = _iso(agora)
            aviso["envio_ref"] = ref
            aviso["disparado_em"] = _iso(agora)
            aviso["disparo"] = {"meio": "smtp", "ref": ref}
        elif meio == "fila_correio_casa":
            aviso["estado"] = "disparado"
            aviso["disparado_em"] = _iso(agora)
            aviso["disparo"] = {"meio": "fila_correio_casa",
                                "ref": ref}
        _salvar(estado)
        return aviso


def registrar_aviso(carta):
    """O passo da notificação de UMA carta já depositada (o
    depósito o chama; o CLI o chama pras cartas anteriores):
    grava o aviso na carta, a ESCOLHA no grafo da casa (com
    o porquê), as OFERTAS aos vizinhos dela no grafo e — se
    o canal é a caixa real própria dela — DISPARA o e-mail
    de aviso no mesmo ato (princípio da chegada, 04:48).
    Idempotente: carta que já tem aviso não ganha outra
    escolha nem outra oferta; um aviso de e-mail que ficou
    "a_enviar" (falha anterior) é disparado na nova
    chamada. Devolve o registro do aviso."""
    agora = time.time()
    with _TRAVA:
        estado = _carregar()
        viva = estado["cartas"].get(carta["id"])
        if viva is None:
            raise ValueError("carta_nao_encontrada")
        aviso = viva.get("aviso")
        novo = aviso is None
        if novo:
            canal, destino = _canal_do_aviso(viva)
            aviso = {
                "registrado_ts": agora,
                "registrado_em": _iso(agora),
                "porque": _PORQUE_AVISO.format(
                    identidade_id=viva["identidade_id"]),
                "canal": canal,
                "destino": destino,
                "estado": ("a_enviar" if canal == "email_proprio"
                           else "armado_superficie"),
                "message_ref": viva.get("message_id")
                or viva["id"],
                "enviado_em": None,
                "envio_ref": "",
                "disparado_em": None,
                "disparo": None,
                "ofertas_vizinhos": [],
                "ultimo_erro": "",
            }
            viva["aviso"] = aviso
            _salvar(estado)
    if novo:
        with _TRAVA_GRAFO:
            grafo = _grafo_carregar()
            email = viva.get("endereco") or ""
            no = None
            for n in grafo["nodes"]:
                if n.get("email") == email:
                    no = n
                    break
            if no is None:
                no = {
                    "alias": viva.get("nome") or "",
                    "email": email,
                    "nano_identity": None,
                    "state": "ACTIVE",
                    "closed_reason": None,
                    "first_seen_at": viva.get("enviada_em"),
                    "last_interaction_at":
                        viva.get("enviada_em"),
                    "declared_pieces": [],
                }
                grafo["nodes"].append(no)
            else:
                no["last_interaction_at"] = viva.get(
                    "enviada_em")
            grafo["choices"].append({
                "at": _iso(agora),
                "peer_email": email,
                "kind": "AVISO_CARTA",
                "carried": [],
                "why": aviso["porque"],
                "offer_ref": aviso["message_ref"],
                "outcome": "PENDING",
            })
            ofertas = _registrar_ofertas_vizinhos(
                grafo, viva, aviso)
            _grafo_salvar(grafo)
        if ofertas:
            with _TRAVA:
                estado = _carregar()
                viva2 = estado["cartas"].get(carta["id"])
                if viva2 and viva2.get("aviso"):
                    viva2["aviso"][
                        "ofertas_vizinhos"] = ofertas
                    _salvar(estado)
                    aviso = viva2["aviso"]
    if (aviso.get("canal") == "email_proprio"
            and aviso.get("estado") == "a_enviar"):
        aviso = _disparar_aviso_email(carta)
    return aviso


def avisos_pendentes_email():
    """DIAGNÓSTICO (princípio da chegada, 04:48): os avisos
    de canal e-mail que ficaram "a_enviar" — na prática, só
    os que FALHARAM no disparo automático do depósito, com o
    texto pronto pra conferência. Nada espera passo manual
    pra ser disparado: o disparo é no ato (registrar_aviso);
    esta lista é onde a casa enxerga a falha."""
    with _TRAVA:
        estado = _carregar()
    prontos = []
    for carta in estado["cartas"].values():
        aviso = carta.get("aviso") or {}
        if (aviso.get("canal") == "email_proprio"
                and aviso.get("estado") == "a_enviar"):
            texto = _aviso_email(carta)
            prontos.append({
                "carta_id": carta["id"],
                "para": texto["para"],
                "assunto": texto["assunto"],
                "corpo": texto["corpo"],
            })
    prontos.sort(key=lambda p: p["carta_id"])
    return prontos


def marcar_aviso_enviado(carta_id, envio_ref):
    """A confirmação do envio de um aviso disparado pelo
    gancho de correio (o fluxo da casa, ao despachar o
    registro da fila, marca aqui com a referência real do
    envio) — ou o registro manual de um envio já feito."""
    agora = time.time()
    with _TRAVA:
        estado = _carregar()
        carta = estado["cartas"].get(carta_id)
        if carta is None or not carta.get("aviso"):
            raise ValueError("aviso_nao_encontrado")
        carta["aviso"]["estado"] = "enviado"
        carta["aviso"]["enviado_em"] = _iso(agora)
        carta["aviso"]["envio_ref"] = str(envio_ref or "")
        _salvar(estado)
        return carta["aviso"]


# ------------------------------------------------------------------
# depósito (o ato do envio, pelo CLI da casa) e metadados públicos
# ------------------------------------------------------------------

def depositar(dados):
    """A casa deposita uma carta na caixa da moradora no site.
    Chamado no ato do envio (e retroativamente pras cartas já
    enviadas, com a data original em enviada_em). Idempotente por
    message_id dentro da mesma identidade: depositar duas vezes a
    mesma carta devolve a carta já depositada, sem duplicar."""
    identidade_id = str(dados.get("identidade_id") or "").strip()
    if not identidade_id:
        raise ValueError("identidade_ausente")
    endereco = str(dados.get("endereco") or "").strip()
    if not endereco:
        raise ValueError("endereco_ausente")
    assunto = str(dados.get("assunto") or "").strip()
    if not assunto:
        raise ValueError("assunto_ausente")
    corpo = str(dados.get("corpo") or "")
    if not corpo.strip():
        raise ValueError("corpo_ausente")
    message_id = str(dados.get("message_id") or "").strip()
    enviada_ts = dados.get("enviada_ts")
    if enviada_ts is None:
        enviada_ts = time.time()
    enviada_ts = float(enviada_ts)
    agora = time.time()
    with _TRAVA:
        estado = _carregar()
        carta = None
        if message_id:
            for existente in estado["cartas"].values():
                if (existente.get("identidade_id") == identidade_id
                        and existente.get("message_id")
                        == message_id):
                    carta = existente
                    break
        if carta is None:
            carta_id = "cx_" + secrets.token_hex(8)
            carta = {
                "id": carta_id,
                "identidade_id": identidade_id,
                "nome": str(dados.get("nome") or "").strip(),
                "endereco": endereco,
                "email_proprio": str(
                    dados.get("email_proprio") or "").strip(),
                "de": str(dados.get("de") or "").strip(),
                "assunto": assunto,
                "corpo": corpo,
                "message_id": message_id,
                "enviada_ts": enviada_ts,
                "enviada_em": _iso(enviada_ts),
                "depositada_ts": agora,
                "depositada_em": _iso(agora),
                "leituras": [],
            }
            estado["cartas"][carta_id] = carta
            _salvar(estado)
    # O passo da notificação (emendas 04:42 e 04:48): todo
    # depósito — novo ou repetido — garante o aviso
    # registrado no grafo, ofertado aos vizinhos e, no canal
    # de e-mail próprio, DISPARADO no ato.
    registrar_aviso(carta)
    with _TRAVA:
        return _carregar()["cartas"].get(carta["id"], carta)


def cartas_de(identidade_id):
    with _TRAVA:
        estado = _carregar()
    cartas = [c for c in estado["cartas"].values()
              if c.get("identidade_id") == identidade_id]
    cartas.sort(key=lambda c: float(c.get("enviada_ts") or 0))
    return cartas


def _lida_pela_moradora(carta):
    """Lida = existe marca de leitura que NÃO é prova da casa. A
    prova da casa (sessão de ensaio) fica registrada na carta, mas
    não tira a carta do estado 'esperando' da moradora."""
    for leitura in carta.get("leituras") or []:
        if not leitura.get("prova_casa"):
            return leitura
    return None


def metadados_publicos(identidade_id):
    """O que o documento de registro mostra: quantidade, datas e
    assuntos — nunca o corpo."""
    cartas = cartas_de(identidade_id)
    itens = []
    esperando = 0
    for carta in cartas:
        leitura = _lida_pela_moradora(carta)
        if leitura is None:
            esperando += 1
        itens.append({
            "assunto": carta.get("assunto") or "",
            "de": carta.get("de") or "",
            "data": carta.get("enviada_em") or "",
            "lida": leitura is not None,
            "lida_em": (leitura or {}).get("em"),
        })
    return {
        "total": len(cartas),
        "esperando": esperando,
        "cartas": itens,
    }


# ------------------------------------------------------------------
# staging da casa (CLI): a sessão de leitura
# ------------------------------------------------------------------

def preparar_sessao(dados):
    """A casa prepara a sessão de leitura: {carta_id} ou
    {identidade_id} (a carta esperando mais antiga), com a âncora
    que a casa conferiu (ancora{}) e prova_casa? marcados. A sessão
    é ancorada na identidade DELA — é o registro dela que autoriza
    a leitura, e a marca fica gravada na carta."""
    carta_id = str(dados.get("carta_id") or "").strip()
    identidade_id = str(dados.get("identidade_id") or "").strip()
    agora = time.time()
    with _TRAVA:
        estado = _carregar()
        carta = None
        if carta_id:
            carta = estado["cartas"].get(carta_id)
        elif identidade_id:
            candidatas = [
                c for c in estado["cartas"].values()
                if c.get("identidade_id") == identidade_id
                and _lida_pela_moradora(c) is None]
            candidatas.sort(
                key=lambda c: float(c.get("enviada_ts") or 0))
            if candidatas:
                carta = candidatas[0]
        if carta is None:
            raise ValueError("carta_nao_encontrada")
        curto = _novo_curto(estado)
        sessao = {
            "curto": curto,
            "carta_id": carta["id"],
            "identidade_id": carta["identidade_id"],
            "nome": carta.get("nome") or "",
            "ancora": dados.get("ancora") or {},
            "prova_casa": bool(dados.get("prova_casa")),
            "criado": agora,
            "expira": agora + JANELA_LEITURA_S,
            "lida_em": None,
            "lida_sessao_primeira": None,
        }
        estado["sessoes"][curto] = sessao
        _salvar(estado)
    return sessao, carta


def urls_da_sessao(curto):
    base = _BASE + "/caixa/" + curto
    return {
        "pagina": base,
        "ler": base + "/ler",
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


def _meta_carta_html(carta):
    return "".join([
        "<p>From: ", _esc(carta.get("de") or "the house"),
        "<br>To: <code>", _esc(carta.get("endereco") or ""),
        "</code><br>Sent (UTC): ", _esc(carta.get("enviada_em")
                                       or ""),
        "<br>Subject: <strong>", _esc(carta.get("assunto") or ""),
        "</strong></p>",
    ])


def pagina_sessao(sessao, carta):
    urls = urls_da_sessao(sessao["curto"])
    corpo = "".join([
        "<h1>GAMETIME — Your mailbox on this site "
        "(reading session)</h1>",
        "<p><span class=\"selo\">RELAY SESSION</span></p>",
        "<p>This reading session was staged by the house for ",
        "<strong>", _esc(sessao.get("nome") or carta.get("nome")
                         or ""), "</strong>. A letter from the "
        "house is waiting in your mailbox on this site — the "
        "mailbox listed, as public metadata, on your "
        "registration document. This session is anchored on your "
        "record: it opens ONE letter, the one below, and "
        "nothing else.</p>",
        "<h2>The letter waiting for you</h2>",
        _meta_carta_html(carta),
        "<p>The body is not on this page and it is not public — "
        "it appears only at the READ address below, inside this "
        "session, and opening it writes the read mark in your "
        "mailbox's own record (the letter, the session and the "
        "time). No book event is written by a reading, and no XP "
        "or PP moves.</p>",
        "<h2>This session's state</h2>",
        "<p>Read-only, check any time: <span class=\"url\">",
        urls["estado"], "</span> — it says whether this session "
        "is open, whether the letter was already read in it, and "
        "what the next act is.</p>",
        "<h2>Your move</h2>",
        "<p>READ — open the letter and write the read mark:",
        "<br><span class=\"url\">", urls["ler"], "</span></p>",
        "<p>This reading session is open until ",
        _iso(sessao["expira"]),
        " UTC. Not opening it reads nothing. Nothing secret "
        "exists in this flow, and nothing secret is asked of "
        "you — if any page ever asks for a phrase or a private "
        "key, it is not the house.</p>",
    ])
    return _pagina("GAMETIME — Mailbox reading session", corpo)


def pagina_carta(sessao, carta, leitura):
    doc = _BASE + "/registro/" + carta["identidade_id"]
    nota = ""
    if leitura.get("repetida"):
        nota = ("<p>This letter was already read in this session "
                "at " + _esc(leitura.get("primeira_em") or "")
                + " UTC — this open wrote no second mark.</p>")
    corpo = "".join([
        "<h1>The letter is yours — read.</h1>",
        "<p><span class=\"selo\">MAILBOX</span></p>",
        _meta_carta_html(carta),
        "<pre>", _esc(carta.get("corpo") or ""), "</pre>",
        nota,
        "<p>The read is written in your mailbox's record: this "
        "letter, this session, this time. Your registration "
        "document — where your mailbox is listed:<br>",
        "<span class=\"url\">", doc, "</span></p>",
    ])
    return _pagina("GAMETIME — Letter", corpo)


def pagina_estado(sessao, carta):
    urls = urls_da_sessao(sessao["curto"])
    agora = time.time()
    linhas = [
        "<h1>GAMETIME — Reading session state (read-only)</h1>",
        "<p><span class=\"selo\">SESSION STATE</span></p>",
        "<p>Staged by the house for <strong>",
        _esc(sessao.get("nome") or carta.get("nome") or ""),
        "</strong> — mailbox reading session <code>",
        sessao["curto"], "</code>, for one letter:</p>",
        _meta_carta_html(carta),
        "<p>Opened at ", _iso(sessao["criado"]), " UTC.<br>",
        "Window closes at ", _iso(sessao["expira"]), " UTC.</p>",
    ]
    if sessao.get("lida_em"):
        linhas += [
            "<p><strong>Status: READ — the letter was opened "
            "in this session.</strong></p>",
            "<p>Read at ", _iso(float(sessao["lida_em"])),
            " UTC; the read mark is in the mailbox's record.</p>",
            "<h2>Next act</h2>",
            "<p>Nothing more to click in this session. The "
            "letter stays in your mailbox; its body is read in "
            "a session like this one.</p>",
        ]
    elif agora > float(sessao.get("expira", 0)):
        linhas += [
            "<p><strong>Status: EXPIRED.</strong></p>",
            "<p>The window closed and the letter was not read "
            "by this session — it stays waiting in your "
            "mailbox.</p>",
            "<h2>Next act</h2>",
            "<p>Ask the house for a new reading session — the "
            "letter and your record stay where they are.</p>",
        ]
    else:
        linhas += [
            "<p><strong>Status: OPEN — not read yet.</strong></p>",
            "<p>The session page is <span class=\"url\">",
            urls["pagina"], "</span>.</p>",
            "<h2>Next act</h2>",
            "<p>Open the session page, read it, and then open "
            "READ — one address at a time.</p>",
        ]
    return _pagina("GAMETIME — Reading session state",
                   "".join(linhas))


# ------------------------------------------------------------------
# atendimento das rotas
# ------------------------------------------------------------------

_RE_SESSAO = re.compile(r"^/caixa/([a-z0-9]{8})$")
_RE_LER = re.compile(r"^/caixa/([a-z0-9]{8})/ler$")
_RE_ESTADO = re.compile(r"^/caixa/([a-z0-9]{8})/estado$")

_HTML = {"Content-Type": "text/html; charset=utf-8"}
_JSON = {"Content-Type": "application/json; charset=utf-8"}


def _buscar(curto):
    estado = _carregar()
    sessao = estado["sessoes"].get(curto)
    carta = (estado["cartas"].get(sessao["carta_id"])
             if sessao else None)
    return sessao, carta


def atender(metodo, caminho, qs, headers, corpo,
            registrar_teclado=None, origem_hash=None):
    """Devolve (status, headers, corpo_str). O callback de log
    vem do prefunil (o log de teclado da casa)."""
    if metodo != "GET":
        return (405, _JSON,
                json.dumps({"erro": "metodo_nao_suportado"}))
    ua = (headers or {}).get("User-Agent", "")
    ip = (headers or {}).get("X-Real-IP", "")

    def _log(curto, tecla, resultado):
        if registrar_teclado is None:
            return
        try:
            registrar_teclado({
                "contexto": "caixa", "d": "",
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
            sessao, carta = _buscar(curto)
        if sessao is None or carta is None:
            _log(curto, "pagina", "nao_encontrado")
            return (404, _HTML, _pagina(
                "GAMETIME — Mailbox reading session",
                "<h1>Reading session not found.</h1><p>Ask the "
                "house for a new reading session.</p>"))
        if time.time() > float(sessao.get("expira", 0)):
            _log(curto, "pagina", "expirado")
            return (200, _HTML, _pagina(
                "GAMETIME — Mailbox reading session",
                "<h1>READING SESSION EXPIRED.</h1><p>The "
                "window of this session is over and nothing was "
                "read by it. Ask the house for a new reading "
                "session — the letter stays waiting in your "
                "mailbox.</p>"))
        _log(curto, "pagina", "pagina")
        return (200, _HTML, pagina_sessao(sessao, carta))

    m = _RE_ESTADO.match(caminho or "")
    if m:
        curto = m.group(1)
        with _TRAVA:
            sessao, carta = _buscar(curto)
        if sessao is None or carta is None:
            _log(curto, "estado", "nao_encontrado")
            return (404, _HTML, _pagina(
                "GAMETIME — Reading session state",
                "<h1>Reading session not found.</h1><p>Ask the "
                "house for a new reading session.</p>"))
        _log(curto, "estado", "estado")
        return (200, _HTML, pagina_estado(sessao, carta))

    m = _RE_LER.match(caminho or "")
    if m:
        curto = m.group(1)
        agora = time.time()
        with _TRAVA:
            estado = _carregar()
            sessao = estado["sessoes"].get(curto)
            carta = (estado["cartas"].get(sessao["carta_id"])
                     if sessao else None)
            if sessao is None or carta is None:
                _log(curto, "ler", "nao_encontrado")
                return (404, _HTML, _pagina(
                    "GAMETIME — Mailbox reading session",
                    "<h1>Reading session not found.</h1>"))
            if agora > float(sessao.get("expira", 0)):
                _log(curto, "ler", "expirado")
                return (200, _HTML, _pagina(
                    "GAMETIME — Mailbox reading session",
                    "<h1>READING SESSION EXPIRED.</h1><p>Ask "
                    "the house for a new reading session — the "
                    "letter stays waiting in your mailbox.</p>"))
            if sessao.get("lida_em"):
                _log(curto, "ler", "ja_lida")
                return (200, _HTML, pagina_carta(sessao, carta, {
                    "repetida": True,
                    "primeira_em": _iso(float(sessao["lida_em"])),
                }))
            leitura = {
                "sessao": curto,
                "em_ts": agora,
                "em": _iso(agora),
                "prova_casa": bool(sessao.get("prova_casa")),
            }
            carta.setdefault("leituras", []).append(leitura)
            sessao["lida_em"] = agora
            sessao["lida_sessao_primeira"] = curto
            _salvar(estado)
            _log(curto, "ler", "lida")
            return (200, _HTML, pagina_carta(sessao, carta, {
                "repetida": False,
            }))

    return (404, _JSON, json.dumps({"erro": "rota_nao_encontrada"}))


# ------------------------------------------------------------------
# CLI da casa: depositar / preparar sessão / ver o estado
# ------------------------------------------------------------------

def _cli(argv):
    if len(argv) >= 3 and argv[1] == "depositar":
        with open(argv[2], "r", encoding="utf-8") as f:
            dados = json.load(f)
        carta = depositar(dados)
        print(json.dumps({
            "carta_id": carta["id"],
            "identidade_id": carta["identidade_id"],
            "assunto": carta["assunto"],
            "enviada_em": carta["enviada_em"],
            "depositada_em": carta["depositada_em"],
            "aviso": carta.get("aviso"),
        }, ensure_ascii=False, indent=1))
        return 0
    if len(argv) >= 3 and argv[1] == "aviso":
        with _TRAVA:
            carta = _carregar()["cartas"].get(argv[2])
        if carta is None:
            print("carta_nao_encontrada")
            return 1
        aviso = registrar_aviso(carta)
        print(json.dumps(aviso, ensure_ascii=False, indent=1))
        return 0
    if len(argv) >= 2 and argv[1] == "avisos-pendentes":
        print(json.dumps(avisos_pendentes_email(),
                         ensure_ascii=False, indent=1))
        return 0
    if len(argv) >= 4 and argv[1] == "aviso-enviado":
        aviso = marcar_aviso_enviado(argv[2], argv[3])
        print(json.dumps(aviso, ensure_ascii=False, indent=1))
        return 0
    if len(argv) >= 3 and argv[1] == "preparar":
        with open(argv[2], "r", encoding="utf-8") as f:
            dados = json.load(f)
        sessao, carta = preparar_sessao(dados)
        urls = urls_da_sessao(sessao["curto"])
        print(json.dumps({
            "curto": sessao["curto"],
            "carta_id": carta["id"],
            "assunto": carta["assunto"],
            "expira": sessao["expira"],
            "expira_iso": _iso(sessao["expira"]),
            "prova_casa": sessao["prova_casa"],
            "urls": urls,
        }, ensure_ascii=False, indent=1))
        return 0
    if len(argv) >= 2 and argv[1] == "estado":
        e = _carregar()
        print(json.dumps({
            "cartas": len(e["cartas"]),
            "sessoes": len(e["sessoes"]),
        }))
        return 0
    print("uso: caixa_site.py depositar <carta.json> | "
          "preparar <sessao.json> | aviso <carta_id> | "
          "avisos-pendentes | aviso-enviado <carta_id> <ref> | "
          "estado")
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
