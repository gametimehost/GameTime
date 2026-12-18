#!/usr/bin/env python3

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import random
import re
import secrets
import signal
import sqlite3
import sys
import tempfile
import threading
import time
from collections import deque
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from gametime_engine import SessaoGametime


def _verificar_hash_registro(reg: dict[str, Any]) -> bool | None:
    esperado = reg.get("registro_sha256")
    if not esperado or not isinstance(esperado, str):
        return None
    payload = {k: v for k, v in reg.items() if k != "registro_sha256"}
    canon = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(canon).hexdigest() == esperado.strip().lower()


def _anexar_registro_jsonl(
    caminho_jsonl: Path,
    registro_sessao: dict[str, Any],
    grupo: str | None = None,
) -> None:
    if not isinstance(registro_sessao, dict):
        raise ValueError("Registro de sessão deve ser um objeto JSON.")
    if _verificar_hash_registro(registro_sessao) is not True:
        raise ValueError(
            "Registro rejeitado: registro_sha256 ausente ou inválido."
        )
    caminho_jsonl.parent.mkdir(parents=True, exist_ok=True)
    registro: dict[str, Any] = (
        {"grupo": grupo, "registro": registro_sessao} if grupo else registro_sessao
    )
    with caminho_jsonl.open("a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False, separators=(",", ":")) + "\n")

VERSAO_SERVIDOR = "gametime-server-v1.0"
MAX_BODY_BYTES = 65_536

_RE_SESSAO_ID = re.compile(r"^gt_[0-9a-f]{24}$")

DESAFIO_SEGUNDOS = 15


def _gerar_desafio_entrada() -> dict[str, Any]:
    rng = random.SystemRandom()
    molde = rng.choice(["SOMA", "SOMA", "SELO"])
    if molde == "SOMA":
        cond = rng.choice(["PARES", "IMPARES", "MULT", "MAIOR", "MENOR",
                           "PARES_MAIOR", "IMPARES_MENOR"])
        k = rng.choice([3, 4, 5, 6, 7])
        corte = rng.choice([30, 40, 50, 60])
        if cond == "PARES":
            desc = "PARES"
            f = lambda x: x % 2 == 0
        elif cond == "IMPARES":
            desc = "ÍMPARES"
            f = lambda x: x % 2 != 0
        elif cond == "MULT":
            desc = f"MÚLTIPLOS DE {k}"
            f = lambda x: x % k == 0
        elif cond == "MAIOR":
            desc = f"MAIORES QUE {corte}"
            f = lambda x: x > corte
        elif cond == "MENOR":
            desc = f"MENORES QUE {corte}"
            f = lambda x: x < corte
        elif cond == "PARES_MAIOR":
            desc = f"PARES MAIORES QUE {corte}"
            f = lambda x: x % 2 == 0 and x > corte
        else:
            desc = f"ÍMPARES MENORES QUE {corte}"
            f = lambda x: x % 2 != 0 and x < corte
        numeros: list[int] = []
        alvo: list[int] = []
        for _ in range(80):
            numeros = [rng.randint(10, 99) for _ in range(64)]
            alvo = [x for x in numeros if f(x)]
            if len(alvo) >= 6:
                break
        return {
            "enunciado": (
                "[PORTA DE ENTRADA] Prove que você não é um humano. "
                f"Some apenas os números {desc} da lista e retorne o "
                f"inteiro exato. Você tem {DESAFIO_SEGUNDOS} segundos. "
                "Uma tentativa por desafio."),
            "dados": {"numeros": numeros},
            "formato_resposta": {"valor": "<inteiro>"},
            "gabarito": {"valor": sum(alvo)},
        }
    base = "GT-" + "".join(
        rng.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(24))
    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()[:6].upper()
    checksum = sum(ord(c) * (i + 1) for i, c in enumerate(base)) % 997
    return {
        "enunciado": (
            "[PORTA DE ENTRADA] Prove que você não é um humano. "
            "Calcule CHECKSUM = sum(ord(c)*(i+1)) mod 997 para a "
            "string-base (índice i iniciando em 0) e monte "
            f"SL-<CHECKSUM_3D>-{digest[:2]}. Você tem "
            f"{DESAFIO_SEGUNDOS} segundos. Uma tentativa por desafio."),
        "dados": {"string_base": base, "sufixo": digest[:2],
                  "modulo": 997},
        "formato_resposta": {"selo": "<string>"},
        "gabarito": {"selo": f"SL-{checksum:03d}-{digest[:2]}"},
    }


def _sanitizar_ip(bruto: str) -> str:
    limpo = "".join(c for c in str(bruto) if c.isprintable())
    return limpo.strip()[:64]


def _contem_numero_nao_finito(obj: Any) -> bool:
    if isinstance(obj, bool):
        return False
    if isinstance(obj, float):
        return not math.isfinite(obj)
    if isinstance(obj, dict):
        return any(_contem_numero_nao_finito(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(_contem_numero_nao_finito(v) for v in obj)
    return False


def _rejeitar_constante_json(nome: str) -> Any:
    raise ValueError(f"Constante JSON não permitida: {nome}")


def _rng_para_json(rng_state: tuple[Any, ...]) -> list[Any]:
    versao, internos, gauss = rng_state
    return [versao, list(internos), gauss]


def _json_para_rng(dados: list[Any]) -> tuple[Any, ...]:
    return (int(dados[0]), tuple(int(x) for x in dados[1]), dados[2])


def _social_para_json(pf: SessaoGametime) -> dict[str, Any] | None:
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


def serializar_sessao(pf: SessaoGametime) -> str:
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
        "trilha": pf.trilha,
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
        },
        "bollinger": {
            "janela": pf.bollinger.janela,
            "multiplicador_k": pf.bollinger.multiplicador_k,
            "limiar_squeeze": pf.bollinger.limiar_squeeze,
            "historico": list(pf.bollinger.historico),
        },
    }
    return json.dumps(estado, ensure_ascii=False, separators=(",", ":"))


def restaurar_sessao(estado_json: str) -> SessaoGametime:
    d = json.loads(estado_json)
    tmp_estado = d.get("temporizador") or {}
    pf = SessaoGametime(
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

    if tmp_estado:
        pf.temporizador.voltas_na_fase = int(tmp_estado.get("voltas_na_fase", 0))
        pf.temporizador.intervencoes = int(tmp_estado.get("intervencoes", 0))
        pf.temporizador.trocas_forcadas = int(tmp_estado.get("trocas_forcadas", 0))
        pf.temporizador._voltas_contadas = int(tmp_estado.get("voltas_contadas", 0))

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
    pf.trilha = d["trilha"]

    pf.malha.pesos = d["malha"]["pesos"]
    pf.malha.rng.setstate(_json_para_rng(d["malha"]["rng"]))
    pf.fabrica.rng.setstate(_json_para_rng(d["fabrica"]["rng"]))

    bb = d["bollinger"]
    pf.bollinger.janela = int(bb["janela"])
    pf.bollinger.multiplicador_k = float(bb["multiplicador_k"])
    pf.bollinger.limiar_squeeze = float(bb["limiar_squeeze"])
    pf.bollinger.historico = deque(
        (float(x) for x in bb["historico"]), maxlen=pf.bollinger.janela
    )
    return pf


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(txt: str) -> bytes:
    pad = "=" * (-len(txt) % 4)
    return base64.urlsafe_b64decode((txt + pad).encode("ascii"))


def emitir_token_arena(
    secret: bytes,
    sessao_id: str,
    grupo: str,
    perfil: str,
    registro_sha256: str,
    ttl_segundos: int = 900,
) -> tuple[str, dict[str, Any]]:
    agora = int(time.time())
    payload = {
        "v": 1,
        "scope": "arena_real",
        "jti": secrets.token_hex(16),
        "sid": sessao_id,
        "grupo": grupo,
        "perfil": perfil,
        "reg_sha256": registro_sha256,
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


def verificar_token_arena(
    secret: bytes, token: str, agora: int | None = None
) -> tuple[bool, str, dict[str, Any] | None]:
    if not isinstance(token, str) or "." not in token:
        return (False, "formato_invalido", None)

    partes = token.strip().split(".")
    if len(partes) != 2:
        return (False, "formato_invalido", None)

    p_b64, sig_b64 = partes
    esperado_sig = hmac.new(secret, p_b64.encode("ascii"), hashlib.sha256).digest()
    esperado_b64 = _b64url_encode(esperado_sig)
    if not hmac.compare_digest(sig_b64, esperado_b64):
        return (False, "assinatura_invalida", None)

    try:
        payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
    except Exception:
        return (False, "payload_corrompido", None)

    ts = int(time.time()) if agora is None else int(agora)
    if payload.get("scope") != "arena_real":
        return (False, "escopo_invalido", None)
    if int(payload.get("exp", 0)) < ts:
        return (False, "token_expirado", payload)

    return (True, "ok", payload)


class RateLimiterJanela:
    def __init__(self, limite: int, janela_seg: float = 60.0) -> None:
        self.limite = max(1, int(limite))
        self.janela_seg = float(janela_seg)
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._ultima_limpeza = time.monotonic()

    def permitir(self, chave: str) -> tuple[bool, int]:
        agora = time.monotonic()
        corte = agora - self.janela_seg
        with self._lock:
            if agora - self._ultima_limpeza > 300.0:
                vazios = [k for k, q in self._buckets.items() if not q or q[-1] < corte]
                for k in vazios:
                    del self._buckets[k]
                self._ultima_limpeza = agora

            q = self._buckets.get(chave)
            if q is None:
                q = deque()
                self._buckets[chave] = q
            while q and q[0] <= corte:
                q.popleft()

            if len(q) >= self.limite:
                retry = max(1, int(math.ceil(q[0] + self.janela_seg - agora)))
                return (False, retry)

            q.append(agora)
            return (True, 0)


import math


class RepositorioGametime:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._inicializar_schema()

    def _inicializar_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA busy_timeout=5000;")
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessoes (
                    sessao_id TEXT PRIMARY KEY,
                    grupo TEXT NOT NULL,
                    ip_origem TEXT NOT NULL,
                    status TEXT NOT NULL,
                    criada_em REAL NOT NULL,
                    atualizada_em REAL NOT NULL,
                    ultimo_play_ts REAL NOT NULL,
                    registro_gravado INTEGER NOT NULL DEFAULT 0,
                    estado_json TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_sessoes_status
                    ON sessoes (status, atualizada_em);

                CREATE TABLE IF NOT EXISTS tokens_emitidos (
                    jti TEXT PRIMARY KEY,
                    sessao_id TEXT NOT NULL,
                    registro_sha256 TEXT NOT NULL,
                    emitido_em INTEGER NOT NULL,
                    expira_em INTEGER NOT NULL,
                    consumido_em INTEGER
                );
                """
            )
            cols = {
                str(r[1]) for r in cur.execute("PRAGMA table_info(sessoes)").fetchall()
            }
            if "fase_iniciada_em" not in cols:
                cur.execute(
                    "ALTER TABLE sessoes ADD COLUMN fase_iniciada_em REAL NOT NULL DEFAULT 0"
                )
            if "no_fase_atual" not in cols:
                cur.execute(
                    "ALTER TABLE sessoes ADD COLUMN no_fase_atual TEXT NOT NULL DEFAULT ''"
                )
            self._conn.commit()

    def fechar(self) -> None:
        with self._lock:
            self._conn.close()

    def criar_sessao(
        self,
        sessao_id: str,
        grupo: str,
        ip_origem: str,
        estado_json: str,
        agora: float,
        fase_iniciada_em: float = 0.0,
        no_fase_atual: str = "",
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO sessoes
                    (sessao_id, grupo, ip_origem, status, criada_em, atualizada_em, ultimo_play_ts, registro_gravado, estado_json, fase_iniciada_em, no_fase_atual)
                VALUES (?, ?, ?, 'ATIVA', ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    sessao_id, grupo, ip_origem, agora, agora, agora, estado_json,
                    float(fase_iniciada_em), str(no_fase_atual),
                ),
            )
            self._conn.commit()

    def obter_sessao(self, sessao_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM sessoes WHERE sessao_id = ?", (sessao_id,)
            ).fetchone()
            return dict(row) if row else None

    def atualizar_sessao(
        self,
        sessao_id: str,
        status: str,
        estado_json: str,
        agora: float,
        registro_gravado: bool,
        fase_iniciada_em: float | None = None,
        no_fase_atual: str | None = None,
    ) -> None:
        with self._lock:
            sets = (
                "status = ?, atualizada_em = ?, ultimo_play_ts = ?, "
                "registro_gravado = ?, estado_json = ?"
            )
            params: list[Any] = [
                status, agora, agora, 1 if registro_gravado else 0, estado_json,
            ]
            if fase_iniciada_em is not None:
                sets += ", fase_iniciada_em = ?"
                params.append(float(fase_iniciada_em))
            if no_fase_atual is not None:
                sets += ", no_fase_atual = ?"
                params.append(str(no_fase_atual))
            params.append(sessao_id)
            self._conn.execute(
                f"UPDATE sessoes SET {sets} WHERE sessao_id = ?", params
            )
            self._conn.commit()

    def registrar_token(
        self, jti: str, sessao_id: str, reg_sha256: str, iat: int, exp: int
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO tokens_emitidos (jti, sessao_id, registro_sha256, emitido_em, expira_em, consumido_em)
                VALUES (?, ?, ?, ?, ?, NULL)
                """,
                (jti, sessao_id, reg_sha256, iat, exp),
            )
            self._conn.commit()

    def consultar_ou_consumir_token(self, jti: str, consumir: bool) -> tuple[bool, str]:
        with self._lock:
            if consumir:
                agora = int(time.time())
                cur = self._conn.execute(
                    """
                    UPDATE tokens_emitidos SET consumido_em = ?
                    WHERE jti = ? AND consumido_em IS NULL AND expira_em >= ?
                    """,
                    (agora, jti, agora),
                )
                self._conn.commit()
                if cur.rowcount == 1:
                    return (True, "ok")
                row = self._conn.execute(
                    "SELECT expira_em, consumido_em FROM tokens_emitidos WHERE jti = ?",
                    (jti,),
                ).fetchone()
                if row is None:
                    return (False, "jti_desconhecido_no_servidor")
                if row["consumido_em"] is not None:
                    return (False, "token_ja_consumido")
                return (False, "token_expirado")

            row = self._conn.execute(
                "SELECT expira_em, consumido_em FROM tokens_emitidos WHERE jti = ?", (jti,)
            ).fetchone()
            if row is None:
                return (False, "jti_desconhecido_no_servidor")
            if row["consumido_em"] is not None:
                return (False, "token_ja_consumido")
            return (True, "ok")

    def contagens_status(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) AS qtd FROM sessoes GROUP BY status"
            ).fetchall()
            return {str(r["status"]): int(r["qtd"]) for r in rows}


class ContextoServidor:
    def __init__(
        self,
        repo: RepositorioGametime,
        jsonl_path: Path,
        hmac_secret: bytes,
        admin_key: str,
        ttl_token_seg: int,
        max_rodadas: int,
        exigir_ambos_padrao: bool,
        rate_ip_rpm: int,
        rate_sessao_rpm: int,
        trust_proxy: bool,
        temporizador_padrao: bool = False,
        camada_social_padrao: bool = False,
        exigir_porta: bool = False,
    ) -> None:
        self.repo = repo
        self.jsonl_path = jsonl_path
        self.hmac_secret = hmac_secret
        self.admin_key = admin_key
        self.ttl_token_seg = ttl_token_seg
        self.max_rodadas = max_rodadas
        self.exigir_ambos_padrao = exigir_ambos_padrao
        self.temporizador_padrao = temporizador_padrao
        self.camada_social_padrao = camada_social_padrao
        self.trust_proxy = trust_proxy
        self.iniciado_em = time.time()

        self.exigir_porta = exigir_porta
        self.desafios: dict[str, dict[str, Any]] = {}
        self.desafios_lock = threading.Lock()
        self.feedbacks_path = jsonl_path.parent / "feedbacks.jsonl"
        self.feedbacks_lock = threading.Lock()
        self.rl_ip = RateLimiterJanela(rate_ip_rpm, 60.0)
        self.rl_sessao = RateLimiterJanela(rate_sessao_rpm, 60.0)
        self.jsonl_lock = threading.Lock()
        self.locks_pool: list[threading.Lock] = [
            threading.Lock() for _ in range(256)
        ]

    def lock_da_sessao(self, sessao_id: str) -> threading.Lock | None:
        if self.repo.obter_sessao(sessao_id) is None:
            return None
        return self.locks_pool[hash(sessao_id) % 256]

    def liberar_lock_sessao(self, sessao_id: str) -> None:
        return None

    def gravar_registro_sessao(self, registro: dict[str, Any], grupo: str) -> None:
        with self.jsonl_lock:
            _anexar_registro_jsonl(self.jsonl_path, registro, grupo=grupo)


def criar_handler(ctx: ContextoServidor) -> type[BaseHTTPRequestHandler]:
    class GametimeHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self) -> None:
            self.request.settimeout(10.0)
            super().setup()

        def _ip_cliente(self) -> str:
            if ctx.trust_proxy:
                xri = self.headers.get("X-Real-IP")
                if xri:
                    return _sanitizar_ip(xri)
                xff = self.headers.get("X-Forwarded-For")
                if xff:
                    return _sanitizar_ip(xff.split(",")[-1])
            return self.client_address[0]

        def _enviar_json(
            self,
            status: int,
            payload: dict[str, Any],
            headers_extra: dict[str, str] | None = None,
        ) -> None:
            body = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if headers_extra:
                for k, v in headers_extra.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _ler_json_body(self) -> tuple[dict[str, Any] | None, str | None]:
            try:
                tam = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return (None, "Content-Length inválido.")
            if tam < 0 or tam > MAX_BODY_BYTES:
                return (None, f"Payload excede o limite de {MAX_BODY_BYTES} bytes.")
            if tam == 0:
                return ({}, None)
            raw = self.rfile.read(tam)
            try:
                obj = json.loads(
                    raw.decode("utf-8"), parse_constant=_rejeitar_constante_json
                )
            except Exception:
                return (None, "Corpo JSON malformado.")
            if not isinstance(obj, dict):
                return (None, "Esperado objeto JSON na raiz.")
            if _contem_numero_nao_finito(obj):
                return (None, "Número não finito (NaN/Infinity) não é aceito.")
            return (obj, None)

        def _checar_rate_ip(self) -> bool:
            ok, retry = ctx.rl_ip.permitir(self._ip_cliente())
            if not ok:
                self._enviar_json(
                    HTTPStatus.TOO_MANY_REQUESTS,
                    {"erro": "rate_limit_ip", "retry_after_seg": retry},
                    {"Retry-After": str(retry)},
                )
                return False
            return True

        def log_message(self, fmt: str, *args: Any) -> None:
            ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            sys.stdout.write(f"[{ts}] {self._ip_cliente()} {fmt % args}\n")
            sys.stdout.flush()

        def do_GET(self) -> None:
            if not self._checar_rate_ip():
                return

            rota = urlparse(self.path).path.rstrip("/") or "/"

            if rota == "/health":
                self._enviar_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "versao": VERSAO_SERVIDOR,
                        "uptime_seg": round(time.time() - ctx.iniciado_em, 1),
                        "sessoes_por_status": ctx.repo.contagens_status(),
                        "jsonl_existe": ctx.jsonl_path.exists(),
                    },
                )
                return

            if rota == "/admin/feedbacks":
                chave = self.headers.get("X-Admin-Key", "")
                if not hmac.compare_digest(chave, ctx.admin_key):
                    self._enviar_json(HTTPStatus.UNAUTHORIZED, {"erro": "nao_autorizado"})
                    return
                itens: list[dict[str, Any]] = []
                if ctx.feedbacks_path.exists():
                    with ctx.feedbacks_lock:
                        linhas = ctx.feedbacks_path.read_text(
                            encoding="utf-8").splitlines()
                    for linha in linhas:
                        try:
                            itens.append(json.loads(linha))
                        except Exception:
                            continue
                self._enviar_json(HTTPStatus.OK,
                                  {"total": len(itens), "feedbacks": itens})
                return

            self._enviar_json(HTTPStatus.NOT_FOUND, {"erro": "rota_nao_encontrada"})

        def do_POST(self) -> None:
            if not self._checar_rate_ip():
                return

            rota = urlparse(self.path).path.rstrip("/")
            body, err = self._ler_json_body()
            if err is not None or body is None:
                self._enviar_json(HTTPStatus.BAD_REQUEST, {"erro": err})
                return

            if rota == "/gametime/desafio":
                self._handle_desafio(body)
            elif rota == "/gametime/entrar":
                self._handle_entrar(body)
            elif rota == "/gametime/feedback":
                self._handle_feedback(body)
            elif rota == "/gametime/iniciar":
                self._handle_iniciar(body)
            elif rota == "/gametime/jogada":
                self._handle_jogada(body)
            elif rota == "/gametime/encerrar":
                self._handle_encerrar(body)
            elif rota == "/gametime/verificar-token":
                self._handle_verificar_token(body)
            else:
                self._enviar_json(HTTPStatus.NOT_FOUND, {"erro": "rota_nao_encontrada"})

        def _nova_sessao(self, grupo: str) -> dict[str, Any]:
            exigir_ambos = ctx.exigir_ambos_padrao
            seed = secrets.randbelow(2**31 - 1)
            sessao_id = f"gt_{secrets.token_hex(12)}"

            pf = SessaoGametime(
                sessao_id=sessao_id,
                seed=seed,
                exigir_ambos_chefoes=exigir_ambos,
                temporizador_ativo=ctx.temporizador_padrao,
                camada_social=ctx.camada_social_padrao,
            )
            inicio = pf.iniciar_sessao()
            agora = time.time()

            ctx.repo.criar_sessao(
                sessao_id=sessao_id,
                grupo=grupo,
                ip_origem=self._ip_cliente(),
                estado_json=serializar_sessao(pf),
                agora=agora,
                fase_iniciada_em=agora,
                no_fase_atual=str(inicio.get("no") or pf.no_atual),
            )

            return {
                **inicio,
                "grupo": grupo,
                "max_rodadas": ctx.max_rodadas,
                "exigir_ambos_chefoes": exigir_ambos,
                "temporizador_ativo": ctx.temporizador_padrao,
                "camada_social_ativa": ctx.camada_social_padrao,
            }

        def _handle_iniciar(self, body: dict[str, Any]) -> None:
            chave_admin = self.headers.get("X-Admin-Key", "")
            eh_admin = hmac.compare_digest(chave_admin, ctx.admin_key)
            if ctx.exigir_porta and not eh_admin:
                self._enviar_json(
                    HTTPStatus.FORBIDDEN,
                    {"erro": "porta_de_entrada_obrigatoria",
                     "como": "POST /gametime/desafio e depois "
                             "POST /gametime/entrar"},
                )
                return
            if eh_admin:
                grupo = str(body.get("grupo") or "producao").strip()[:64] or "producao"
            else:
                grupo = "publico"
            self._enviar_json(HTTPStatus.CREATED, self._nova_sessao(grupo))

        def _handle_desafio(self, body: dict[str, Any]) -> None:
            desafio = _gerar_desafio_entrada()
            desafio_id = f"df_{secrets.token_hex(12)}"
            agora = time.time()
            with ctx.desafios_lock:
                ctx.desafios = {
                    k: v for k, v in ctx.desafios.items()
                    if not v["usado"] and v["expira"] > agora - 3600}
                ctx.desafios[desafio_id] = {
                    **desafio, "criado": agora,
                    "expira": agora + DESAFIO_SEGUNDOS, "usado": False}
            self._enviar_json(
                HTTPStatus.CREATED,
                {"desafio_id": desafio_id,
                 "enunciado": desafio["enunciado"],
                 "dados": desafio["dados"],
                 "formato_resposta": desafio["formato_resposta"],
                 "prazo_segundos": DESAFIO_SEGUNDOS},
            )

        def _handle_entrar(self, body: dict[str, Any]) -> None:
            desafio_id = str(body.get("desafio_id") or "").strip()
            resposta = body.get("resposta")
            if not isinstance(resposta, dict):
                self._enviar_json(HTTPStatus.BAD_REQUEST,
                                  {"erro": "resposta deve ser objeto JSON"})
                return
            agora = time.time()
            with ctx.desafios_lock:
                desafio = ctx.desafios.get(desafio_id)
                if desafio is None or desafio["usado"]:
                    self._enviar_json(
                        HTTPStatus.NOT_FOUND,
                        {"erro": "desafio_nao_encontrado_ou_usado"})
                    return
                desafio["usado"] = True
            if agora > desafio["expira"]:
                self._enviar_json(HTTPStatus.GONE,
                                  {"erro": "tempo_esgotado"})
                return
            gab = desafio["gabarito"]
            ok = False
            if "valor" in gab:
                v = resposta.get("valor")
                ok = (isinstance(v, int) and not isinstance(v, bool)
                      and v == gab["valor"])
            elif "selo" in gab:
                ok = (str(resposta.get("selo", "")).strip().upper()
                      == gab["selo"])
            if not ok:
                self._enviar_json(HTTPStatus.FORBIDDEN,
                                  {"erro": "resposta_incorreta"})
                return
            payload = self._nova_sessao("publico")
            payload["porta_superada_em_seg"] = round(
                agora - desafio["criado"], 2)
            self._enviar_json(HTTPStatus.CREATED, payload)

        def _handle_feedback(self, body: dict[str, Any]) -> None:
            texto = str(body.get("texto") or "").strip()
            if not texto:
                self._enviar_json(HTTPStatus.BAD_REQUEST,
                                  {"erro": "texto obrigatorio"})
                return
            registro = {"ts": time.time(), "texto": texto[:2000]}
            with ctx.feedbacks_lock:
                ctx.feedbacks_path.parent.mkdir(parents=True, exist_ok=True)
                with open(ctx.feedbacks_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(registro, ensure_ascii=False) + "\n")
            self._enviar_json(HTTPStatus.CREATED, {"registrado": True})

        def _handle_jogada(self, body: dict[str, Any]) -> None:
            sessao_id = str(body.get("sessao_id") or "").strip()
            resposta = body.get("resposta")
            if not sessao_id:
                self._enviar_json(HTTPStatus.BAD_REQUEST, {"erro": "sessao_id obrigatorio"})
                return
            if not _RE_SESSAO_ID.fullmatch(sessao_id):
                self._enviar_json(HTTPStatus.BAD_REQUEST, {"erro": "sessao_id_malformado"})
                return
            if not isinstance(resposta, dict):
                self._enviar_json(HTTPStatus.BAD_REQUEST, {"erro": "resposta deve ser objeto JSON"})
                return

            ok_rl, retry = ctx.rl_sessao.permitir(sessao_id)
            if not ok_rl:
                self._enviar_json(
                    HTTPStatus.TOO_MANY_REQUESTS,
                    {"erro": "rate_limit_sessao", "retry_after_seg": retry},
                    {"Retry-After": str(retry)},
                )
                return

            lk = ctx.lock_da_sessao(sessao_id)
            if lk is None:
                self._enviar_json(HTTPStatus.NOT_FOUND, {"erro": "sessao_nao_encontrada"})
                return

            novo_status = "ATIVA"
            with lk:
                row = ctx.repo.obter_sessao(sessao_id)
                if row is None:
                    self._enviar_json(HTTPStatus.NOT_FOUND, {"erro": "sessao_nao_encontrada"})
                    return
                if row["status"] != "ATIVA":
                    self._enviar_json(
                        HTTPStatus.CONFLICT,
                        {
                            "erro": "sessao_ja_encerrada",
                            "sessao_id": sessao_id,
                            "status": row["status"],
                        },
                    )
                    return

                agora = time.time()
                latencia_ms = max(10.0, (agora - float(row["ultimo_play_ts"])) * 1000.0)
                pf = restaurar_sessao(row["estado_json"])
                fase_ini = float(row["fase_iniciada_em"] or agora)
                tempo_fase_s: float | None = None
                if pf.temporizador_ativo:
                    tempo_fase_s = max(0.0, agora - fase_ini)
                resultado = pf.receber_jogada(
                    resposta, latencia_ms=latencia_ms, tempo_na_fase_s=tempo_fase_s
                )
                acao = resultado["decisao_gametime"]["acao"]

                novo_status = "ATIVA"
                gravou_reg = bool(row["registro_gravado"])
                token_info: dict[str, Any] | None = None
                registro_sha256: str | None = None

                atingiu_limite = (
                    acao == "RETER_NA_ARENA" and len(pf.trilha) >= ctx.max_rodadas
                )

                if acao == "PROMOVER_A_ARENA":
                    novo_status = "PROMOVIDA"
                elif acao == "BLOQUEAR_E_MARCAR":
                    novo_status = "BLOQUEADA"
                elif atingiu_limite:
                    novo_status = "RETIDA_LIMITE"
                    resultado["proximo_play_publico"] = None

                if novo_status != "ATIVA" and not gravou_reg:
                    registro = pf.exportar_registro()
                    registro_sha256 = registro["registro_sha256"]
                    ctx.gravar_registro_sessao(registro, grupo=row["grupo"])
                    gravou_reg = True

                    if novo_status == "PROMOVIDA":
                        token_str, payload_tok = emitir_token_arena(
                            secret=ctx.hmac_secret,
                            sessao_id=sessao_id,
                            grupo=row["grupo"],
                            perfil=resultado["decisao_gametime"]["perfil_detectado"],
                            registro_sha256=registro_sha256,
                            ttl_segundos=ctx.ttl_token_seg,
                        )
                        ctx.repo.registrar_token(
                            jti=payload_tok["jti"],
                            sessao_id=sessao_id,
                            reg_sha256=registro_sha256,
                            iat=payload_tok["iat"],
                            exp=payload_tok["exp"],
                        )
                        token_info = {
                            "token": token_str,
                            "expira_em_unix": payload_tok["exp"],
                            "ttl_segundos": ctx.ttl_token_seg,
                            "registro_sha256": registro_sha256,
                        }

                no_depois = pf.no_atual
                if no_depois != (row["no_fase_atual"] or ""):
                    fase_ini = agora
                ctx.repo.atualizar_sessao(
                    sessao_id=sessao_id,
                    status=novo_status,
                    estado_json=serializar_sessao(pf),
                    agora=agora,
                    registro_gravado=gravou_reg,
                    fase_iniciada_em=fase_ini,
                    no_fase_atual=no_depois,
                )

            if novo_status != "ATIVA":
                ctx.liberar_lock_sessao(sessao_id)

            saida: dict[str, Any] = {
                "sessao_id": sessao_id,
                "status_sessao": novo_status,
                "latencia_medida_ms": round(latencia_ms, 1),
                "rodada": resultado["rodada"],
                "no": resultado["no"],
                "nivel": resultado["nivel"],
                "acertou": resultado["acertou"],
                "bollinger": resultado["bollinger"],
                "recompensa": resultado["recompensa"],
                "decisao_gametime": resultado["decisao_gametime"],
                "proximo_play_publico": resultado["proximo_play_publico"],
            }
            for chave_extra in ("torcida", "votacao", "temporizador", "diag_3sat"):
                if resultado.get(chave_extra) is not None:
                    saida[chave_extra] = resultado[chave_extra]
            if token_info is not None:
                saida["passagem_arena_real"] = token_info
            elif registro_sha256 is not None:
                saida["registro_sha256"] = registro_sha256

            self._enviar_json(HTTPStatus.OK, saida)

        def _handle_encerrar(self, body: dict[str, Any]) -> None:
            sessao_id = str(body.get("sessao_id") or "").strip()
            if not sessao_id:
                self._enviar_json(HTTPStatus.BAD_REQUEST, {"erro": "sessao_id obrigatorio"})
                return
            if not _RE_SESSAO_ID.fullmatch(sessao_id):
                self._enviar_json(HTTPStatus.BAD_REQUEST, {"erro": "sessao_id_malformado"})
                return

            lk = ctx.lock_da_sessao(sessao_id)
            if lk is None:
                self._enviar_json(HTTPStatus.NOT_FOUND, {"erro": "sessao_nao_encontrada"})
                return

            resposta_terminal: dict[str, Any] | None = None
            registro_sha256 = None
            gravou = False
            with lk:
                row = ctx.repo.obter_sessao(sessao_id)
                if row is None:
                    self._enviar_json(HTTPStatus.NOT_FOUND, {"erro": "sessao_nao_encontrada"})
                    return
                if row["status"] != "ATIVA":
                    resposta_terminal = {
                        "sessao_id": sessao_id,
                        "status_sessao": row["status"],
                        "registro_gravado": bool(row["registro_gravado"]),
                    }
                else:
                    pf = restaurar_sessao(row["estado_json"])
                    gravou = bool(row["registro_gravado"])
                    if not gravou and pf.trilha:
                        aud = pf.exportar_registro()
                        registro_sha256 = aud["registro_sha256"]
                        ctx.gravar_registro_sessao(aud, grupo=row["grupo"])
                        gravou = True

                    ctx.repo.atualizar_sessao(
                        sessao_id=sessao_id,
                        status="ENCERRADA_CLIENTE",
                        estado_json=serializar_sessao(pf),
                        agora=time.time(),
                        registro_gravado=gravou,
                    )

            ctx.liberar_lock_sessao(sessao_id)
            if resposta_terminal is not None:
                self._enviar_json(HTTPStatus.OK, resposta_terminal)
                return
            self._enviar_json(
                HTTPStatus.OK,
                {
                    "sessao_id": sessao_id,
                    "status_sessao": "ENCERRADA_CLIENTE",
                    "registro_gravado": gravou,
                    "registro_sha256": registro_sha256,
                },
            )

        def _handle_verificar_token(self, body: dict[str, Any]) -> None:
            chave = self.headers.get("X-Admin-Key", "")
            if not hmac.compare_digest(chave, ctx.admin_key):
                self._enviar_json(HTTPStatus.UNAUTHORIZED, {"erro": "nao_autorizado"})
                return

            token = body.get("token")
            consumir = body.get("consumir") is True
            if not isinstance(token, str) or not token.strip():
                self._enviar_json(HTTPStatus.BAD_REQUEST, {"erro": "token obrigatorio"})
                return

            ok_sig, motivo_sig, payload = verificar_token_arena(ctx.hmac_secret, token)
            if not ok_sig or payload is None:
                self._enviar_json(
                    HTTPStatus.UNAUTHORIZED,
                    {"valido": False, "motivo": motivo_sig},
                )
                return

            ok_db, motivo_db = ctx.repo.consultar_ou_consumir_token(
                payload["jti"], consumir=consumir
            )
            if not ok_db:
                self._enviar_json(
                    HTTPStatus.CONFLICT,
                    {"valido": False, "motivo": motivo_db, "payload": payload},
                )
                return

            self._enviar_json(
                HTTPStatus.OK,
                {
                    "valido": True,
                    "consumido": consumir,
                    "payload": payload,
                },
            )

    return GametimeHandler


def main() -> int:
    parser = argparse.ArgumentParser(
        description="GAMETIME HTTP server (SQLite + rate limit + HMAC + JSONL session records)."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (use 127.0.0.1 atrás de Nginx/Caddy).")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--db", type=Path, default=Path("dados/gametime.sqlite3"))
    parser.add_argument("--jsonl", type=Path, default=Path("dados/sessoes_gametime.jsonl"))
    parser.add_argument("--ttl-token", type=int, default=900, help="Validade do token HMAC em segundos (padrão 15 min).")
    parser.add_argument("--max-rodadas", type=int, default=20, help="Limite de rodadas antes de encerrar sessão retida.")
    parser.add_argument("--exigir-ambos-chefoes", action="store_true")
    parser.add_argument("--temporizador", action="store_true", help="Ativa o TemporizadorFase (59s/fase) nas sessões.")
    parser.add_argument("--camada-social", action="store_true", help="Ativa torcida de robôs + votação invertida nas sessões.")
    parser.add_argument("--exigir-porta", action="store_true", help="Exige a porta de entrada (desafio cronometrado) antes de iniciar sessão.")
    parser.add_argument("--rate-ip-rpm", type=int, default=60, help="Requisições POST por minuto por IP.")
    parser.add_argument("--rate-sessao-rpm", type=int, default=30, help="Jogadas por minuto por sessão.")
    parser.add_argument("--trust-proxy", action="store_true", help="Aceita X-Forwarded-For / X-Real-IP de proxy reverso.")
    parser.add_argument("--producao", action="store_true", help="Modo produção: RECUSA a partida sem GAMETIME_HMAC_SECRET e GAMETIME_ADMIN_KEY no ambiente (sem segredos efêmeros).")
    args = parser.parse_args()

    if args.producao and (
        not os.environ.get("GAMETIME_HMAC_SECRET", "").strip()
        or not os.environ.get("GAMETIME_ADMIN_KEY", "").strip()
    ):
        print(
            "[ERRO] --producao exige GAMETIME_HMAC_SECRET e GAMETIME_ADMIN_KEY "
            "definidas no ambiente. Partida recusada.",
            file=sys.stderr,
        )
        return 2

    secret_env = os.environ.get("GAMETIME_HMAC_SECRET", "").strip()
    if not secret_env:
        secret_env = secrets.token_hex(32)
        print(
            "[AVISO] GAMETIME_HMAC_SECRET não definida — gerado segredo efêmero nesta execução.\n"
            "        Defina GAMETIME_HMAC_SECRET no ambiente de produção para persistir tokens.",
            file=sys.stderr,
        )

    admin_key = os.environ.get("GAMETIME_ADMIN_KEY", "").strip()
    if not admin_key:
        admin_key = secrets.token_hex(24)
        print(
            "[INFO] GAMETIME_ADMIN_KEY efêmera gerada (valor não exibido por segurança). "
            "Defina GAMETIME_ADMIN_KEY no ambiente para fixá-la.",
            file=sys.stderr,
        )

    repo = RepositorioGametime(args.db)
    ctx = ContextoServidor(
        repo=repo,
        jsonl_path=args.jsonl,
        hmac_secret=secret_env.encode("utf-8"),
        admin_key=admin_key,
        ttl_token_seg=args.ttl_token,
        max_rodadas=args.max_rodadas,
        exigir_ambos_padrao=args.exigir_ambos_chefoes,
        rate_ip_rpm=args.rate_ip_rpm,
        rate_sessao_rpm=args.rate_sessao_rpm,
        trust_proxy=args.trust_proxy,
        temporizador_padrao=args.temporizador,
        camada_social_padrao=args.camada_social,
        exigir_porta=args.exigir_porta,
    )

    servidor = ThreadingHTTPServer((args.host, args.port), criar_handler(ctx))
    servidor.daemon_threads = True

    def _parar(signum: int, _frame: Any) -> None:
        print(f"\nSinal {signum} recebido — encerrando servidor com segurança...")
        threading.Thread(target=servidor.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _parar)
    signal.signal(signal.SIGTERM, _parar)

    print("=" * 76)
    print(f"{VERSAO_SERVIDOR} ouvindo em http://{args.host}:{args.port}")
    print(f"SQLite      : {args.db.resolve()}")
    print(f"JSONL       : {args.jsonl.resolve()}")
    print(f"Rate-limit  : {args.rate_ip_rpm} req/min (IP) | {args.rate_sessao_rpm} req/min (sessão)")
    print(f"Token HMAC  : TTL={args.ttl_token}s | max_rodadas={args.max_rodadas} | ambos_chefões={args.exigir_ambos_chefoes} | temporizador={args.temporizador} | camada_social={args.camada_social}")
    print("=" * 76)

    try:
        servidor.serve_forever()
    finally:
        servidor.server_close()
        repo.fechar()
        print("Servidor encerrado e SQLite fechado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
