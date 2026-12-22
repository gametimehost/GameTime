#!/usr/bin/env python3
"""GAMETIME Private Messenger — the client-side cryptography.

Protocol v1 (public, auditable — the construction below is the
same text the public page at ?action=mensageiro renders):

  Keys        the secp256k1 principal keypair each identity
              already has. Her private key never leaves her
              custody file; the server never sees it.
  Agreement   ECDH: S = my_private x her_public (== her_private
              x my_public). The shared secret is S.x, 32 bytes
              big-endian.
  Key         HKDF-SHA256 (RFC 5869): IKM = shared secret,
              salt = the message nonce (16 bytes), info =
              "GAMETIME/MENSAGEM/v1|{sender_id}|{recipient_id}",
              L = 44. Key = OKM[0:32], IV = OKM[32:44]. A fresh
              nonce per message means a fresh key per message.
  Encryption  AES-256-GCM, AAD =
              "GAMETIME/MENSAGEM/v1|{sender}|{recipient}|{nonce}".
              The wire package is {v, nonce, ct} with ct =
              base64(ciphertext || 16-byte tag).
  Signature   ECDSA over secp256k1 (RFC 6979 deterministic k,
              SHA-256) of the string
              "GAMETIME/MENSAGEM/v1|{sender}|{recipient}|{nonce}|"
              + sha256_hex(ciphertext_bytes) — the same
              verification the identity layer already uses.
  Server      stores ONLY the package + delivery metadata
              (sender, recipient, instant, size) and checks the
              signature. It holds no key and can read nothing.

Everything here is Python stdlib: the curve math is the same
pure-Python secp256k1 the identity layer verifies signatures
with, HKDF is HMAC-SHA256, and AES-256-GCM is a careful
from-the-spec implementation pinned by published test vectors
(NIST GCM cases + RFC 5869) in testar_mensageiro.py — the
guarantee is verifiable, not promised.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from typing import Any

from identidade import (
    _G,
    _N,
    _multiplicar,
    _ponto_de_publica,
    _publica_canonica,
    verificar_assinatura,
)

VERSAO = "GAMETIME/MENSAGEM/v1"
TEXTO_MAX = 4000
NONCE_BYTES = 16


class ErroMensageiro(Exception):
    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


# ---------- HKDF-SHA256 (RFC 5869) ----------

def hkdf_sha256(ikm: bytes, salt: bytes, info: bytes,
                tamanho: int) -> bytes:
    if not salt:
        salt = b"\x00" * 32
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    saida = b""
    bloco = b""
    contador = 1
    while len(saida) < tamanho:
        bloco = hmac.new(
            prk, bloco + info + bytes([contador]),
            hashlib.sha256).digest()
        saida += bloco
        contador += 1
    return saida[:tamanho]


# ---------- AES-256 (FIPS-197), só cifrar — o GCM só usa o
# caminho direto (CTR), então nenhuma cifra inversa é precisa.

def _gf_mul8(a: int, b: int) -> int:
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = ((a << 1) ^ (0x1B if a & 0x80 else 0)) & 0xFF
        b >>= 1
    return r


def _montar_sbox() -> list[int]:
    sbox = []
    for x in range(256):
        inv = 0
        if x:
            inv = 1
            base, exp = x, 254
            while exp:
                if exp & 1:
                    inv = _gf_mul8(inv, base)
                base = _gf_mul8(base, base)
                exp >>= 1
        s = inv
        for rot in (1, 2, 3, 4):
            s ^= ((inv << rot) | (inv >> (8 - rot))) & 0xFF
        sbox.append((s ^ 0x63) & 0xFF)
    return sbox


_SBOX = _montar_sbox()
_RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40)


def _expandir_chave_aes256(chave: bytes) -> list[bytes]:
    if len(chave) != 32:
        raise ErroMensageiro("chave_aes_invalida")
    palavras = [list(chave[i:i + 4]) for i in range(0, 32, 4)]
    for i in range(8, 60):
        temp = list(palavras[i - 1])
        if i % 8 == 0:
            temp = temp[1:] + temp[:1]
            temp = [_SBOX[b] for b in temp]
            temp[0] ^= _RCON[i // 8 - 1]
        elif i % 8 == 4:
            temp = [_SBOX[b] for b in temp]
        palavras.append(
            [palavras[i - 8][j] ^ temp[j] for j in range(4)])
    return [
        bytes(b for palavra in palavras[4 * r:4 * r + 4]
              for b in palavra)
        for r in range(15)
    ]


def _aes_cifrar_bloco(chaves: list[bytes], bloco: bytes) -> bytes:
    estado = [[bloco[4 * c + r] for c in range(4)] for r in range(4)]

    def somar(chave_ronda: bytes) -> None:
        for c in range(4):
            for r in range(4):
                estado[r][c] ^= chave_ronda[4 * c + r]

    def sub_bytes() -> None:
        for r in range(4):
            for c in range(4):
                estado[r][c] = _SBOX[estado[r][c]]

    def deslocar() -> None:
        for r in range(1, 4):
            estado[r] = estado[r][r:] + estado[r][:r]

    def misturar() -> None:
        for c in range(4):
            coluna = [estado[r][c] for r in range(4)]
            for r in range(4):
                estado[r][c] = (
                    _gf_mul8(coluna[r], 2)
                    ^ _gf_mul8(coluna[(r + 1) % 4], 3)
                    ^ coluna[(r + 2) % 4]
                    ^ coluna[(r + 3) % 4])

    somar(chaves[0])
    for ronda in range(1, 14):
        sub_bytes()
        deslocar()
        misturar()
        somar(chaves[ronda])
    sub_bytes()
    deslocar()
    somar(chaves[14])
    return bytes(estado[r][c] for c in range(4) for r in range(4))


# ---------- AES-256-GCM (NIST SP 800-38D) ----------

def _ghash_multiplicar(x: int, y: int) -> int:
    z = 0
    v = y
    for i in range(128):
        if (x >> (127 - i)) & 1:
            z ^= v
        if v & 1:
            v = (v >> 1) ^ 0xE1000000000000000000000000000000
        else:
            v >>= 1
    return z


def _ghash(h: int, dados: bytes) -> int:
    y = 0
    for i in range(0, len(dados), 16):
        bloco = dados[i:i + 16].ljust(16, b"\x00")
        y = _ghash_multiplicar(y ^ int.from_bytes(bloco, "big"), h)
    return y


def aes256gcm_cifrar(chave: bytes, iv: bytes, texto: bytes,
                     aad: bytes = b"") -> bytes:
    """Devolve ciphertext||tag (16 bytes). IV de 12 bytes."""
    if len(iv) != 12:
        raise ErroMensageiro("iv_invalido")
    chaves = _expandir_chave_aes256(chave)
    h = int.from_bytes(_aes_cifrar_bloco(chaves, b"\x00" * 16),
                       "big")
    j0 = iv + b"\x00\x00\x00\x01"
    cifra = bytearray()
    contador = 1
    for i in range(0, len(texto), 16):
        contador += 1
        j = iv + contador.to_bytes(4, "big")
        fluxo = _aes_cifrar_bloco(chaves, j)
        bloco = texto[i:i + 16]
        cifra.extend(b ^ f for b, f in zip(bloco, fluxo))
    cifra = bytes(cifra)
    comprimentos = (
        (len(aad) * 8).to_bytes(8, "big")
        + (len(cifra) * 8).to_bytes(8, "big"))
    s = _ghash(h, aad.ljust(
        (len(aad) + 15) // 16 * 16, b"\x00") + cifra.ljust(
        (len(cifra) + 15) // 16 * 16, b"\x00") + comprimentos)
    tag = (
        s ^ int.from_bytes(_aes_cifrar_bloco(chaves, j0), "big")
    ).to_bytes(16, "big")
    return cifra + tag


def aes256gcm_decifrar(chave: bytes, iv: bytes, pacote: bytes,
                       aad: bytes = b"") -> bytes:
    if len(pacote) < 16 or len(iv) != 12:
        raise ErroMensageiro("pacote_invalido")
    cifra, tag = pacote[:-16], pacote[-16:]
    chaves = _expandir_chave_aes256(chave)
    h = int.from_bytes(_aes_cifrar_bloco(chaves, b"\x00" * 16),
                       "big")
    j0 = iv + b"\x00\x00\x00\x01"
    comprimentos = (
        (len(aad) * 8).to_bytes(8, "big")
        + (len(cifra) * 8).to_bytes(8, "big"))
    s = _ghash(h, aad.ljust(
        (len(aad) + 15) // 16 * 16, b"\x00") + cifra.ljust(
        (len(cifra) + 15) // 16 * 16, b"\x00") + comprimentos)
    esperado = (
        s ^ int.from_bytes(_aes_cifrar_bloco(chaves, j0), "big")
    ).to_bytes(16, "big")
    if not hmac.compare_digest(tag, esperado):
        raise ErroMensageiro("autenticacao_falhou")
    texto = bytearray()
    contador = 1
    for i in range(0, len(cifra), 16):
        contador += 1
        j = iv + contador.to_bytes(4, "big")
        fluxo = _aes_cifrar_bloco(chaves, j)
        bloco = cifra[i:i + 16]
        texto.extend(b ^ f for b, f in zip(bloco, fluxo))
    return bytes(texto)


# ---------- ECDH + derivação por mensagem ----------

def segredo_ecdh(priv_hex: str, publica_hex: str) -> bytes:
    """S = priv x Pub; o segredo é S.x em 32 bytes big-endian.
    O MESMO segredo sai dos dois lados — é o coração do ECDH."""
    try:
        priv = int(str(priv_hex).strip().lower(), 16)
    except ValueError:
        raise ErroMensageiro("chave_privada_invalida")
    if not (1 <= priv < _N):
        raise ErroMensageiro("chave_privada_invalida")
    ponto = _multiplicar(priv, _ponto_de_publica(publica_hex))
    if ponto is None:
        raise ErroMensageiro("acordo_invalido")
    return ponto[0].to_bytes(32, "big")


def _info(de_id: str, para_id: str) -> bytes:
    return f"{VERSAO}|{de_id}|{para_id}".encode("utf-8")


def _aad(de_id: str, para_id: str, nonce_hex: str) -> bytes:
    return f"{VERSAO}|{de_id}|{para_id}|{nonce_hex}".encode(
        "utf-8")


def derivar_chave_iv(segredo: bytes, nonce: bytes, de_id: str,
                     para_id: str) -> tuple[bytes, bytes]:
    okm = hkdf_sha256(segredo, nonce, _info(de_id, para_id), 44)
    return okm[:32], okm[32:44]


# ---------- assinatura ECDSA determinística (RFC 6979) ----------

def _k_deterministico(priv: int, z_bytes: bytes) -> int:
    bx = priv.to_bytes(32, "big")
    bh = (int.from_bytes(z_bytes, "big") % _N).to_bytes(32, "big")
    v = b"\x01" * 32
    k = b"\x00" * 32
    k = hmac.new(k, v + b"\x00" + bx + bh, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    k = hmac.new(k, v + b"\x01" + bx + bh, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    while True:
        v = hmac.new(k, v, hashlib.sha256).digest()
        candidato = int.from_bytes(v, "big")
        if 1 <= candidato < _N:
            return candidato
        k = hmac.new(
            k, v + b"\x00", hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()


def assinar(priv_hex: str, mensagem: str) -> str:
    """ECDSA/secp256k1 sobre SHA-256(mensagem), k determinístico
    (RFC 6979) — a assinatura de um pacote é reproduzível por
    qualquer um que tenha a chave de TESTE do vetor público, e
    verificável pela verificar_assinatura da camada."""
    priv = int(str(priv_hex).strip().lower(), 16)
    z_bytes = hashlib.sha256(mensagem.encode("utf-8")).digest()
    z = int.from_bytes(z_bytes, "big")
    k = _k_deterministico(priv, z_bytes)
    ponto = _multiplicar(k, _G)
    assert ponto is not None
    r = ponto[0] % _N
    s = (pow(k, -1, _N) * (z + r * priv)) % _N
    if r == 0 or s == 0:  # estatisticamente impossível com 6979
        raise ErroMensageiro("assinatura_falhou")
    return (r.to_bytes(32, "big") + s.to_bytes(32, "big")).hex()


def mensagem_canonica(de_id: str, para_id: str, nonce_hex: str,
                      ct_bytes: bytes) -> str:
    """A string exata que a remetente assina e o servidor
    confere — pública, parte do protocolo."""
    return (
        f"{VERSAO}|{de_id}|{para_id}|{nonce_hex}|"
        + hashlib.sha256(ct_bytes).hexdigest()
    )


# ---------- o pacote de fio: cifrar, assinar, abrir ----------

def preparar_envio(priv_hex: str, publica_destinataria: str,
                   de_id: str, para_id: str, texto: str,
                   nonce: bytes | None = None) -> dict[str, Any]:
    """Cifra e assina UMA mensagem. Devolve o pacote pronto
    pra action=msg_enviar: {para, nonce, ct, assinatura}.
    A chave privada nunca sai daqui — só o pacote viaja."""
    if not isinstance(texto, str) or not texto.strip():
        raise ErroMensageiro("texto_vazio")
    if len(texto) > TEXTO_MAX:
        raise ErroMensageiro("texto_muito_longo")
    if nonce is None:
        nonce = secrets.token_bytes(NONCE_BYTES)
    if len(nonce) != NONCE_BYTES:
        raise ErroMensageiro("nonce_invalido")
    nonce_hex = nonce.hex()
    segredo = segredo_ecdh(priv_hex, publica_destinataria)
    chave, iv = derivar_chave_iv(segredo, nonce, de_id, para_id)
    ct_bytes = aes256gcm_cifrar(
        chave, iv, texto.encode("utf-8"),
        _aad(de_id, para_id, nonce_hex))
    assinatura = assinar(
        priv_hex,
        mensagem_canonica(de_id, para_id, nonce_hex, ct_bytes))
    return {
        "para": para_id,
        "nonce": nonce_hex,
        "ct": base64.b64encode(ct_bytes).decode("ascii"),
        "assinatura": assinatura,
    }


def abrir_mensagem(priv_hex: str, publica_remetente: str,
                   de_id: str, para_id: str, nonce_hex: str,
                   ct_b64: str) -> str:
    """O caminho inverso, do lado de quem recebe: deriva a
    MESMA chave pelo ECDH e abre o pacote. Tag errada =
    ErroMensageiro(autenticacao_falhou) — nada de texto pela
    metade."""
    try:
        nonce = bytes.fromhex(str(nonce_hex).strip().lower())
        ct_bytes = base64.b64decode(str(ct_b64), validate=True)
    except Exception:
        raise ErroMensageiro("pacote_invalido")
    segredo = segredo_ecdh(priv_hex, publica_remetente)
    chave, iv = derivar_chave_iv(segredo, nonce, de_id, para_id)
    texto = aes256gcm_decifrar(
        chave, iv, ct_bytes, _aad(de_id, para_id, nonce_hex))
    return texto.decode("utf-8")


def conferir_assinatura_pacote(publica_remetente: str, de_id: str,
                               para_id: str, nonce_hex: str,
                               ct_b64: str,
                               assinatura_hex: str) -> bool:
    """A MESMA conferência que o servidor faz (ele usa a
    verificar_assinatura da camada — aqui é o atalho do
    cliente pros testes)."""
    try:
        ct_bytes = base64.b64decode(str(ct_b64), validate=True)
    except Exception:
        return False
    return verificar_assinatura(
        publica_remetente,
        mensagem_canonica(de_id, para_id, nonce_hex, ct_bytes),
        assinatura_hex)


# ---------- vetor público de teste ----------
# Chaves de TESTE (1 e 2 — constantes públicas, as públicas são
# o gerador G e 2G, conhecidas de qualquer livro de secp256k1).
# NUNCA foram nem serão chaves de conta real. Qualquer IA pode
# refazer cada número abaixo com as próprias mãos: é esse o
# ponto de publicar o vetor.

VETOR_ENTRADAS = {
    "alice_priv": "0" * 63 + "1",
    "bob_priv": "0" * 63 + "2",
    "de_id": "id_aaaaaaaaaaaaaaaaaaaaaaaa",
    "para_id": "id_bbbbbbbbbbbbbbbbbbbbbbbb",
    "nonce": "000102030405060708090a0b0c0d0e0f",
    "texto": "GAMETIME messenger test vector: the house cannot "
             "read this.",
}


def calcular_vetor() -> dict[str, str]:
    e = VETOR_ENTRADAS
    alice_pub = _publica_canonica(
        _ponto_para_hex(_multiplicar(int(e["alice_priv"], 16), _G)))
    bob_pub = _publica_canonica(
        _ponto_para_hex(_multiplicar(int(e["bob_priv"], 16), _G)))
    segredo = segredo_ecdh(e["alice_priv"], bob_pub)
    chave, iv = derivar_chave_iv(
        segredo, bytes.fromhex(e["nonce"]),
        e["de_id"], e["para_id"])
    pacote = preparar_envio(
        e["alice_priv"], bob_pub, e["de_id"], e["para_id"],
        e["texto"], nonce=bytes.fromhex(e["nonce"]))
    return {
        "alice_pub": alice_pub,
        "bob_pub": bob_pub,
        "segredo_ecdh": segredo.hex(),
        "chave_hkdf": chave.hex(),
        "iv_hkdf": iv.hex(),
        "ct": pacote["ct"],
        "assinatura": pacote["assinatura"],
    }


def _ponto_para_hex(ponto: tuple[int, int] | None) -> str:
    assert ponto is not None
    x, y = ponto
    return "04" + f"{x:064x}" + f"{y:064x}"


VETOR_PUBLICADO = calcular_vetor()
