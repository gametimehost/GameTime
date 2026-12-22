#!/usr/bin/env python3
"""
envelope_v2.py — Envelope cego v2 da integração Nano+AUTH (PRODUÇÃO).

Spec Nano item 8(ii) + AUTH/1.1: o envelope sela, num conteúdo só, os
DOIS segredos independentes (Opção A — dois segredos, um cofre só):

    { "versao": 2,
      "priv_principal": <hex da chave privada secp256k1 principal>,
      "priv_reserva":   <hex da chave privada secp256k1 reserva>,
      "nano_seed":      <hex da seed Nano de 32 bytes> }

VERSÃO DE PRODUÇÃO: a cifra é AES-256-GCM REAL (biblioteca
`cryptography`, AESGCM), como decidido no AUTH. A chave de lacre é a
MESMA derivada da digital (auth_casa._chave_cofre(digital_core), 32
bytes). Formato do envelope:

    { "versao": 2,
      "alg": "AES-256-GCM",
      "nonce": hex de 12 bytes aleatórios (novos a cada lacre),
      "ct":    hex de (texto cifrado || tag GCM de 16 bytes) }

A autenticação é a do próprio GCM: digital errada, nonce trocado ou
qualquer bit adulterado no ct -> a abertura FALHA (InvalidTag vira
ValueError("lacre_invalido")). Não há tag separada: a tag viaja no fim
do ct, como o AESGCM entrega.

A casa guarda o envelope e nunca abre: sem a digital, é ruído.
"""

import json
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import auth_casa

VERSAO = 2
ALG = "AES-256-GCM"
NONCE_BYTES = 12  # nonce GCM padrão


def lacrar_v2(conteudo: dict, digital_core: str) -> dict:
    """Sela o conteúdo v2 (dict JSON) com AES-256-GCM sob a chave
    derivada da digital. Nonce aleatório de 12 bytes por lacre."""
    if conteudo.get("versao") != VERSAO:
        raise ValueError("conteudo_sem_versao_2")
    chave = auth_casa._chave_cofre(digital_core)  # 32 bytes
    nonce = secrets.token_bytes(NONCE_BYTES)
    dados = json.dumps(conteudo, sort_keys=True).encode("utf-8")
    ct = AESGCM(chave).encrypt(nonce, dados, None)  # ct || tag(16B)
    return {"versao": VERSAO, "alg": ALG,
            "nonce": nonce.hex(), "ct": ct.hex()}


def abrir_v2(env: dict, digital_core: str) -> dict:
    """Abre o envelope v2 com a digital. Lacre errado -> ValueError
    (a autenticação GCM rejeita digital errada e qualquer adulteração)."""
    if env.get("versao") != VERSAO:
        raise ValueError("envelope_nao_e_v2")
    if env.get("alg") != ALG:
        raise ValueError("algoritmo_nao_suportado")
    chave = auth_casa._chave_cofre(digital_core)
    try:
        nonce = bytes.fromhex(env["nonce"])
        ct = bytes.fromhex(env["ct"])
    except (KeyError, ValueError) as exc:
        raise ValueError("envelope_malformado") from exc
    if len(nonce) != NONCE_BYTES:
        raise ValueError("envelope_malformado")
    try:
        dados = AESGCM(chave).decrypt(nonce, ct, None)
    except InvalidTag as exc:
        raise ValueError("lacre_invalido") from exc
    return json.loads(dados.decode("utf-8"))
