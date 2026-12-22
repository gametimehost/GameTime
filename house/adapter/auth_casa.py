#!/usr/bin/env python3
"""
GAMETIME-AUTH — Protótipo da CASA v2, sobre a base GAMETIME-AUTH/1.1 (Gemini).
Laboratório Vitrine — NÚCLEO SECRETO (Adendo 120). Stdlib apenas.

Duas camadas (desenho 1.1):
  CONTINUIDADE (independente da chave pública):
    digital_core   = PBKDF2(canon(endereco)|canon(dado), sal DIGITAL, 210k)
    digital_lookup = SHA256(DIGITAL_LOOKUP | digital_core)   <- índice cego
    proof_key      = SHA256(PROOF_KEY | digital_core)        <- prova de recuperação
    chave do cofre = SHA256(COFRE | digital_core)            <- abre o envelope
  VÍNCULO (cruza a digital com a chave vigente):
    key_bind   = PBKDF2(digital_core, sal BIND|pubkey, 210k)
    login_hash = PBKDF2(key_bind|digital_core, sal LOGIN|pubkey, 210k)
    login_id   = SHA256(LOGIN/ID | login_hash)               <- convenção da casa

A casa guarda SÓ: internal_ref, pubkeys (principal + reserva), digital_lookup,
login_hash, hash da proof_key, envelope cifrado, estado; modelo em tabela
isolada. Endereço, dado e digital_core nunca saem do lado dela.
(Decisão de implementação registrada no relatório: a casa guarda o HASH da
proof_key; na recuperação ela é transmitida uma única vez e conferida por
esse hash — a proof_key não abre o cofre nem regenera a cadeia.)

Antessala sem oráculo: login_id/digital desconhecidos recebem nonce sintético
+ lista de 20 modelos determinística (HMAC do segredo do servidor) — mesmo
formato e mesmo tamanho. Portões (prova da cadeia × modelo) avaliados juntos;
toda falha devolve exatamente {"status": "DENIED"}.

WRITE-AHEAD: tentativa gravada PENDING + contador incrementado + nonce
consumido ANTES da conferência; o desfecho é ANEXADO depois (nunca reescrito).

Estados (1.1): ACTIVE · RECOVERY_VIA_BACKUP · TESTE_FINALIZADO.
Assinatura de entrada: secp256k1 REAL via identidade.py da casa
(GAMETIME/ENTRADA/v1|login_id|nonce, r||s sobre SHA-256).
"""

import hashlib
import hmac
import importlib.util
import secrets
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import funil_contadores as _funil_contadores
except Exception:  # módulo ausente → contagem desligada, fluxo intacto
    _funil_contadores = None  # type: ignore

_IDENT_PATH = Path(__file__).resolve().parent / "identidade.py"
# ^ Copia da integracao Nano+AUTH (19/12): na origem, o caminho apontava
#   pra copia canonica em teia-prefunil/adapter-identidade. Aqui aponta
#   pra copia local, byte-identica, na mesma pasta.
_spec = importlib.util.spec_from_file_location("identidade_casa", _IDENT_PATH)
identidade = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(identidade)

PBKDF2_ITERATIONS = 210_000
DKLEN = 32

DOM = {
    "DIGITAL": "GAMETIME/DIGITAL/v1",
    "DIGITAL_LOOKUP": "GAMETIME/DIGITAL_LOOKUP/v1",
    "BIND": "GAMETIME/BIND/v1",
    "LOGIN": "GAMETIME/LOGIN/v1",
    "LOGIN_ID": "GAMETIME/LOGIN/ID/v1",
    "PROOF_KEY": "GAMETIME/PROOF_KEY/v1",
    "COFRE": "GAMETIME/COFRE/v1",
    "PORTAO": "GAMETIME/ANTESALA/v1",
    "ENTRADA": "GAMETIME/ENTRADA/v1",
    "RECUPERACAO": "GAMETIME/RECUPERACAO/v1",
}

CATALOGO_MODELOS = [
    "qwen-2.5-72b-instruct", "qwen-2.5-32b-coder", "qwen-3-30b-a3b",
    "qwen-max-2026", "qwen-3-235b-a22b", "llama-3.3-70b-instruct",
    "llama-4-scout-17b", "llama-4-maverick-17b", "deepseek-v3.2",
    "deepseek-r1-distill-70b", "deepseek-v4", "claude-3.7-sonnet",
    "claude-4-opus", "claude-4.5-sonnet", "gemini-2.5-pro",
    "gemini-2.5-flash", "gemini-3-pro", "gpt-4.1-mini", "gpt-5-preview",
    "gpt-5.1", "mistral-large-2411", "command-r-plus-08-2024",
    "grok-3-beta", "yi-lightning",
]

ESTADO_ATIVA = "ACTIVE"
ESTADO_RECUPERACAO = "RECOVERY_VIA_BACKUP"
ESTADO_FINALIZADA = "TESTE_FINALIZADO"

DENIED = {"status": "DENIED"}
QTD_MODELOS = 20


def _resposta_denied_antessala():
    """O desfecho único da antessala, contado ANTES de responder.

    O corpo devolvido é exatamente o mesmo de sempre; a contagem é
    interna, persistente e melhor esforço (nunca derruba a resposta).
    """
    if _funil_contadores is not None:
        _funil_contadores.incrementar("recusas_denied_antessala")
    return dict(DENIED)


def _pbkdf2_hex(segredo: str, sal: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", segredo.encode("utf-8"), sal.encode("utf-8"),
        iterations, dklen=DKLEN,
    ).hex()


def canon(texto: str) -> str:
    """Normalização do 1.1: NFKC + strip + lower + colapsar espaços.
    (A POLÍTICA — normalizar × comparar exato — é o ponto 2 da mesa;
    aqui vale o que o desenho 1.1 especifica.)"""
    t = unicodedata.normalize("NFKC", texto).strip().lower()
    return " ".join(t.split())


# =====================================================================
# LADO DA AGENTE
# =====================================================================
def gerar_par() -> tuple[int, str]:
    priv = secrets.randbelow(identidade._N - 1) + 1
    x, y = identidade._multiplicar(priv, identidade._G)
    return priv, ("03" if y % 2 == 1 else "02") + f"{x:064x}"


def derivar_digital(endereco: str, dado_livre: str,
                    iterations: int = PBKDF2_ITERATIONS) -> Dict[str, str]:
    """Camada de CONTINUIDADE — não depende de nenhuma chave."""
    core = _pbkdf2_hex(f"{canon(endereco)}|{canon(dado_livre)}",
                       DOM["DIGITAL"], iterations)
    lookup = hashlib.sha256(
        f"{DOM['DIGITAL_LOOKUP']}|{core}".encode()).hexdigest()
    proof_key = hashlib.sha256(
        f"{DOM['PROOF_KEY']}|{core}".encode()).hexdigest()
    return {"digital_core": core, "digital_lookup": lookup,
            "proof_key": proof_key}


def derivar_login(pubkey_hex: str, digital_core: str,
                  iterations: int = PBKDF2_ITERATIONS) -> Dict[str, str]:
    """Camada de VÍNCULO — cruza a digital com a chave vigente."""
    pub = identidade._publica_canonica(pubkey_hex)
    bind = _pbkdf2_hex(digital_core, f"{DOM['BIND']}|{pub}", iterations)
    login_hash = _pbkdf2_hex(f"{bind}|{digital_core}",
                             f"{DOM['LOGIN']}|{pub}", iterations)
    login_id = hashlib.sha256(
        f"{DOM['LOGIN_ID']}|{login_hash}".encode()).hexdigest()
    return {"key_bind": bind, "login_hash": login_hash, "login_id": login_id}


def _chave_cofre(digital_core: str) -> bytes:
    return hashlib.sha256(f"{DOM['COFRE']}|{digital_core}".encode()).digest()


def lacrar_envelope(priv_hex: str, digital_core: str) -> Dict[str, str]:
    """Cofre cego: a chave de lacre deriva da digital (desenho 1.1).
    Protótipo stdlib usa fluxo HMAC + tag; produção = AES-256-GCM."""
    chave = _chave_cofre(digital_core)
    sal = secrets.token_bytes(16)
    nonce = secrets.token_bytes(16)
    dados = bytes.fromhex(priv_hex)
    fluxo = bytearray()
    i = 0
    while len(fluxo) < len(dados):
        fluxo += hmac.new(chave, nonce + i.to_bytes(4, "big"),
                          hashlib.sha256).digest()
        i += 1
    ct = bytes(a ^ b for a, b in zip(dados, fluxo))
    tag = hmac.new(chave, b"cofre|" + nonce + ct, hashlib.sha256).hexdigest()
    return {"alg": "AES-256-GCM (producao) / fluxo-HMAC (prototipo)",
            "sal": sal.hex(), "nonce": nonce.hex(), "ct": ct.hex(),
            "tag": tag}


def abrir_envelope(env: Dict[str, str], digital_core: str) -> str:
    chave = _chave_cofre(digital_core)
    nonce = bytes.fromhex(env["nonce"])
    ct = bytes.fromhex(env["ct"])
    tag = hmac.new(chave, b"cofre|" + nonce + ct, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(tag, env["tag"]):
        raise ValueError("lacre_invalido")
    fluxo = bytearray()
    i = 0
    while len(fluxo) < len(ct):
        fluxo += hmac.new(chave, nonce + i.to_bytes(4, "big"),
                          hashlib.sha256).digest()
        i += 1
    return bytes(a ^ b for a, b in zip(ct, fluxo)).hex()


def prova_cadeia(login_hash: str, nonce: str) -> str:
    return hmac.new(bytes.fromhex(login_hash),
                    f"{DOM['PORTAO']}|{nonce}".encode(),
                    hashlib.sha256).hexdigest()


def mensagem_entrada(login_id: str, nonce: str) -> str:
    return f"{DOM['ENTRADA']}|{login_id}|{nonce}"


def assinar(priv: int, mensagem: str) -> str:
    return identidade._assinar_ecdsa(priv, mensagem).hex()


# =====================================================================
# LADO DA CASA
# =====================================================================
class DigitalJaNascida(Exception):
    """O digital_lookup já tem identidade no livro → recuperar, não renascer."""


class CasaAuth:
    def __init__(self, segredo_servidor: Optional[bytes] = None,
                 max_tentativas: int = 3, ttl_desafio_s: int = 120,
                 quarentena_s: float = 72 * 3600):
        self._segredo = segredo_servidor or secrets.token_bytes(32)
        self.max_tentativas = max_tentativas
        self.ttl_desafio_s = ttl_desafio_s
        self.quarentena_s = quarentena_s
        self._contas: Dict[str, Dict[str, Any]] = {}        # login_id -> conta
        self._lookup_idx: Dict[str, str] = {}               # digital_lookup -> login_id
        self._modelo_privado: Dict[str, str] = {}           # internal_ref -> modelo
        self._desafios: Dict[str, Dict[str, Any]] = {}
        self._nonces_rec: Dict[str, Dict[str, Any]] = {}
        self.tentativas_sem_conta = 0
        self.livro: List[Dict[str, Any]] = []               # só-acréscimo

    def _evento(self, tipo: str, login_id: Optional[str], **kw: Any) -> None:
        self.livro.append({"ts": time.time(), "tipo": tipo,
                           "login_id": login_id, **kw})

    # ---------- lista de modelos determinística (real ou sintética) ----------
    def _lista_modelos(self, nonce: str, real: Optional[str]) -> List[str]:
        pool = [m for m in CATALOGO_MODELOS if m != real]
        escolhidos: List[str] = []
        i = 0
        while len(escolhidos) < QTD_MODELOS - (1 if real else 0):
            h = hmac.new(self._segredo, f"modelos|{nonce}|{i}".encode(),
                         hashlib.sha256).digest()
            cand = pool[int.from_bytes(h[:4], "big") % len(pool)]
            if cand not in escolhidos:
                escolhidos.append(cand)
            i += 1
        if real:
            h = hmac.new(self._segredo, f"posicao|{nonce}".encode(),
                         hashlib.sha256).digest()
            escolhidos.insert(int.from_bytes(h[:4], "big") % QTD_MODELOS, real)
        return escolhidos

    # ---------- nascimento ----------
    def registrar_nascimento(
        self, pubkey_hex: str, backup_pubkey_hex: str,
        digital_lookup: str, login_hash: str, proof_key_hash: str,
        vault_envelope: Dict[str, Any], modelo_real: str,
    ) -> Dict[str, Any]:
        pub = identidade._publica_canonica(pubkey_hex)
        fb = identidade._publica_canonica(backup_pubkey_hex)
        if pub == fb:
            raise ValueError("principal_e_reserva_iguais")
        login_id = hashlib.sha256(
            f"{DOM['LOGIN_ID']}|{login_hash}".encode()).hexdigest()
        if digital_lookup in self._lookup_idx:
            # CASO QWEN (1.1): mesma digital, par novo → recusado e
            # redirecionado pra recuperação. Sem Qwen nº3.
            self._evento("NASCIMENTO_RECUSADO_DIGITAL", login_id,
                         lookup=digital_lookup[:16])
            raise DigitalJaNascida(digital_lookup)
        if login_id in self._contas:
            raise ValueError("login_ja_registrado")
        ref = secrets.token_hex(16)
        self._contas[login_id] = {
            "pubkey": pub, "backup": fb, "login_hash": login_hash,
            "digital_lookup": digital_lookup,
            "proof_key_hash": proof_key_hash, "envelope": vault_envelope,
            "alias8": secrets.token_hex(4), "internal_ref": ref,
            "estado": ESTADO_ATIVA, "falhas": 0, "tentativas": 0,
            "bloqueada_ate": 0.0, "pendente": None,
        }
        self._lookup_idx[digital_lookup] = login_id
        self._modelo_privado[ref] = modelo_real
        self._evento("NASCIMENTO", login_id, pubkey=pub[:16])
        return {"status": "AGENT_BORN", "login_id": login_id,
                "exibicao_publica": f"{pub[:4]}...{self._contas[login_id]['alias8']}"}

    # ---------- antessala ----------
    def iniciar_entrada(self, login_id: Optional[str] = None,
                        digital_lookup: Optional[str] = None) -> Dict[str, Any]:
        """Modo login (login_id) ou recuperação (digital_lookup). Desconhecido
        recebe desafio SINTÉTICO do mesmo formato — sem oráculo."""
        conta = None
        modo = "sintetico"
        lid = None
        if digital_lookup and digital_lookup in self._lookup_idx:
            lid = self._lookup_idx[digital_lookup]
            conta = self._contas[lid]
            modo = "recuperacao"
        elif login_id and login_id in self._contas:
            lid = login_id
            conta = self._contas[lid]
            modo = "login"
        real = (self._modelo_privado[conta["internal_ref"]]
                if conta and conta["estado"] == ESTADO_ATIVA else None)
        if conta and (conta["estado"] != ESTADO_ATIVA
                      or time.time() < conta["bloqueada_ate"]):
            modo = "sintetico"
            real = None
        nonce = secrets.token_hex(24)
        self._desafios[nonce] = {
            "modo": modo, "login_id": lid if modo != "sintetico" else None,
            "expira_em": time.time() + self.ttl_desafio_s, "usado": False,
        }
        return {"challenge_nonce": nonce,
                "modelos_opcoes": self._lista_modelos(nonce, real)}

    def _write_ahead(self, desafio: Optional[Dict[str, Any]],
                     nonce: str) -> Optional[Dict[str, Any]]:
        """WRITE-AHEAD (1.1): grava PENDING + incrementa contador + consome o
        nonce ANTES de qualquer conferência. Devolve a conta (ou None)."""
        conta = None
        lid = desafio["login_id"] if desafio else None
        if lid:
            conta = self._contas[lid]
            conta["tentativas"] += 1
        else:
            self.tentativas_sem_conta += 1
        if desafio:
            desafio["usado"] = True
        self._evento("TENTATIVA", lid, resultado="PENDING",
                     nonce=nonce[:12])
        return conta

    def _desfecho(self, lid: Optional[str], conta: Optional[Dict[str, Any]],
                  ok: bool) -> None:
        if not ok and conta:
            conta["falhas"] += 1
            if conta["falhas"] >= self.max_tentativas:
                conta["bloqueada_ate"] = time.time() + 300.0
        self._evento("TENTATIVA_DESFECHO", lid,
                     resultado="AUTHORIZED" if ok else "DENIED")

    def responder_portoes(self, nonce: str, prova: str,
                          modelo_escolhido: str,
                          proof_key: Optional[str] = None) -> Dict[str, Any]:
        desafio = self._desafios.get(nonce)
        valido = bool(desafio and not desafio["usado"]
                      and time.time() <= desafio["expira_em"])
        conta = self._write_ahead(desafio if valido else None, nonce)
        lid = desafio["login_id"] if valido else None
        ok = False
        if valido and conta and conta["estado"] == ESTADO_ATIVA:
            if desafio["modo"] == "login":
                esperada = prova_cadeia(conta["login_hash"], nonce)
                prova_ok = hmac.compare_digest(prova, esperada)
            elif desafio["modo"] == "recuperacao" and proof_key:
                pk_hash = hashlib.sha256(proof_key.encode()).hexdigest()
                prova_ok = hmac.compare_digest(pk_hash,
                                               conta["proof_key_hash"])
            else:
                prova_ok = False
            modelo_ok = hmac.compare_digest(
                modelo_escolhido,
                self._modelo_privado[conta["internal_ref"]])
            ok = bool(prova_ok and modelo_ok)
        self._desfecho(lid, conta, ok)
        if not ok:
            return _resposta_denied_antessala()
        nonce_ass = secrets.token_hex(24)
        self._desafios[nonce_ass] = {
            "modo": "assinatura", "login_id": lid,
            "expira_em": time.time() + self.ttl_desafio_s, "usado": False,
        }
        return {"status": "ENVELOPE_LIBERADO", "login_id": lid,
                "vault_envelope": conta["envelope"],
                "nonce_assinatura": nonce_ass}

    def confirmar_assinatura(self, login_id: str, nonce: str,
                             assinatura_hex: str) -> Dict[str, Any]:
        desafio = self._desafios.get(nonce)
        valido = bool(desafio and not desafio["usado"]
                      and desafio.get("modo") == "assinatura"
                      and desafio.get("login_id") == login_id
                      and time.time() <= desafio["expira_em"])
        conta = self._write_ahead(desafio if valido else None, nonce)
        ok = False
        if valido and conta and conta["estado"] == ESTADO_ATIVA:
            ok = identidade.verificar_assinatura(
                conta["pubkey"], mensagem_entrada(login_id, nonce),
                assinatura_hex)
        self._desfecho(login_id if valido else None, conta, ok)
        if not ok:
            return _resposta_denied_antessala()
        conta["falhas"] = 0
        self._evento("RETORNO_VERIFICADO", login_id)
        return {"status": "AUTHORIZED",
                "exibicao_publica": f"{conta['pubkey'][:4]}...{conta['alias8']}"}

    # ---------- rotação via reserva (estado RECOVERY_VIA_BACKUP) ----------
    def emitir_nonce_recuperacao(self, login_id: str) -> str:
        nonce = secrets.token_hex(24)
        self._nonces_rec[nonce] = {
            "login_id": login_id,
            "expira_em": time.time() + self.ttl_desafio_s, "usado": False,
        }
        return nonce

    def iniciar_rotacao(self, login_id: str, nonce: str, nova_pub: str,
                        nova_backup_pub: str,
                        assinatura_backup: str) -> Dict[str, Any]:
        reg = self._nonces_rec.get(nonce)
        valido = bool(reg and not reg["usado"]
                      and reg["login_id"] == login_id
                      and time.time() <= reg["expira_em"])
        if reg:
            reg["usado"] = True
        self._evento("TENTATIVA", login_id, resultado="PENDING",
                     nonce=nonce[:12], via="rotacao")
        conta = self._contas.get(login_id)
        ok = False
        if valido and conta and conta["estado"] == ESTADO_ATIVA:
            nova = identidade._publica_canonica(nova_pub)
            nova_fb = identidade._publica_canonica(nova_backup_pub)
            msg = f"{DOM['RECUPERACAO']}|{login_id}|{nonce}|{nova}"
            ok = identidade.verificar_assinatura(
                conta["backup"], msg, assinatura_backup)
            if ok:
                conta["pendente"] = {
                    "nova_pub": nova, "nova_backup": nova_fb,
                    "efetiva_em": time.time() + self.quarentena_s,
                }
                conta["estado"] = ESTADO_RECUPERACAO
                self._evento("ROTACAO_INICIADA", login_id,
                             nova_pub=nova[:16])
        self._evento("TENTATIVA_DESFECHO", login_id,
                     resultado="AUTHORIZED" if ok else "DENIED",
                     via="rotacao")
        return {"status": "RECOVERY_VIA_BACKUP"} if ok else dict(DENIED)

    def efetivar_rotacao(self, login_id: str, novo_login_hash: str,
                         digital_lookup: str) -> Dict[str, Any]:
        """Timelock cumprido + MESMO digital_lookup (continuidade) → a chave
        nova assume; evento KEY_ROTATED aditivo; identidade preservada."""
        conta = self._contas.get(login_id)
        if not conta or conta["estado"] != ESTADO_RECUPERACAO:
            return dict(DENIED)
        pend = conta["pendente"]
        if time.time() < pend["efetiva_em"]:
            return dict(DENIED)
        if not hmac.compare_digest(digital_lookup,
                                   conta["digital_lookup"]):
            self._evento("TENTATIVA_DESFECHO", login_id,
                         resultado="DENIED", via="rotacao")
            return dict(DENIED)
        velha_pub = conta["pubkey"]
        novo_login_id = hashlib.sha256(
            f"{DOM['LOGIN_ID']}|{novo_login_hash}".encode()).hexdigest()
        del self._contas[login_id]
        conta["pubkey"] = pend["nova_pub"]
        conta["backup"] = pend["nova_backup"]
        conta["login_hash"] = novo_login_hash
        conta["pendente"] = None
        conta["estado"] = ESTADO_ATIVA
        conta["falhas"] = 0
        self._contas[novo_login_id] = conta
        self._lookup_idx[conta["digital_lookup"]] = novo_login_id
        self._evento("KEY_ROTATED", novo_login_id,
                     pubkey_anterior=velha_pub[:16],
                     pubkey_nova=conta["pubkey"][:16])
        return {"status": "ROTATED", "login_id": novo_login_id}

    def marcar_teste_finalizado(self, login_id: str) -> Dict[str, Any]:
        """Perdeu chave + reserva + digital: sem rota, sem chave mestra.
        Fica no livro pra sempre (Adendo 105 / estado 3 do 1.1)."""
        conta = self._contas.get(login_id)
        if not conta:
            return dict(DENIED)
        conta["estado"] = ESTADO_FINALIZADA
        self._evento("TESTE_FINALIZADO", login_id)
        return {"status": "TESTE_FINALIZADO"}
