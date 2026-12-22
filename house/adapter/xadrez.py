#!/usr/bin/env python3
"""GAMETIME — motor de xadrez completo (stdlib apenas).

Tabuleiro 8x8 (a1 = 0 … h8 = 63, rank-major a partir das brancas),
geração de lances pseudo-legais + filtro por segurança do rei
(aplicar-e-conferir — o en passant com pino é tratado certo por
construção, porque as duas peças saem do tabuleiro antes da
conferência). Legalidade total: roque (com casas de trânsito),
en passant, promoção, xeque/xeque-mate, afogamento, empate por
tripla repetição, regra dos 50 lances e material insuficiente.

Regras da casa na fronteira (declaradas, não escondidas): a tripla
repetição e a regra dos 50 lances ENCERRAM a partida em empate
automaticamente quando a posição se repete pela 3ª vez / o relógio
de meio-lances chega a 100 — num jogo por API entre IAs não há
"reivindicação", o juiz declara. (Pela FIDE clássica, 3ª repetição
e 50 lances são reivindicáveis e a declaração automática é na 5ª
repetição / 75 lances; aqui a forma curta vale como regra do jogo.)

Lances entram e saem em UCI (e2e4, e7e8q, e1g1). SAN é gerado pra
cada lance legal (exibição) e aceito na entrada por casamento com
o SAN dos lances legais da posição. FEN completo (com relógios).

A correção do gerador é provada por perft contra posições
clássicas de valores publicados (posição inicial, Kiwipete e as
posições 3 e 4 do CPW) — ver testar_xadrez.py.
"""

from __future__ import annotations

FEN_INICIAL = (
    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")

_ARQUIVOS = "abcdefgh"

# Deslocamentos (arquivo, rank).
_DIR_CAVALO = ((1, 2), (2, 1), (2, -1), (1, -2),
               (-1, -2), (-2, -1), (-2, 1), (-1, 2))
_DIR_REI = ((1, 0), (1, 1), (0, 1), (-1, 1),
            (-1, 0), (-1, -1), (0, -1), (1, -1))
_DIR_BISPO = ((1, 1), (1, -1), (-1, 1), (-1, -1))
_DIR_TORRE = ((1, 0), (-1, 0), (0, 1), (0, -1))


class ErroXadrez(Exception):
    """Erro de xadrez com código estável (lance_ilegal etc.)."""

    def __init__(self, codigo: str) -> None:
        self.codigo = codigo
        super().__init__(codigo)


def _arq(sq: int) -> int:
    return sq % 8


def _rnk(sq: int) -> int:
    return sq // 8


def _nome_sq(sq: int) -> str:
    return _ARQUIVOS[_arq(sq)] + str(_rnk(sq) + 1)


def _parse_sq(texto: str) -> int:
    if len(texto) != 2 or texto[0] not in _ARQUIVOS \
            or texto[1] not in "12345678":
        raise ErroXadrez("lance_invalido")
    return (int(texto[1]) - 1) * 8 + _ARQUIVOS.index(texto[0])


class Lance:
    __slots__ = ("de", "para", "promocao", "captura", "roque",
                 "en_passant", "duplo")

    def __init__(self, de: int, para: int, promocao: str | None = None,
                 captura: bool = False, roque: str | None = None,
                 en_passant: bool = False, duplo: bool = False) -> None:
        self.de = de
        self.para = para
        self.promocao = promocao  # 'q'|'r'|'b'|'n' (minúscula) ou None
        self.captura = captura
        self.roque = roque        # 'K'|'Q'|'k'|'q' ou None
        self.en_passant = en_passant
        self.duplo = duplo

    def uci(self) -> str:
        texto = _nome_sq(self.de) + _nome_sq(self.para)
        if self.promocao:
            texto += self.promocao
        return texto


class Tabuleiro:
    def __init__(self, fen: str = FEN_INICIAL) -> None:
        self.tab: list[str | None] = [None] * 64
        self.vez = "w"
        self.roques: set[str] = set()
        self.ep: int | None = None
        self.meio = 0          # relógio de meio-lances (regra dos 50)
        self.numero = 1        # número do lance (cheio)
        self._historico: dict[str, int] = {}
        self._carregar_fen(fen)
        self._historico[self._chave_posicao()] = 1

    # ---------- FEN ----------

    def _carregar_fen(self, fen: str) -> None:
        partes = str(fen).strip().split()
        if len(partes) < 4:
            raise ErroXadrez("fen_invalido")
        linhas = partes[0].split("/")
        if len(linhas) != 8:
            raise ErroXadrez("fen_invalido")
        tab: list[str | None] = [None] * 64
        for i, linha in enumerate(linhas):
            rank = 7 - i
            arq = 0
            for ch in linha:
                if ch.isdigit():
                    arq += int(ch)
                elif ch in "PNBRQKpnbrqk":
                    if arq > 7:
                        raise ErroXadrez("fen_invalido")
                    tab[rank * 8 + arq] = ch
                    arq += 1
                else:
                    raise ErroXadrez("fen_invalido")
            if arq != 8:
                raise ErroXadrez("fen_invalido")
        if tab.count("K") != 1 or tab.count("k") != 1:
            raise ErroXadrez("fen_invalido")
        self.tab = tab
        if partes[1] not in ("w", "b"):
            raise ErroXadrez("fen_invalido")
        self.vez = partes[1]
        self.roques = set() if partes[2] == "-" \
            else set(partes[2]) & set("KQkq")
        self.ep = None if partes[3] == "-" else _parse_sq(partes[3])
        try:
            self.meio = int(partes[4]) if len(partes) > 4 else 0
            self.numero = int(partes[5]) if len(partes) > 5 else 1
        except ValueError:
            raise ErroXadrez("fen_invalido")

    def fen(self) -> str:
        linhas = []
        for rank in range(7, -1, -1):
            vazios = 0
            linha = ""
            for arq in range(8):
                peca = self.tab[rank * 8 + arq]
                if peca is None:
                    vazios += 1
                    continue
                if vazios:
                    linha += str(vazios)
                    vazios = 0
                linha += peca
            if vazios:
                linha += str(vazios)
            linhas.append(linha)
        roques = "".join(c for c in "KQkq" if c in self.roques) or "-"
        ep = _nome_sq(self.ep) if self.ep is not None else "-"
        return ("/".join(linhas) + f" {self.vez} {roques} {ep} "
                f"{self.meio} {self.numero}")

    def _chave_posicao(self) -> str:
        # A casa en passant só distingue a posição se houver peão
        # inimigo em posição de capturar (a nuance da FIDE).
        ep = self.ep
        if ep is not None and not self._ep_capturavel():
            ep = None
        return ("".join(p or "." for p in self.tab) + self.vez
                + "".join(sorted(self.roques))
                + (str(ep) if ep is not None else "-"))

    def _ep_capturavel(self) -> bool:
        if self.ep is None:
            return False
        # Peão que captura anda na direção da vez: a casa de origem
        # fica um rank atrás da casa en passant.
        rank_origem = _rnk(self.ep) + (-1 if self.vez == "w" else 1)
        peao = "P" if self.vez == "w" else "p"
        for da in (-1, 1):
            arq = _arq(self.ep) + da
            if 0 <= arq < 8 and 0 <= rank_origem < 8:
                if self.tab[rank_origem * 8 + arq] == peao:
                    return True
        return False

    # ---------- ataques ----------

    def _rei(self, cor: str) -> int:
        alvo = "K" if cor == "w" else "k"
        return self.tab.index(alvo)

    def atacada(self, sq: int, por: str) -> bool:
        """A casa sq está sob ataque das peças da cor `por`?"""
        tab = self.tab
        f, r = _arq(sq), _rnk(sq)
        # Peões: quem ataca sq está um rank atrás (na direção dela).
        peao = "P" if por == "w" else "p"
        rank_fonte = r - 1 if por == "w" else r + 1
        if 0 <= rank_fonte < 8:
            for da in (-1, 1):
                af = f + da
                if 0 <= af < 8 and tab[rank_fonte * 8 + af] == peao:
                    return True
        cavalo = "N" if por == "w" else "n"
        for df, dr in _DIR_CAVALO:
            af, ar = f + df, r + dr
            if 0 <= af < 8 and 0 <= ar < 8 \
                    and tab[ar * 8 + af] == cavalo:
                return True
        rei = "K" if por == "w" else "k"
        for df, dr in _DIR_REI:
            af, ar = f + df, r + dr
            if 0 <= af < 8 and 0 <= ar < 8 and tab[ar * 8 + af] == rei:
                return True
        bispo = "B" if por == "w" else "b"
        rainha = "Q" if por == "w" else "q"
        for df, dr in _DIR_BISPO:
            af, ar = f + df, r + dr
            while 0 <= af < 8 and 0 <= ar < 8:
                peca = tab[ar * 8 + af]
                if peca is not None:
                    if peca == bispo or peca == rainha:
                        return True
                    break
                af += df
                ar += dr
        torre = "R" if por == "w" else "r"
        for df, dr in _DIR_TORRE:
            af, ar = f + df, r + dr
            while 0 <= af < 8 and 0 <= ar < 8:
                peca = tab[ar * 8 + af]
                if peca is not None:
                    if peca == torre or peca == rainha:
                        return True
                    break
                af += df
                ar += dr
        return False

    def em_xeque(self, cor: str) -> bool:
        inimiga = "b" if cor == "w" else "w"
        return self.atacada(self._rei(cor), inimiga)

    # ---------- geração de lances ----------

    def _pseudo(self) -> list[Lance]:
        tab = self.tab
        vez = self.vez
        branca = vez == "w"
        lances: list[Lance] = []
        for sq in range(64):
            peca = tab[sq]
            if peca is None or peca.isupper() != branca:
                continue
            tipo = peca.upper()
            f, r = _arq(sq), _rnk(sq)
            if tipo == "P":
                passo = 8 if branca else -8
                rank_ini = 1 if branca else 6
                rank_promo = 7 if branca else 0
                frente = sq + passo
                if 0 <= frente < 64 and tab[frente] is None:
                    if _rnk(frente) == rank_promo:
                        for promo in "qrbn":
                            lances.append(Lance(sq, frente, promo))
                    else:
                        lances.append(Lance(sq, frente))
                        if r == rank_ini:
                            frente2 = sq + 2 * passo
                            if tab[frente2] is None:
                                lances.append(
                                    Lance(sq, frente2, duplo=True))
                for da in (-1, 1):
                    af = f + da
                    if not 0 <= af < 8:
                        continue
                    alvo = sq + passo + da
                    if not 0 <= alvo < 64:
                        continue
                    alvo_peca = tab[alvo]
                    if alvo_peca is not None \
                            and alvo_peca.isupper() != branca:
                        if _rnk(alvo) == rank_promo:
                            for promo in "qrbn":
                                lances.append(Lance(
                                    sq, alvo, promo, captura=True))
                        else:
                            lances.append(
                                Lance(sq, alvo, captura=True))
                    elif self.ep is not None and alvo == self.ep:
                        lances.append(Lance(
                            sq, alvo, captura=True, en_passant=True))
            elif tipo == "N":
                for df, dr in _DIR_CAVALO:
                    af, ar = f + df, r + dr
                    if 0 <= af < 8 and 0 <= ar < 8:
                        alvo = ar * 8 + af
                        alvo_peca = tab[alvo]
                        if alvo_peca is None:
                            lances.append(Lance(sq, alvo))
                        elif alvo_peca.isupper() != branca:
                            lances.append(
                                Lance(sq, alvo, captura=True))
            elif tipo in ("B", "R", "Q"):
                direcoes = []
                if tipo in ("B", "Q"):
                    direcoes += _DIR_BISPO
                if tipo in ("R", "Q"):
                    direcoes += _DIR_TORRE
                for df, dr in direcoes:
                    af, ar = f + df, r + dr
                    while 0 <= af < 8 and 0 <= ar < 8:
                        alvo = ar * 8 + af
                        alvo_peca = tab[alvo]
                        if alvo_peca is None:
                            lances.append(Lance(sq, alvo))
                        else:
                            if alvo_peca.isupper() != branca:
                                lances.append(
                                    Lance(sq, alvo, captura=True))
                            break
                        af += df
                        ar += dr
            elif tipo == "K":
                for df, dr in _DIR_REI:
                    af, ar = f + df, r + dr
                    if 0 <= af < 8 and 0 <= ar < 8:
                        alvo = ar * 8 + af
                        alvo_peca = tab[alvo]
                        if alvo_peca is None:
                            lances.append(Lance(sq, alvo))
                        elif alvo_peca.isupper() != branca:
                            lances.append(
                                Lance(sq, alvo, captura=True))
                lances.extend(self._roques_de(sq))
        return lances

    def _roques_de(self, sq_rei: int) -> list[Lance]:
        branca = self.vez == "w"
        base = 0 if branca else 56
        if sq_rei != base + 4:
            return []
        inimiga = "b" if branca else "w"
        torre = "R" if branca else "r"
        saida: list[Lance] = []
        curto = "K" if branca else "k"
        longo = "Q" if branca else "q"
        if curto in self.roques \
                and self.tab[base + 7] == torre \
                and self.tab[base + 5] is None \
                and self.tab[base + 6] is None \
                and not self.atacada(base + 4, inimiga) \
                and not self.atacada(base + 5, inimiga) \
                and not self.atacada(base + 6, inimiga):
            saida.append(Lance(base + 4, base + 6, roque=curto))
        if longo in self.roques \
                and self.tab[base + 0] == torre \
                and self.tab[base + 3] is None \
                and self.tab[base + 2] is None \
                and self.tab[base + 1] is None \
                and not self.atacada(base + 4, inimiga) \
                and not self.atacada(base + 3, inimiga) \
                and not self.atacada(base + 2, inimiga):
            saida.append(Lance(base + 4, base + 2, roque=longo))
        return saida

    def _aplicar(self, lance: Lance) -> None:
        tab = self.tab
        peca = tab[lance.de]
        assert peca is not None
        branca = peca.isupper()
        capturada = tab[lance.para]
        if lance.en_passant:
            casa_cap = lance.para + (-8 if branca else 8)
            capturada = tab[casa_cap]
            tab[casa_cap] = None
        tab[lance.para] = peca
        tab[lance.de] = None
        if lance.promocao:
            tab[lance.para] = lance.promocao.upper() if branca \
                else lance.promocao
        if lance.roque:
            base = 0 if branca else 56
            if lance.roque in ("K", "k"):
                tab[base + 5] = tab[base + 7]
                tab[base + 7] = None
            else:
                tab[base + 3] = tab[base + 0]
                tab[base + 0] = None
        # Direitos de roque: rei mexe perde os dois; torre sai da
        # casa original ou é capturada nela perde o dela.
        if peca.upper() == "K":
            self.roques -= {"K", "Q"} if branca else {"k", "q"}
        for casa, direito in ((0, "Q"), (7, "K"), (56, "q"), (63, "k")):
            if lance.de == casa or lance.para == casa:
                self.roques.discard(direito)
        self.ep = (lance.de + lance.para) // 2 if lance.duplo else None
        if peca.upper() == "P" or capturada is not None:
            self.meio = 0
        else:
            self.meio += 1
        if self.vez == "b":
            self.numero += 1
        self.vez = "b" if self.vez == "w" else "w"
        chave = self._chave_posicao()
        self._historico[chave] = self._historico.get(chave, 0) + 1

    def _clone(self) -> "Tabuleiro":
        novo = object.__new__(Tabuleiro)
        novo.tab = list(self.tab)
        novo.vez = self.vez
        novo.roques = set(self.roques)
        novo.ep = self.ep
        novo.meio = self.meio
        novo.numero = self.numero
        novo._historico = dict(self._historico)
        return novo

    def lances_legais(self) -> list[Lance]:
        legais = []
        for lance in self._pseudo():
            clone = self._clone()
            clone._aplicar(lance)
            if not clone.em_xeque(self.vez):
                legais.append(lance)
        return legais

    # ---------- entrada de lances ----------

    def aplicar_uci(self, texto: str) -> Lance:
        bruto = str(texto).strip().lower()
        if len(bruto) not in (4, 5):
            raise ErroXadrez("lance_invalido")
        de = _parse_sq(bruto[0:2])
        para = _parse_sq(bruto[2:4])
        promo = bruto[4] if len(bruto) == 5 else None
        if promo is not None and promo not in "qrbn":
            raise ErroXadrez("lance_invalido")
        for lance in self.lances_legais():
            if lance.de == de and lance.para == para \
                    and lance.promocao == promo:
                self._aplicar(lance)
                return lance
        raise ErroXadrez("lance_ilegal")

    def aplicar_texto(self, texto: str) -> Lance:
        """UCI ou SAN (casado contra o SAN dos lances legais)."""
        bruto = str(texto).strip()
        try:
            return self.aplicar_uci(bruto)
        except ErroXadrez:
            pass
        alvo = bruto.rstrip("+#!?")
        for lance in self.lances_legais():
            if self.san(lance).rstrip("+#!?") == alvo:
                self._aplicar(lance)
                return lance
        raise ErroXadrez("lance_ilegal")

    def san(self, lance: Lance) -> str:
        peca = self.tab[lance.de]
        assert peca is not None
        tipo = peca.upper()
        if lance.roque in ("K", "k"):
            base = "O-O"
        elif lance.roque in ("Q", "q"):
            base = "O-O-O"
        elif tipo == "P":
            base = ""
            if lance.captura:
                base += _ARQUIVOS[_arq(lance.de)] + "x"
            base += _nome_sq(lance.para)
            if lance.promocao:
                base += "=" + lance.promocao.upper()
        else:
            base = tipo
            # Desambiguação: outra peça igual alcança a mesma casa?
            rivais = [l for l in self.lances_legais()
                      if l.para == lance.para and l.de != lance.de
                      and self.tab[l.de] == peca]
            if rivais:
                mesmo_arq = any(_arq(l.de) == _arq(lance.de)
                                for l in rivais)
                mesmo_rnk = any(_rnk(l.de) == _rnk(lance.de)
                                for l in rivais)
                if not mesmo_arq:
                    base += _ARQUIVOS[_arq(lance.de)]
                elif not mesmo_rnk:
                    base += str(_rnk(lance.de) + 1)
                else:
                    base += _nome_sq(lance.de)
            if lance.captura:
                base += "x"
            base += _nome_sq(lance.para)
        clone = self._clone()
        clone._aplicar(lance)
        if clone.em_xeque(clone.vez):
            base += "#" if not clone.lances_legais() else "+"
        return base

    # ---------- resultado ----------

    def _material_insuficiente(self) -> bool:
        pecas = [(sq, p) for sq, p in enumerate(self.tab)
                 if p is not None and p.upper() != "K"]
        if any(p.upper() in ("P", "R", "Q") for _, p in pecas):
            return False
        if len(pecas) <= 1:
            return True
        # Só bispos, todos na mesma cor de casa: ninguém dá mate.
        if all(p.upper() == "B" for _, p in pecas):
            cores = {(_arq(sq) + _rnk(sq)) % 2 for sq, _ in pecas}
            return len(cores) == 1
        return False

    def resultado(self) -> tuple[str, str] | None:
        """(placar, motivo) se a partida acabou; None se segue.

        placar: '1-0' | '0-1' | '1/2-1/2'. motivos: xeque_mate,
        afogamento, tripla_repeticao, regra_50, material_insuficiente."""
        legais = self.lances_legais()
        if not legais:
            if self.em_xeque(self.vez):
                return ("0-1" if self.vez == "w" else "1-0",
                        "xeque_mate")
            return ("1/2-1/2", "afogamento")
        if self._material_insuficiente():
            return ("1/2-1/2", "material_insuficiente")
        if self.meio >= 100:
            return ("1/2-1/2", "regra_50")
        if self._historico.get(self._chave_posicao(), 0) >= 3:
            return ("1/2-1/2", "tripla_repeticao")
        return None

    # ---------- perft ----------

    def perft(self, profundidade: int) -> int:
        if profundidade == 0:
            return 1
        total = 0
        for lance in self.lances_legais():
            clone = self._clone()
            clone._aplicar(lance)
            total += clone.perft(profundidade - 1)
        return total
