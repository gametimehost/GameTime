#!/usr/bin/env python3
"""GAMETIME — motor de pôquer Texas Hold'em (stdlib apenas).

Duas metades independentes:

1. O AVALIADOR de mãos: recebe 5 a 7 cartas ("As", "Td", "9c")
   e devolve uma tupla comparável (categoria, desempates...) —
   a maior tupla é a melhor mão, tuplas iguais são empate
   exato. Categorias: 8 straight flush, 7 quadra, 6 full house,
   5 flush, 4 sequência, 3 trinca, 2 dois pares, 1 par, 0 carta
   alta. A roda A-2-3-4-5 é sequência de altura 5. A correção é
   provada contra vetores canônicos publicados (confrontos
   clássicos de livro, com empates exatos e potes divididos) —
   ver testar_poker.py.

2. A MESA: máquina de estados de uma mão de Hold'em pra 2 a 6
   jogadoras sobre um dict JSON (o estado inteiro vive num dict
   serializável; a camada persiste). Blinds, rodadas completas
   (pré-flop, flop, turn, river), ações fold/check/call/raise/
   all-in com vez controlada, side pots por camadas de
   compromisso, showdown pelo avaliador e pote dividido com a
   ficha ímpar pra primeira vencedora à esquerda do botão
   (regra declarada da casa). Sem cartas queimadas — o baralho
   é virtual e a ordem de distribuição é a clássica: uma carta
   por vez a partir do small blind, duas voltas; flop de três,
   turn e river de uma.

Regras da casa na fronteira (declaradas, não escondidas):
   - no heads-up o botão é o small blind e age primeiro no
     pré-flop (e por último depois do flop), como no jogo real;
   - o big blind tem a "opção" de subir se ninguém subiu — sai
     da contabilidade de quem já agiu, sem regra especial;
   - um all-in de subida MENOR que a subida mínima não reabre
     a aposta pra quem já agiu (ela só paga a diferença ou
     desiste) — a regra clássica de reabertura;
   - a ficha ímpar do pote dividido vai pras vencedoras em
     ordem de assento a partir da esquerda do botão, uma pra
     cada, até acabar o resto.
"""

from __future__ import annotations

import itertools
import secrets

_RANKS = "23456789TJQKA"
_NAIPES = "shdc"
_VALOR = {r: i + 2 for i, r in enumerate(_RANKS)}

CATEGORIAS = (
    "High card", "Pair", "Two pair", "Three of a kind",
    "Straight", "Flush", "Full house", "Four of a kind",
    "Straight flush",
)


class ErroPoker(Exception):
    """Erro de pôquer com código estável (acao_invalida etc.)."""

    def __init__(self, codigo: str) -> None:
        self.codigo = codigo
        super().__init__(codigo)


def baralho_completo() -> list[str]:
    return [r + n for r in _RANKS for n in _NAIPES]


def novo_baralho() -> list[str]:
    baralho = baralho_completo()
    secrets.SystemRandom().shuffle(baralho)
    return baralho


def _parse(carta: str) -> tuple[int, str]:
    if not isinstance(carta, str) or len(carta) != 2 \
            or carta[0] not in _VALOR or carta[1] not in _NAIPES:
        raise ErroPoker("carta_invalida")
    return _VALOR[carta[0]], carta[1]


# ---------- avaliador ----------

def _avaliar5(cartas: list[str]) -> tuple[int, ...]:
    parsed = [_parse(c) for c in cartas]
    ranks = sorted((v for v, _ in parsed), reverse=True)
    flush = len({n for _, n in parsed}) == 1
    unicos = sorted(set(ranks), reverse=True)
    reta = None
    if len(unicos) == 5:
        if unicos[0] - unicos[4] == 4:
            reta = unicos[0]
        elif unicos == [14, 5, 4, 3, 2]:
            reta = 5
    # Grupos (contagem, valor) em ordem: maior contagem, e no
    # empate o maior valor — é a ordem de força dos grupos.
    grupos = sorted(
        ((ranks.count(r), r) for r in set(ranks)), reverse=True)
    if reta is not None and flush:
        return (8, reta, 0, 0, 0, 0)
    if grupos[0][0] == 4:
        quadra = grupos[0][1]
        kicker = max(r for r in ranks if r != quadra)
        return (7, quadra, kicker, 0, 0, 0)
    if grupos[0][0] == 3 and grupos[1][0] == 2:
        return (6, grupos[0][1], grupos[1][1], 0, 0, 0)
    if flush:
        return (5, *ranks)
    if reta is not None:
        return (4, reta, 0, 0, 0, 0)
    if grupos[0][0] == 3:
        trinca = grupos[0][1]
        kickers = sorted(
            (r for r in ranks if r != trinca), reverse=True)
        return (3, trinca, *kickers, 0, 0)
    if grupos[0][0] == 2 and grupos[1][0] == 2:
        pares = sorted((grupos[0][1], grupos[1][1]), reverse=True)
        kicker = max(
            r for r in ranks if r not in (pares[0], pares[1]))
        return (2, pares[0], pares[1], kicker, 0, 0)
    if grupos[0][0] == 2:
        par = grupos[0][1]
        kickers = sorted(
            (r for r in ranks if r != par), reverse=True)
        return (1, par, *kickers, 0)
    return (0, *ranks)


def avaliar(cartas: list[str]) -> tuple[int, ...]:
    """A força da melhor mão de 5 dentro de 5 a 7 cartas."""
    if not 5 <= len(cartas) <= 7:
        raise ErroPoker("cartas_invalidas")
    return max(_avaliar5(list(combo))
               for combo in itertools.combinations(cartas, 5))


def nome_mao(forca: tuple[int, ...]) -> str:
    return CATEGORIAS[forca[0]]


# ---------- a mesa (uma mão) ----------

def _vivas(estado: dict) -> list[dict]:
    return [j for j in estado["jogadoras"] if not j["foldou"]]


def _acionaveis(estado: dict) -> list[dict]:
    return [j for j in _vivas(estado) if j["stack"] > 0]


def _por_iid(estado: dict, iid: str) -> dict:
    for j in estado["jogadoras"]:
        if j["iid"] == iid:
            return j
    raise ErroPoker("nao_participante")


def _precisa_agir(estado: dict, j: dict) -> bool:
    return (not j["foldou"] and j["stack"] > 0
            and (not j["agiu"]
                 or j["apostado_rua"] < estado["aposta_atual"]))


def _proxima_a_agir(estado: dict, ancora_assento: int) -> dict | None:
    """A próxima jogadora que precisa agir, em ordem de assento
    a partir de (exclusive) ancora_assento, com volta completa."""
    ordenadas = sorted(estado["jogadoras"],
                       key=lambda j: j["assento"])
    n = len(ordenadas)
    inicio = next(
        (i for i, j in enumerate(ordenadas)
         if j["assento"] == ancora_assento), -1)
    for passo in range(1, n + 1):
        j = ordenadas[(inicio + passo) % n]
        if _precisa_agir(estado, j):
            return j
    return None


def _pagar(j: dict, quanto: int, estado: dict) -> int:
    pago = min(int(quanto), j["stack"])
    j["stack"] -= pago
    j["apostado_rua"] += pago
    j["apostado_total"] += pago
    if j["stack"] == 0:
        j["allin"] = True
    return pago


def _registrar(estado: dict, j: dict, acao: str,
               automatico: bool = False) -> None:
    estado["historico"].append({
        "iid": j["iid"],
        "acao": acao,
        "para": j["apostado_rua"],
        "rua": estado["rua"],
        "automatico": bool(automatico),
    })


def _subiu(estado: dict, j: dict, novo_total_rua: int) -> None:
    """Aplica uma subida (raise ou all-in de subida) da jogadora
    j até novo_total_rua de compromisso na rua, com a regra de
    reabertura: incremento >= min_raise é subida cheia e REABRE
    a aposta (todas voltam a poder subir); menor é subida curta
    e não reabre — quem já agiu desde a última subida cheia (a
    própria autora da subida cheia inclusa) só paga ou desiste.
    É o flag `agiu` que carrega as duas coisas: ele diz quem
    ainda deve agir e quem ainda pode subir."""
    incremento = novo_total_rua - estado["aposta_atual"]
    _pagar(j, novo_total_rua - j["apostado_rua"], estado)
    estado["aposta_atual"] = novo_total_rua
    if incremento >= estado["min_raise"]:
        estado["min_raise"] = incremento
        for outra in estado["jogadoras"]:
            if outra is not j and not outra["foldou"]:
                outra["agiu"] = False
    j["agiu"] = True


def potes(estado: dict) -> list[dict]:
    """Os potes por camadas de compromisso total da mão. Cada
    camada: quem contribuiu até aquele nível divide a camada;
    quem desistiu contribuiu mas não é elegível."""
    niveis = sorted({j["apostado_total"]
                     for j in estado["jogadoras"]
                     if j["apostado_total"] > 0})
    saida = []
    anterior = 0
    for nivel in niveis:
        contribuintes = [j for j in estado["jogadoras"]
                         if j["apostado_total"] >= nivel]
        saida.append({
            "valor": (nivel - anterior) * len(contribuintes),
            "elegiveis": [j["iid"] for j in contribuintes
                          if not j["foldou"]],
        })
        anterior = nivel
    return saida


def total_pote(estado: dict) -> int:
    return sum(j["apostado_total"] for j in estado["jogadoras"])


def _assentar(estado: dict) -> None:
    """Fecha a mão: distribui os potes (showdown pelo avaliador
    ou vencedora única), calcula ganhos e líquidos."""
    vivas = _vivas(estado)
    ganhos = {j["iid"]: 0 for j in estado["jogadoras"]}
    detalhes = []
    ordenadas = sorted(estado["jogadoras"],
                       key=lambda j: j["assento"])
    # Ordem da ficha ímpar: assentos a partir da esquerda do
    # botão (o primeiro assento depois do botão, com volta).
    idx_botao = next(
        i for i, j in enumerate(ordenadas)
        if j["assento"] == estado["botao"])
    ordem_impar = [ordenadas[(idx_botao + 1 + k) % len(ordenadas)]
                   for k in range(len(ordenadas))]
    forcar_showdown = len(vivas) > 1
    for pote in potes(estado):
        elegiveis = pote["elegiveis"] or [j["iid"] for j in vivas]
        if len(vivas) == 1:
            vencedoras = [vivas[0]["iid"]]
        else:
            forcas = {}
            for iid in elegiveis:
                j = _por_iid(estado, iid)
                forcas[iid] = avaliar(
                    list(j["cartas"]) + list(estado["comunitarias"]))
            melhor = max(forcas.values())
            vencedoras = [iid for iid, f in forcas.items()
                          if f == melhor]
        base, resto = divmod(pote["valor"], len(vencedoras))
        for iid in vencedoras:
            ganhos[iid] += base
        for j in ordem_impar:
            if resto <= 0:
                break
            if j["iid"] in vencedoras:
                ganhos[j["iid"]] += 1
                resto -= 1
        detalhes.append({
            "valor": pote["valor"],
            "vencedoras": vencedoras,
            "maos": ({iid: nome_mao(avaliar(
                list(_por_iid(estado, iid)["cartas"])
                + list(estado["comunitarias"])))
                for iid in elegiveis} if forcar_showdown else {}),
        })
    estado["ganhos"] = ganhos
    estado["liquido"] = {
        j["iid"]: ganhos[j["iid"]] - j["apostado_total"]
        for j in estado["jogadoras"]}
    estado["potes_detalhe"] = detalhes
    estado["reveladas"] = (
        {j["iid"]: list(j["cartas"]) for j in vivas}
        if forcar_showdown else {})
    estado["vez"] = None
    estado["rua"] = "fim"
    estado["encerrada"] = True


_RUAS = ("preflop", "flop", "turn", "river")


def _avancar_rua(estado: dict) -> None:
    idx = _RUAS.index(estado["rua"])
    proxima = _RUAS[idx + 1]
    estado["rua"] = proxima
    if proxima == "flop":
        for _ in range(3):
            estado["comunitarias"].append(estado["baralho"].pop(0))
    else:
        estado["comunitarias"].append(estado["baralho"].pop(0))
    for j in estado["jogadoras"]:
        j["apostado_rua"] = 0
        j["agiu"] = False
    estado["aposta_atual"] = 0
    estado["min_raise"] = estado["bb"]


def _progresso(estado: dict, ancora_assento: int) -> None:
    """Roda a máquina até precisar de uma decisão (vez de
    alguém) ou a mão acabar: fecha ruas completas, distribui o
    restante quando todas estão all-in e assenta no fim."""
    while not estado["encerrada"]:
        vivas = _vivas(estado)
        if len(vivas) <= 1:
            _assentar(estado)
            return
        acionaveis = _acionaveis(estado)
        rua_completa = all(
            not _precisa_agir(estado, j) for j in acionaveis)
        if not acionaveis or rua_completa:
            if estado["rua"] == "river":
                _assentar(estado)
                return
            _avancar_rua(estado)
            ancora_assento = estado["botao"]
            continue
        proxima = _proxima_a_agir(estado, ancora_assento)
        if proxima is None:  # defensivo: ninguém precisa agir
            if estado["rua"] == "river":
                _assentar(estado)
                return
            _avancar_rua(estado)
            ancora_assento = estado["botao"]
            continue
        estado["vez"] = proxima["iid"]
        return


def nova_mao(jogadoras: list[dict], botao_assento: int,
             sb: int, bb: int, baralho: list[str]) -> dict:
    """Abre uma mão. `jogadoras`: [{iid, assento, stack}] — só
    quem entra na mão (stack > 0). `baralho`: a ordem completa
    das 52 cartas (a primeira é a próxima a sair)."""
    if len(jogadoras) < 2:
        raise ErroPoker("jogadoras_insuficientes")
    if len(baralho) != 52 or len(set(baralho)) != 52:
        raise ErroPoker("baralho_invalido")
    ordenadas = sorted(jogadoras, key=lambda j: j["assento"])
    estado: dict = {
        "sb": int(sb),
        "bb": int(bb),
        "botao": int(botao_assento),
        "jogadoras": [{
            "iid": str(j["iid"]),
            "assento": int(j["assento"]),
            "stack": int(j["stack"]),
            "cartas": [],
            "apostado_rua": 0,
            "apostado_total": 0,
            "foldou": False,
            "allin": False,
            "agiu": False,
        } for j in ordenadas],
        "rua": "preflop",
        "comunitarias": [],
        "baralho": list(baralho),
        "aposta_atual": 0,
        "min_raise": int(bb),
        "vez": None,
        "historico": [],
        "encerrada": False,
        "ganhos": {},
        "liquido": {},
        "potes_detalhe": [],
        "reveladas": {},
    }
    por_assento = {j["assento"]: j for j in estado["jogadoras"]}
    assentos = [j["assento"] for j in estado["jogadoras"]]

    def seguinte(assento: int) -> int:
        idx = assentos.index(assento)
        return assentos[(idx + 1) % len(assentos)]

    # Distribuição: uma por vez a partir do small blind, 2 voltas.
    if len(assentos) == 2:
        assento_sb = botao_assento
    else:
        assento_sb = seguinte(botao_assento)
    ordem: list[int] = []
    atual = assento_sb
    for _ in range(len(assentos)):
        ordem.append(atual)
        atual = seguinte(atual)
    for _ in range(2):
        for assento in ordem:
            por_assento[assento]["cartas"].append(
                estado["baralho"].pop(0))
    # Blinds.
    if len(assentos) == 2:
        assento_bb = seguinte(botao_assento)
    else:
        assento_bb = seguinte(assento_sb)
    _pagar(por_assento[assento_sb], sb, estado)
    _registrar(estado, por_assento[assento_sb], "small_blind")
    _pagar(por_assento[assento_bb], bb, estado)
    _registrar(estado, por_assento[assento_bb], "big_blind")
    estado["aposta_atual"] = max(
        j["apostado_rua"] for j in estado["jogadoras"])
    # A âncora da busca da vez é o assento do big blind: a
    # busca anda a partir dele (exclusive) e encontra a
    # primeira a agir — no heads-up ela dá a volta e cai no
    # botão; com 3+, cai em quem está depois do big blind.
    _progresso(estado, assento_bb)
    return estado


def agir(estado: dict, iid: str, acao: str,
         valor: int | None = None,
         automatico: bool = False) -> dict:
    """Uma ação da jogadora da vez. `valor`, no raise, é o total
    da rua pra onde ela sobe (raise-to)."""
    if estado["encerrada"]:
        raise ErroPoker("estado_invalido")
    if estado["vez"] != iid:
        raise ErroPoker("nao_e_sua_vez")
    j = _por_iid(estado, iid)
    if j["foldou"] or j["allin"]:
        raise ErroPoker("estado_invalido")
    if acao == "fold":
        j["foldou"] = True
        j["agiu"] = True
        _registrar(estado, j, "fold", automatico)
    elif acao == "check":
        if j["apostado_rua"] != estado["aposta_atual"]:
            raise ErroPoker("check_indisponivel")
        j["agiu"] = True
        _registrar(estado, j, "check", automatico)
    elif acao == "call":
        falta = estado["aposta_atual"] - j["apostado_rua"]
        if falta <= 0:
            raise ErroPoker("acao_invalida")
        _pagar(j, falta, estado)
        j["agiu"] = True
        _registrar(estado, j, "call", automatico)
    elif acao == "allin":
        alvo = j["apostado_rua"] + j["stack"]
        if alvo <= estado["aposta_atual"]:
            _pagar(j, j["stack"], estado)
            j["agiu"] = True
        else:
            _subiu(estado, j, alvo)
        _registrar(estado, j, "allin", automatico)
    elif acao == "raise":
        if j["agiu"]:
            raise ErroPoker("subida_bloqueada")
        if isinstance(valor, bool) or not isinstance(valor, int):
            raise ErroPoker("valor_invalido")
        teto = j["apostado_rua"] + j["stack"]
        if valor <= estado["aposta_atual"] or valor > teto:
            raise ErroPoker("valor_invalido")
        incremento = valor - estado["aposta_atual"]
        if incremento < estado["min_raise"] and valor != teto:
            raise ErroPoker("subida_insuficiente")
        _subiu(estado, j, valor)
        _registrar(estado, j, "raise", automatico)
    else:
        raise ErroPoker("acao_invalida")
    ancora = j["assento"]
    estado["vez"] = None
    _progresso(estado, ancora)
    return estado
