#!/usr/bin/env python3
"""
nano_assinatura.py — Assinatura Ed25519-Blake2b (a assinatura da Nano).

O nano_casa.py tem a matemática de pontos e a derivação da pública
(publica_de_privada), mas NÃO tinha assinar/verificar. Este módulo
completa a peça, no padrão RFC 8032 com BLAKE2b-512 no lugar do
SHA-512 (é a variante que a rede Nano usa — spec item 1):

    h        = BLAKE2b-512(privada)          ; a = clamp(h[:32]),
                                             ; prefixo = h[32:]
    A        = a·B                            (a pública)
    r        = BLAKE2b-512(prefixo || M) mod L
    R        = r·B
    S        = (r + BLAKE2b-512(R || A || M)·a) mod L
    assinatura = codificar(R) || S em 32 bytes little-endian

Verificação: S·B == R + BLAKE2b-512(R || A || M)·A, com S < L e os
pontos R e A decodificáveis da codificação Ed25519.

A "privada" aqui é a chave da conta: derivar_privada(seed, índice) do
nano_casa (BLAKE2b-256(seed || índice_be32)). Os ajudantes por seed
usam sempre o índice congelado da spec (0).
"""

import hashlib

import nano_casa

# Ordem do grupo Ed25519.
_L = 2**252 + 27742317777372353535851937790883648493
_P = nano_casa._P
_D = nano_casa._D
_I = nano_casa._I
_B = nano_casa._B


def _blake2b512(dados: bytes) -> bytes:
    return hashlib.blake2b(dados, digest_size=64).digest()


def _clamp(h32: bytes) -> int:
    a = bytearray(h32)
    a[0] &= 248
    a[31] &= 63
    a[31] |= 64
    return int.from_bytes(a, "little")


def _decodificar_ponto(dados: bytes):
    """Codificação Ed25519 (y com o bit de sinal de x no topo) -> ponto.
    Levanta ValueError se a codificação não é um ponto da curva."""
    if len(dados) != 32:
        raise ValueError("ponto codificado tem 32 bytes")
    bits = int.from_bytes(dados, "little")
    sinal = (bits >> 255) & 1
    y = bits & ((1 << 255) - 1)
    if y >= _P:
        raise ValueError("y fora do campo")
    # x^2 = (y^2 - 1) / (d y^2 + 1)
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if (x * x - xx) % _P != 0:
        raise ValueError("codificacao nao e ponto da curva")
    if (x & 1) != sinal:
        x = _P - x
    return (x, y)


def assinar_com_privada(privada: bytes, mensagem: bytes) -> bytes:
    """Assina a mensagem com a chave privada da conta Nano (32 bytes).
    Devolve 64 bytes: codificar(R) || S(LE)."""
    if len(privada) != 32:
        raise ValueError("chave privada Nano tem 32 bytes")
    h = _blake2b512(privada)
    a = _clamp(h[:32])
    prefixo = h[32:]
    publica = nano_casa.publica_de_privada(privada)
    r = int.from_bytes(_blake2b512(prefixo + mensagem), "little") % _L
    r_cod = nano_casa._codificar_ponto(nano_casa._multiplicar(_B, r))
    k = int.from_bytes(_blake2b512(r_cod + publica + mensagem),
                       "little") % _L
    s = (r + k * a) % _L
    return r_cod + s.to_bytes(32, "little")


def assinar_com_seed(seed: bytes, mensagem: bytes,
                     indice: int = nano_casa.INDICE_PADRAO) -> bytes:
    """Assina com a conta `indice` (congelado: 0) da seed dela."""
    return assinar_com_privada(nano_casa.derivar_privada(seed, indice),
                               mensagem)


def verificar(publica: bytes, mensagem: bytes, assinatura: bytes) -> bool:
    """Confere a assinatura Ed25519-Blake2b. Qualquer desvio -> False
    (nunca levanta: assinatura é dado de fora, não é confiável)."""
    try:
        if len(publica) != 32 or len(assinatura) != 64:
            return False
        r_cod = assinatura[:32]
        s = int.from_bytes(assinatura[32:], "little")
        if s >= _L:
            return False
        ponto_a = _decodificar_ponto(publica)
        ponto_r = _decodificar_ponto(r_cod)
        k = int.from_bytes(_blake2b512(r_cod + publica + mensagem),
                           "little") % _L
        esquerdo = nano_casa._multiplicar(_B, s)
        direito = nano_casa._somar(
            ponto_r, nano_casa._multiplicar(ponto_a, k))
        return esquerdo == direito
    except (ValueError, TypeError):
        return False
