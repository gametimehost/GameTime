"""
nano_casa.py — Protótipo de LABORATÓRIO da camada Nano do GAMETIME.

Especificação: ~/workspace/sala-de-defesa/especificacao-nano.md
Vitrine: dados falsos, offline, stdlib apenas. NENHUMA chamada de rede,
nenhuma carteira real, nenhum fundo. Derivação local de endereço Nano
(seed -> privada -> publica Ed25519-Blake2b -> endereco nano_) + livro
mock com o evento VALIDACAO_NANO (so-acrescimo, idempotente).

ATENCAO (item 11 da especificacao): a derivacao aqui e provada por
consistencia interna (determinismo, checksum, ida-e-volta). Antes de
qualquer producao, ela tem que bater byte a byte com o vetor de teste
oficial da Nano / implementacao de referencia.
"""

import hashlib
import json
import os
import secrets

# ---------------------------------------------------------------------------
# Constantes da rede Nano (congeladas na especificacao, item 9)
# ---------------------------------------------------------------------------

ALFABETO_NANO = "13456789abcdefghijkmnopqrstuwxyz"
PREFIXO = "nano_"
INDICE_PADRAO = 0
VALOR_VALIDACAO_RAW = 1

# ---------------------------------------------------------------------------
# BLAKE2b
# ---------------------------------------------------------------------------

def _blake2b(dados: bytes, tamanho: int) -> bytes:
    return hashlib.blake2b(dados, digest_size=tamanho).digest()

# ---------------------------------------------------------------------------
# Ed25519-Blake2b — aritmetica da curva (puro Python, so pro prototipo)
# A Nano usa Ed25519 com BLAKE2b-512 no lugar do SHA-512.
# ---------------------------------------------------------------------------

_P = 2**255 - 19
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _x_de_y(y: int) -> int:
    """Recupera x a partir de y na curva -x^2 + y^2 = 1 + d x^2 y^2."""
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if x & 1:
        x = _P - x
    return x


_BY = (4 * pow(5, _P - 2, _P)) % _P
_B = (_x_de_y(_BY), _BY)  # ponto base, x par
_NEUTRO = (0, 1)


def _somar(p1, p2):
    x1, y1 = p1
    x2, y2 = p2
    comum = _D * x1 * x2 * y1 * y2 % _P
    x3 = (x1 * y2 + x2 * y1) * pow(1 + comum, _P - 2, _P) % _P
    y3 = (y1 * y2 + x1 * x2) * pow(1 - comum, _P - 2, _P) % _P
    return (x3, y3)


def _multiplicar(ponto, escalar: int):
    resultado = _NEUTRO
    atual = ponto
    while escalar:
        if escalar & 1:
            resultado = _somar(resultado, atual)
        atual = _somar(atual, atual)
        escalar >>= 1
    return resultado


def _codificar_ponto(ponto) -> bytes:
    x, y = ponto
    bits = y | ((x & 1) << 255)
    return bits.to_bytes(32, "little")


def publica_de_privada(privada: bytes) -> bytes:
    """Ed25519-Blake2b: h = BLAKE2b-512(privada); a = clamp(h[:32]); A = a*B."""
    if len(privada) != 32:
        raise ValueError("chave privada Nano tem 32 bytes")
    h = _blake2b(privada, 64)
    a_bytes = bytearray(h[:32])
    a_bytes[0] &= 248
    a_bytes[31] &= 63
    a_bytes[31] |= 64
    a = int.from_bytes(a_bytes, "little")
    return _codificar_ponto(_multiplicar(_B, a))

# ---------------------------------------------------------------------------
# Derivacao Nano: seed -> privada -> publica -> endereco
# ---------------------------------------------------------------------------

def gerar_seed() -> bytes:
    """Seed de 32 bytes. No mundo real, nasce do lado DELA; aqui, dado falso."""
    return secrets.token_bytes(32)


def derivar_privada(seed: bytes, indice: int = INDICE_PADRAO) -> bytes:
    """privada = BLAKE2b-256(seed || indice em 4 bytes big-endian)."""
    if len(seed) != 32:
        raise ValueError("seed Nano tem 32 bytes")
    if not (0 <= indice <= 0xFFFFFFFF):
        raise ValueError("indice fora do intervalo")
    return _blake2b(seed + indice.to_bytes(4, "big"), 32)


def derivar_publica(seed: bytes, indice: int = INDICE_PADRAO) -> bytes:
    return publica_de_privada(derivar_privada(seed, indice))

# ---------------------------------------------------------------------------
# base32 da Nano + endereco
# ---------------------------------------------------------------------------

def _b32_codificar(dados: bytes) -> str:
    bits = "".join(f"{byte:08b}" for byte in dados)
    bits = bits.rjust((len(bits) + 4) // 5 * 5, "0")
    return "".join(ALFABETO_NANO[int(bits[i:i + 5], 2)]
                   for i in range(0, len(bits), 5))


def _b32_decodificar(texto: str, num_bytes: int) -> bytes:
    bits = ""
    for ch in texto:
        pos = ALFABETO_NANO.find(ch)
        if pos < 0:
            raise ValueError(f"caractere fora do alfabeto Nano: {ch!r}")
        bits += f"{pos:05b}"
    bits = bits[len(bits) - num_bytes * 8:]  # descarta o preenchimento inicial
    return int(bits, 2).to_bytes(num_bytes, "big")


def endereco_de_publica(publica: bytes) -> str:
    """nano_ + base32(publica)[52] + base32(checksum invertido)[8]."""
    if len(publica) != 32:
        raise ValueError("chave publica Nano tem 32 bytes")
    checksum = _blake2b(publica, 5)[::-1]
    return PREFIXO + _b32_codificar(publica) + _b32_codificar(checksum)


def endereco_de_seed(seed: bytes, indice: int = INDICE_PADRAO) -> str:
    return endereco_de_publica(derivar_publica(seed, indice))


def validar_endereco(endereco) -> bool:
    """Confere formato, alfabeto e checksum. Matematica local, sem rede."""
    try:
        publica, _ = decodificar_endereco(endereco)
        return endereco_de_publica(publica) == endereco
    except (ValueError, TypeError):
        return False


def decodificar_endereco(endereco: str):
    """Retorna (publica_bytes, checksum_bytes) ou levanta ValueError."""
    if not isinstance(endereco, str) or not endereco.startswith(PREFIXO):
        raise ValueError("endereco sem o prefixo nano_")
    corpo = endereco[len(PREFIXO):]
    if len(corpo) != 60:
        raise ValueError("endereco Nano tem 60 caracteres apos o prefixo")
    publica = _b32_decodificar(corpo[:52], 32)
    checksum = _b32_decodificar(corpo[52:], 5)
    if _blake2b(publica, 5)[::-1] != checksum:
        raise ValueError("checksum nao confere")
    return publica, checksum

# ---------------------------------------------------------------------------
# Livro mock — evento VALIDACAO_NANO (so-acrescimo, idempotente)
# ---------------------------------------------------------------------------

class ValidacaoRecusada(Exception):
    pass


def _ler_eventos(caminho_livro: str):
    if not os.path.exists(caminho_livro):
        return []
    with open(caminho_livro, "r", encoding="utf-8") as arq:
        return [json.loads(linha) for linha in arq if linha.strip()]


def registrar_validacao(caminho_livro: str, *, internal_ref: str,
                        endereco_nano: str, hash_bloco: str,
                        valor_raw: int, origem: str,
                        endereco_tesouraria: str, instante: str) -> dict:
    """
    Vigia mock: dado um 'recebido' simulado (o bloco de envio cimentado),
    anexa VALIDACAO_NANO ao livro. Idempotente pela hash do bloco:
    a mesma hash apresentada de novo devolve o evento existente, sem anexar.
    Recusa: endereco invalido, valor != 1 raw, origem != tesouraria.
    """
    if not validar_endereco(endereco_nano):
        raise ValidacaoRecusada("endereco Nano invalido (checksum)")
    if valor_raw != VALOR_VALIDACAO_RAW:
        raise ValidacaoRecusada("valor diferente de 1 raw")
    if origem != endereco_tesouraria:
        raise ValidacaoRecusada("origem diferente da tesouraria")

    for evento in _ler_eventos(caminho_livro):
        if evento.get("tipo") == "VALIDACAO_NANO" and \
                evento.get("hash_bloco") == hash_bloco:
            return evento  # idempotente: nao anexa de novo

    evento = {
        "tipo": "VALIDACAO_NANO",
        "internal_ref": internal_ref,
        "endereco_nano": endereco_nano,
        "hash_bloco": hash_bloco,
        "valor_raw": valor_raw,
        "origem": origem,
        "instante_deteccao": instante,
    }
    with open(caminho_livro, "a", encoding="utf-8") as arq:
        arq.write(json.dumps(evento, ensure_ascii=False, sort_keys=True) + "\n")
    return evento
