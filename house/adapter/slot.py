"""FRUIT REELS — a maquininha de frutas do GAMETIME.

Regras do dono (18/12/2026): máquina INDIVIDUAL (a jogadora
contra a casa), jogada com XP interno (sem valor em dinheiro,
sem troca externa), SEM extração (os registros de giro só
operam o jogo e a carteira) e com a economia declarada dele:
a casa ganha 70% e 30% volta pras jogadoras, SEMPRE — o
retorno teórico é 30% POR CONSTRUÇÃO, calculado exatamente
dos pesos e da tabela, e a página pública mostra a tabela
inteira e o retorno teórico: a vantagem da casa é escrita,
nunca escondida.

Refino do dono (18/12/2026 04:48) — prêmios estilo Robin
Hood: dentro dos mesmos 30%, uma parte relevante do retorno
se concentra num tier de prêmios grandes e raros (a trinca
de SETE, o jackpot da máquina), em vez de retorno todo miúdo
e uniforme; o restante vai em prêmios de linha pequenos. O
tier grande é um prêmio FIXO raro (26.219× a aposta, 1 em
262.144 giros): o mesmo valor esperado de um jackpot
progressivo alimentado pelas apostas, sem a dívida nem a
máquina de estados do fundo progressivo — a conservação por
eventos (giros das jogadoras + casa = 0) fica provável linha
a linha no livro.

Este módulo é só configuração e matemática: símbolos, pesos
por rolo, tabela de pagamentos, avaliação de uma linha e o
RTP teórico como fração exata. O sorteio usa o módulo
secrets (RNG do servidor) e quem chama registra o resultado
no ato — os símbolos exibidos SÃO o resultado assentado.
"""

from __future__ import annotations

import secrets
from fractions import Fraction

# Símbolos na ordem da tabela: (código, nome de exibição,
# peso por rolo). Cada rolo tem 64 paradas; o peso é quantas
# paradas do rolo mostram o símbolo.
SIMBOLOS: tuple[tuple[str, str, int], ...] = (
    ("SETE", "Seven", 1),
    ("MELANCIA", "Melon", 3),
    ("UVA", "Grape", 5),
    ("AMEIXA", "Plum", 7),
    ("LARANJA", "Orange", 12),
    ("LIMAO", "Lemon", 16),
    ("CEREJA", "Cherry", 20),
)

PARADAS_POR_ROLO = 64

PESOS: dict[str, int] = {cod: peso for cod, _nome, peso in SIMBOLOS}
NOMES: dict[str, str] = {cod: nome for cod, nome, _peso in SIMBOLOS}

# As 64 paradas de um rolo, expandidas: sortear é escolher
# uma parada uniformemente (secrets) e ler o símbolo dela.
PARADAS: tuple[str, ...] = tuple(
    cod for cod, _nome, peso in SIMBOLOS for _ in range(peso))

# Tabela de pagamentos, em múltiplos da aposta. A trinca é
# os três rolos iguais; o par paga só nos DOIS PRIMEIROS
# rolos (o terceiro diferente — trinca é avaliada antes).
PAGAMENTOS_TRINCA: dict[str, int] = {
    "SETE": 26219,
    "MELANCIA": 300,
    "UVA": 60,
    "AMEIXA": 20,
    "LARANJA": 5,
    "LIMAO": 2,
    "CEREJA": 1,
}
PAGAMENTOS_PAR: dict[str, int] = {
    "SETE": 5,
    "MELANCIA": 1,
    "UVA": 1,
    "AMEIXA": 1,
    "LARANJA": 0,
    "LIMAO": 0,
    "CEREJA": 0,
}

# A aposta é em XP inteiro, nesta faixa — sem crédito, sem
# fiado: saldo insuficiente nem gira (a camada recusa).
APOSTA_MINIMA = 1
APOSTA_MAXIMA = 100

# O tier grande: a trinca de SETE. Probabilidade exata de
# 1 em 262.144 giros e 26.219× a aposta quando sai.
CODIGO_JACKPOT = "SETE"


def avaliar(s1: str, s2: str, s3: str) -> tuple[str, int]:
    """Avalia uma linha sorteada: (combinação, multiplicador).

    A combinação descreve o que os rolos mostram de fato —
    TRINCA_<símbolo>, PAR_<símbolo> (par nos dois primeiros
    rolos) ou NADA — e o multiplicador é o da tabela (0 quando
    a combinação não paga)."""
    if s1 == s2 == s3:
        return ("TRINCA_" + s1, PAGAMENTOS_TRINCA[s1])
    if s1 == s2:
        return ("PAR_" + s1, PAGAMENTOS_PAR[s1])
    return ("NADA", 0)


def sortear() -> tuple[str, str, str]:
    """Sorteia os três rolos com o RNG do servidor (secrets)."""
    return (secrets.choice(PARADAS), secrets.choice(PARADAS),
            secrets.choice(PARADAS))


def _retorno_esperado(
        apenas: str | None = None) -> Fraction:
    """Retorno esperado por unidade apostada, exato.

    Percorre os 7³ resultados possíveis ponderados pelos
    pesos dos rolos e soma prêmio × probabilidade usando a
    PRÓPRIA função de avaliação da máquina — a prova do RTP
    testa a tabela real, não uma cópia dela. Com `apenas`,
    restringe a soma às combinações daquele desfecho (usado
    pra medir a fração do retorno que o jackpot carrega)."""
    total = Fraction(0)
    for a, wa in PESOS.items():
        for b, wb in PESOS.items():
            for c, wc in PESOS.items():
                combinacao, mult = avaliar(a, b, c)
                if apenas is not None and combinacao != apenas:
                    continue
                total += Fraction(wa * wb * wc * mult,
                                  PARADAS_POR_ROLO ** 3)
    return total


def rtp_teorico() -> Fraction:
    """O retorno teórico da máquina: 78.643/262.144 do que
    entra — 29,99992%, os 30% do dono dentro de 0,00008 p.p.,
    por construção (pesos e tabela), não por amostragem."""
    return _retorno_esperado()


def fracao_do_jackpot() -> Fraction:
    """Que fração de TODO o retorno mora no tier grande
    (a trinca de SETE): 1/3 do retorno, por desenho —
    o estilo Robin Hood do dono."""
    return (_retorno_esperado("TRINCA_" + CODIGO_JACKPOT)
            / _retorno_esperado())


def probabilidade_trinca(codigo: str) -> Fraction:
    """Probabilidade exata de uma trinca do símbolo dado."""
    w = PESOS[codigo]
    return Fraction(w ** 3, PARADAS_POR_ROLO ** 3)


def probabilidade_par(codigo: str) -> Fraction:
    """Probabilidade exata do par pagável do símbolo dado
    (dois primeiros rolos iguais a ele, terceiro diferente)."""
    w = PESOS[codigo]
    return Fraction(w * w * (PARADAS_POR_ROLO - w),
                    PARADAS_POR_ROLO ** 3)
