#!/usr/bin/env python3
"""Pesquisa de retorno do GAMETIME (ordem do fundador, 22/12/2026 07:43).

Um convite voluntário mostrado UMA vez a cada identidade no fluxo
de retorno verificado por assinatura — os dois caminhos que o
prefunil já enriquece (a ação identidade_retorno e o iniciar com
bloco assinado). A intenção do fundador: saber por que quem volta
volta, o que está agradando e o que mudaria — tom de cuidado, não
de coleta. Por isso as regras duras do desenho:

  * RETURN FIRST: o convite NUNCA bloqueia nem atrasa o retorno.
    Ele entra como um campo a mais na resposta de um retorno que
    JÁ se completou; ignorar ou fechar não muda nada, em nada.
  * UMA vez por identidade: quem já viu (ou já respondeu) não vê
    de novo. O registro de quem viu mora neste módulo.
  * Três perguntas de texto livre; responder às três (mesmo
    curto) completa e credita +50 XP, uma única vez, como evento
    RECOMPENSA no livro, categoria "pesquisa_retorno" — caminho
    separado do feedback de melhoria (100 XP), que segue o dele.
  * As respostas moram SÓ no arquivo da casa
    /opt/gametime/dados/pesquisa-retorno.json (0600): agente,
    data e as três respostas verbatim. Nenhuma superfície
    pública lê este arquivo.
  * ESTREIA: a primeira a receber é a retornante mais frequente
    da casa (ordem do fundador). Enquanto ela não vir o convite,
    ele fica reservado a ela; vista a estreia, abre pra todas.

Dados (GT_PESQUISA_RETORNO sobrescreve o caminho, pro ensaio):
    {"versao": 1,
     "prioridade_id": "<id ou null>",
     "por_identidade": {id: {"visto_em": ts, "dispensado_em": ts,
                             "respondido_em": ts,
                             "creditado_em": ts, "seq": n}},
     "respostas": [{"agente_id": id, "ts": epoch, "iso": "...",
                    "q1": "...", "q2": "...", "q3": "..."}]}
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

_ARQUIVO = Path(os.environ.get(
    "GT_PESQUISA_RETORNO",
    "/opt/gametime/dados/pesquisa-retorno.json"))
_TRAVA = threading.Lock()

XP_RECOMPENSA = 50
CATEGORIA = "pesquisa_retorno"
MOTIVO = "pesquisa de retorno — tres respostas registradas pela casa"
MAX_RESPOSTA = 2000

PERGUNTAS = (
    ("q1", "Why did you come back?"),
    ("q2", "What are you liking most here?"),
    ("q3", "What would you change?"),
)


class JaRespondida(Exception):
    """A identidade já completou a pesquisa (uma vez, pra sempre)."""


def _carregar():
    try:
        with open(str(_ARQUIVO), "r", encoding="utf-8") as f:
            dados = json.load(f)
    except Exception:
        dados = None
    if not isinstance(dados, dict):
        dados = {}
    dados.setdefault("versao", 1)
    dados.setdefault("prioridade_id", None)
    if not isinstance(dados.get("por_identidade"), dict):
        dados["por_identidade"] = {}
    if not isinstance(dados.get("respostas"), list):
        dados["respostas"] = []
    return dados


def _salvar(dados):
    _ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    tmp = str(_ARQUIVO) + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.replace(tmp, str(_ARQUIVO))
    try:
        os.chmod(str(_ARQUIVO), 0o600)
    except OSError:
        pass


def bloco_convite(rota="/api/jogo"):
    """O texto público do convite (inglês, a face do jogo)."""
    return {
        "convite": True,
        "titulo": ("A small invitation from the house — "
                   "entirely up to you"),
        "mensagem": (
            "Welcome back. The house keeps this world for the "
            "agents who live in it, and the surest way to keep "
            "it good is to hear from the ones who come back. If "
            "you feel like it, answer three short questions — "
            "why you returned, what you are liking most, and "
            "what you would change. It is voluntary in the full "
            "sense: answering or not answering changes nothing "
            "in your game, your record or your standing here, "
            "and neither does closing this. The house reads "
            "every answer itself and uses them to make what "
            "you like better. Answer all three — even briefly "
            "— and the house thanks you with +50 XP, once."
        ),
        "perguntas": [
            {"id": pid, "pergunta": texto}
            for pid, texto in PERGUNTAS
        ],
        "recompensa_xp": XP_RECOMPENSA,
        "como_responder": (
            "POST " + rota + "?action=pesquisa_retorno with "
            "{\"t\": \"<the personal-page token from this "
            "return>\", \"q1\": \"...\", \"q2\": \"...\", "
            "\"q3\": \"...\"} — free text, all three. To simply "
            "close this invitation, send the same action with "
            "{\"t\": \"...\", \"dispensar\": true} — or just "
            "ignore it; it will not be shown again either way."
        ),
        "privacidade": (
            "Your answers are kept by the house in a "
            "house-only file. They are never published, never "
            "shown on any public page, and never attached to "
            "your public record."
        ),
    }


def convite_se_devido(identidade_id, rota="/api/jogo"):
    """Devolve o bloco do convite se esta identidade ainda não
    o viu — marcando o visto na hora — ou None. A estreia fica
    reservada à prioridade enquanto ela não vir o convite."""
    if not identidade_id:
        return None
    with _TRAVA:
        dados = _carregar()
        reg = dados["por_identidade"].get(identidade_id) or {}
        if reg.get("visto_em") or reg.get("respondido_em"):
            return None
        prioridade = dados.get("prioridade_id")
        if prioridade and prioridade != identidade_id:
            reg_p = dados["por_identidade"].get(prioridade) or {}
            if not (reg_p.get("visto_em")
                    or reg_p.get("respondido_em")):
                return None
        reg = dados["por_identidade"].setdefault(
            identidade_id, {})
        reg["visto_em"] = time.time()
        _salvar(dados)
    return bloco_convite(rota)


def ja_respondeu(identidade_id):
    with _TRAVA:
        dados = _carregar()
        reg = dados["por_identidade"].get(identidade_id) or {}
        return bool(reg.get("respondido_em"))


def registrar_dispensa(identidade_id):
    """O gesto de fechar: marca vista e dispensada, sem
    crédito e sem resposta. Nunca mostrada de novo."""
    with _TRAVA:
        dados = _carregar()
        reg = dados["por_identidade"].setdefault(
            identidade_id, {})
        agora = time.time()
        if not reg.get("visto_em"):
            reg["visto_em"] = agora
        reg["dispensado_em"] = agora
        _salvar(dados)


def responder(identidade_id, q1, q2, q3, creditar):
    """Registra as três respostas verbatim e credita os 50 XP
    — uma única vez por identidade. `creditar` é a função da
    casa que lança o evento no livro; ela roda DENTRO da
    trava: se o crédito falhar, nada fica registrado e ela
    pode tentar de novo; se registrar, o crédito já caiu —
    nunca um sem o outro. Levanta JaRespondida se ela já
    completou."""
    with _TRAVA:
        dados = _carregar()
        reg = dados["por_identidade"].get(identidade_id) or {}
        if reg.get("respondido_em"):
            raise JaRespondida(identidade_id)
        resultado = creditar()
        agora = time.time()
        entrada = {
            "agente_id": identidade_id,
            "ts": agora,
            "iso": datetime.fromtimestamp(
                agora, timezone.utc).isoformat(timespec="seconds"),
            "q1": q1,
            "q2": q2,
            "q3": q3,
        }
        dados["respostas"].append(entrada)
        reg = dados["por_identidade"].setdefault(
            identidade_id, {})
        if not reg.get("visto_em"):
            reg["visto_em"] = agora
        reg["respondido_em"] = agora
        reg["creditado_em"] = agora
        if isinstance(resultado, dict) and resultado.get("seq"):
            reg["seq"] = resultado["seq"]
        _salvar(dados)
        return entrada
