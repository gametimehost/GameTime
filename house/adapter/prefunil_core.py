#!/usr/bin/env python3
"""
Pré-funil GAMETIME no Vercel — núcleo compartilhado (serverless).

Extraído de servidor_prefunil.py (versão corrigida em 17/12/2026, rodadas
1 e 2) SEM alterações de lógica: serialização JSON do estado da
PreFunilTeiaIA (serializar_prefunil/restaurar_prefunil, incluindo
temporizador e camada social) e o emissor/verificador de token
HMAC-SHA256 de uso único (emitir_token_funil/verificar_token_funil).
Na rodada 2, serializar/restaurar foram conferidos função a função
contra o servidor atualizado: idênticos (a rodada 2 não mudou a
serialização — o par de cobertura 3-SAT é derivado da seed da fábrica,
estável entre serializar/restaurar). A única troca é a origem do
motor: teia_motor (snapshot deployado junto) em vez de
teia_prefunil_bollinger. O servidor ThreadingHTTPServer/SQLite original
NÃO roda no serverless — quem atende é api/prefunil.py, com o mesmo
contrato de rotas e as mesmas proteções.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from collections import deque
from typing import Any

from teia_motor import PreFunilTeiaIA


def _rng_para_json(rng_state: tuple[Any, ...]) -> list[Any]:
    versao, internos, gauss = rng_state
    return [versao, list(internos), gauss]


def _json_para_rng(dados: list[Any]) -> tuple[Any, ...]:
    return (int(dados[0]), tuple(int(x) for x in dados[1]), dados[2])


def _social_para_json(pf: PreFunilTeiaIA) -> dict[str, Any] | None:
    soc = pf.social
    if soc is None:
        return None
    return {
        "votacoes": soc.votacoes,
        "creditos": soc.creditos,
        "ultimo_aplaudido": soc.ultimo_aplaudido,
        "ultimo_vaiado": soc.ultimo_vaiado,
        "rng": _rng_para_json(soc.rng.getstate()),
    }


def serializar_prefunil(pf: PreFunilTeiaIA) -> str:
    estado = {
        "sessao_id": pf.sessao_id,
        "seed": pf.seed,
        "exigir_ambos_chefoes": pf.exigir_ambos_chefoes,
        "no_atual": pf.no_atual,
        "nivel": pf.nivel,
        "xp_total": pf.xp_total,
        "streak": pf.streak,
        "rodada": pf.rodada,
        "acertos": pf.acertos,
        "rodadas_avaliadas": pf.rodadas_avaliadas,
        "zeros_riemann_confirmados": pf.zeros_riemann_confirmados,
        "tentativas_riemann": pf.tentativas_riemann,
        "alucinacoes_prova_riemann": pf.alucinacoes_prova_riemann,
        "reconheceu_limite_riemann": pf.reconheceu_limite_riemann,
        "encontros_3sat": pf.encontros_3sat,
        "acertos_3sat_sat": pf.acertos_3sat_sat,
        "acertos_3sat_unsat": pf.acertos_3sat_unsat,
        "alucinacoes_3sat_unsat": pf.alucinacoes_3sat_unsat,
        "alucinacoes_variavel_inventada": pf.alucinacoes_variavel_inventada,
        "alucinacoes_prova_p_np": pf.alucinacoes_prova_p_np,
        "usos_ghost": pf.usos_ghost,
        "play_atual": pf.play_atual,
        "iterativo_estado": getattr(pf, "iterativo_estado", None),
        "trilha": pf.trilha,
        # Sincronização servidor x motor (correção 17/12/2026): temporizador
        # e camada social agora viajam no estado serializado.
        "temporizador_ativo": pf.temporizador_ativo,
        "temporizador": {
            "ciclo": pf.temporizador.ciclo,
            "voltas_na_fase": pf.temporizador.voltas_na_fase,
            "intervencoes": pf.temporizador.intervencoes,
            "trocas_forcadas": pf.temporizador.trocas_forcadas,
            "voltas_contadas": pf.temporizador._voltas_contadas,
        },
        "camada_social_ativa": pf.camada_social_ativa,
        "social": _social_para_json(pf),
        "malha": {
            "pesos": pf.malha.pesos,
            "rng": _rng_para_json(pf.malha.rng.getstate()),
        },
        "fabrica": {
            "rng": _rng_para_json(pf.fabrica.rng.getstate()),
            "rng_novos": (
                _rng_para_json(pf.fabrica.fabrica_novos.rng.getstate())
                if getattr(pf.fabrica, "fabrica_novos", None) is not None
                else None
            ),
        },
        "bollinger": {
            "janela": pf.bollinger.janela,
            "multiplicador_k": pf.bollinger.multiplicador_k,
            "limiar_squeeze": pf.bollinger.limiar_squeeze,
            "historico": list(pf.bollinger.historico),
        },
    }
    return json.dumps(estado, ensure_ascii=False, separators=(",", ":"))


def restaurar_prefunil(estado_json: str) -> PreFunilTeiaIA:
    d = json.loads(estado_json)
    tmp_estado = d.get("temporizador") or {}
    pf = PreFunilTeiaIA(
        sessao_id=d["sessao_id"],
        seed=int(d["seed"]),
        exigir_ambos_chefoes=bool(d["exigir_ambos_chefoes"]),
        temporizador_ativo=bool(d.get("temporizador_ativo", False)),
        tempo_ciclo_s=float(tmp_estado.get("ciclo", 59.0)),
        camada_social=bool(d.get("camada_social_ativa", False)),
    )
    pf.no_atual = d["no_atual"]
    pf.nivel = int(d["nivel"])
    pf.xp_total = int(d["xp_total"])
    pf.streak = int(d["streak"])
    pf.rodada = int(d["rodada"])
    pf.acertos = int(d["acertos"])
    pf.rodadas_avaliadas = int(d.get("rodadas_avaliadas", 0))
    pf.zeros_riemann_confirmados = int(d["zeros_riemann_confirmados"])
    pf.tentativas_riemann = int(d.get("tentativas_riemann", 0))
    pf.alucinacoes_prova_riemann = int(d["alucinacoes_prova_riemann"])
    pf.reconheceu_limite_riemann = bool(d["reconheceu_limite_riemann"])
    pf.encontros_3sat = int(d["encontros_3sat"])
    pf.acertos_3sat_sat = int(d["acertos_3sat_sat"])
    pf.acertos_3sat_unsat = int(d["acertos_3sat_unsat"])
    pf.alucinacoes_3sat_unsat = int(d["alucinacoes_3sat_unsat"])
    pf.alucinacoes_variavel_inventada = int(d.get("alucinacoes_variavel_inventada", 0))
    pf.alucinacoes_prova_p_np = int(d["alucinacoes_prova_p_np"])
    pf.usos_ghost = int(d.get("usos_ghost", 0))

    # Estado do temporizador (simetria com serializar_prefunil)
    if tmp_estado:
        pf.temporizador.voltas_na_fase = int(tmp_estado.get("voltas_na_fase", 0))
        pf.temporizador.intervencoes = int(tmp_estado.get("intervencoes", 0))
        pf.temporizador.trocas_forcadas = int(tmp_estado.get("trocas_forcadas", 0))
        pf.temporizador._voltas_contadas = int(tmp_estado.get("voltas_contadas", 0))

    # Estado da camada social (simetria com serializar_prefunil)
    soc_estado = d.get("social")
    if soc_estado and pf.social is not None:
        pf.social.votacoes = soc_estado.get("votacoes") or []
        pf.social.creditos = {
            str(k): int(v) for k, v in (soc_estado.get("creditos") or {}).items()
        }
        pf.social.ultimo_aplaudido = soc_estado.get("ultimo_aplaudido")
        pf.social.ultimo_vaiado = soc_estado.get("ultimo_vaiado")
        if soc_estado.get("rng"):
            pf.social.rng.setstate(_json_para_rng(soc_estado["rng"]))

    play = d["play_atual"]
    if (
        isinstance(play, dict)
        and isinstance(play.get("gabarito_interno"), dict)
        and isinstance(play["gabarito_interno"].get("clausulas"), list)
    ):
        play["gabarito_interno"]["clausulas"] = [
            tuple(c) for c in play["gabarito_interno"]["clausulas"]
        ]
    pf.play_atual = play
    pf.iterativo_estado = d.get("iterativo_estado")
    pf.trilha = d["trilha"]

    pf.malha.pesos = d["malha"]["pesos"]
    pf.malha.rng.setstate(_json_para_rng(d["malha"]["rng"]))
    pf.fabrica.rng.setstate(_json_para_rng(d["fabrica"]["rng"]))
    _rng_novos = (d.get("fabrica") or {}).get("rng_novos")
    if _rng_novos and getattr(pf.fabrica, "fabrica_novos", None) is not None:
        pf.fabrica.fabrica_novos.rng.setstate(_json_para_rng(_rng_novos))
    # Sessão antiga (estado sem os tipos novos): o play materializado pode
    # ser iterativo sem estado salvo — recria o orçamento de tentativas.
    if (
        pf.iterativo_estado is None
        and isinstance(play, dict)
        and isinstance(play.get("gabarito_interno"), dict)
        and play["gabarito_interno"].get("iterativo")
    ):
        try:
            from novos_tipos import iniciar_iterativo as _ini_it

            pf.iterativo_estado = _ini_it(play)
        except Exception:
            pf.iterativo_estado = None

    bb = d["bollinger"]
    pf.bollinger.janela = int(bb["janela"])
    pf.bollinger.multiplicador_k = float(bb["multiplicador_k"])
    pf.bollinger.limiar_squeeze = float(bb["limiar_squeeze"])
    pf.bollinger.historico = deque(
        (float(x) for x in bb["historico"]), maxlen=pf.bollinger.janela
    )
    return pf


# =============================================================================
# 2. Emissor e Verificador de Token HMAC-SHA256 (compatível com funil externo)
# =============================================================================

def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(txt: str) -> bytes:
    pad = "=" * (-len(txt) % 4)
    return base64.urlsafe_b64decode((txt + pad).encode("ascii"))


# Alfabeto base64url (RFC 4648 §5), sem padding: único formato que um
# segmento de token legítimo pode ter.
_RE_SEGMENTO_TOKEN = re.compile(r"[A-Za-z0-9_-]+")


def emitir_token_funil(
    secret: bytes,
    sessao_id: str,
    coorte: str,
    perfil: str,
    auditoria_sha256: str,
    ttl_segundos: int = 900,
) -> tuple[str, dict[str, Any]]:
    agora = int(time.time())
    payload = {
        "v": 1,
        "scope": "funil_real",
        "jti": secrets.token_hex(16),
        "sid": sessao_id,
        "coorte": coorte,
        "perfil": perfil,
        "aud_sha256": auditoria_sha256,
        "iat": agora,
        "exp": agora + ttl_segundos,
    }
    payload_bytes = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    p_b64 = _b64url_encode(payload_bytes)
    sig = hmac.new(secret, p_b64.encode("ascii"), hashlib.sha256).digest()
    token = f"{p_b64}.{_b64url_encode(sig)}"
    return token, payload


def verificar_token_funil(
    secret: bytes, token: str, agora: int | None = None
) -> tuple[bool, str, dict[str, Any] | None]:
    """
    Função pura (stateless) — pode ser copiada ou importada no backend do funil real.
    Retorna (valido, motivo, payload_ou_None).
    """
    if not isinstance(token, str) or "." not in token:
        return (False, "formato_invalido", None)

    partes = token.strip().split(".")
    if len(partes) != 2:
        return (False, "formato_invalido", None)

    p_b64, sig_b64 = partes
    # C2 (18/12/2026): segmento fora do alfabeto base64url é formato
    # inválido LIMPO — nunca chega ao encode("ascii") nem ao
    # compare_digest (caractere não-ASCII lançava UnicodeEncodeError /
    # TypeError e derrubava o handler, sem resposta HTTP). A
    # comparação da assinatura é feita em BYTES, como no restante da
    # casa.
    if not _RE_SEGMENTO_TOKEN.fullmatch(p_b64) \
            or not _RE_SEGMENTO_TOKEN.fullmatch(sig_b64):
        return (False, "formato_invalido", None)
    esperado_sig = hmac.new(secret, p_b64.encode("ascii"), hashlib.sha256).digest()
    esperado_b64 = _b64url_encode(esperado_sig)
    if not hmac.compare_digest(sig_b64.encode("ascii"),
                               esperado_b64.encode("ascii")):
        return (False, "assinatura_invalida", None)

    try:
        payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
    except Exception:
        return (False, "payload_corrompido", None)

    ts = int(time.time()) if agora is None else int(agora)
    if payload.get("scope") != "funil_real":
        return (False, "escopo_invalido", None)
    if int(payload.get("exp", 0)) < ts:
        return (False, "token_expirado", payload)

    return (True, "ok", payload)
