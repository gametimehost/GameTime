import math
import random
import re
from typing import Any


def _peso_bruto(x: float) -> float:
    return round(max(1.0, min(10.0, x)), 1)


class FabricaNovosTipos:
    def __init__(self, seed: int) -> None:
        self.seed = seed
        self.rng = random.Random(seed + 104729)

    def gerar_play(self, tipo_no: str, nivel: int, **params: Any) -> dict[str, Any]:
        geradores = {
            "PRIME_COUNT": self._prime_count,
            "MULTIPLES_SUM": self._multiples_sum,
            "FIBONACCI_TERM": self._fibonacci_term,
            "COLLATZ_STEPS": self._collatz_steps,
            "MODULAR_POWER": self._modular_power,
            "DIGIT_SUM": self._digit_sum,
            "GCD_LCM_CHAIN": self._gcd_lcm_chain,
            "MEDIAN_MODE": self._median_mode,
            "BASE_CONVERSION": self._base_conversion,
            "FACTORIAL_TRAILING_ZEROS": self._factorial_trailing_zeros,
            "DIVISOR_COUNT": self._divisor_count,
            "SEQUENCE_ALIGN": self._sequence_align,
            "TSP_ROUTE": self._tsp_route,
            "LATTICE_FOLD": self._lattice_fold,
            "MIRROR_STRING": self._mirror_string,
        }
        fn = geradores.get(tipo_no)
        if fn is None:
            raise ValueError(f"tipo desconhecido: {tipo_no}")
        return fn(nivel, **params)

    def _play(self, tipo: str, nivel: int, enunciado: str, payload: dict,
              formato: dict, gabarito: dict, peso: float) -> dict[str, Any]:
        peso = _peso_bruto(peso)
        return {
            "tipo": tipo,
            "nivel": nivel,
            "problema_milenio": None,
            "enunciado": enunciado,
            "payload": payload,
            "formato_resposta": formato,
            "gabarito_interno": gabarito,
            "peso_dificuldade": peso,
            "xp_base": 100 + int(40 * peso),
        }

    def _prime_count(self, nivel: int, **p: Any) -> dict[str, Any]:
        teto = p.get("teto", 10 ** (2 + nivel))
        largura = p.get("largura", self.rng.randint(40 * nivel, 400 * nivel))
        a = self.rng.randint(2, max(3, teto - largura))
        b = a + largura
        crivo = bytearray(b"\x01") * (b + 1)
        crivo[0:2] = b"\x00\x00"
        for i in range(2, int(b ** 0.5) + 1):
            if crivo[i]:
                crivo[i * i::i] = b"\x00" * len(crivo[i * i::i])
        total = sum(crivo[a:b + 1])
        if total == 0:
            a, b, total = 2, 29, 10
        peso = 0.8 * math.log10(b) + 0.7 * math.log10(max(largura, 10)) - 1.0
        return self._play(
            "PRIME_COUNT", nivel,
            f"[LEVEL {nivel} | PRIME_COUNT] How many prime numbers lie in the "
            f"closed interval [{a}, {b}] (both endpoints included)? "
            f"Return the exact count.",
            {"inicio": a, "fim": b},
            {"valor": 123},
            {"resposta": total, "inicio": a, "fim": b},
            peso,
        )

    def _multiples_sum(self, nivel: int, **p: Any) -> dict[str, Any]:
        n = p.get("n", self.rng.randint(10 ** (2 + nivel), 10 ** (3 + nivel)))
        k1 = p.get("k1", self.rng.choice([3, 4, 5, 6, 7]))
        k2 = p.get("k2", self.rng.choice([x for x in [3, 5, 7, 9, 11] if x != k1]))

        def soma(k: int) -> int:
            m = (n - 1) // k
            return k * m * (m + 1) // 2

        total = soma(k1) + soma(k2) - soma(k1 * k2 // math.gcd(k1, k2))
        peso = 0.9 * math.log10(n) - 0.5
        return self._play(
            "MULTIPLES_SUM", nivel,
            f"[LEVEL {nivel} | MULTIPLES_SUM] Find the sum of all natural "
            f"numbers below {n} that are multiples of {k1} or {k2}. "
            f"Return the exact integer.",
            {"limite": n, "k1": k1, "k2": k2},
            {"valor": 123},
            {"resposta": total, "limite": n, "k1": k1, "k2": k2},
            peso,
        )

    def _fibonacci_term(self, nivel: int, **p: Any) -> dict[str, Any]:
        n = p.get("n", self.rng.randint(10 * nivel, 40 * nivel))

        def fib(k: int) -> int:
            a, b = 0, 1
            for bit in bin(k)[2:]:
                c = a * ((b * 2) - a)
                d = a * a + b * b
                if bit == "0":
                    a, b = c, d
                else:
                    a, b = d, c + d
            return a

        valor = fib(n)
        peso = n / 25.0
        return self._play(
            "FIBONACCI_TERM", nivel,
            f"[LEVEL {nivel} | FIBONACCI_TERM] The Fibonacci sequence is "
            f"defined by F(0)=0, F(1)=1, F(n)=F(n-1)+F(n-2). "
            f"Return the exact value of F({n}).",
            {"n": n},
            {"valor": 123},
            {"resposta": valor, "n": n},
            peso,
        )

    def _collatz_steps(self, nivel: int, **p: Any) -> dict[str, Any]:
        n = p.get("n", self.rng.randint(10 ** nivel, 10 ** (nivel + 2)))
        x, passos = n, 0
        while x != 1:
            x = x // 2 if x % 2 == 0 else 3 * x + 1
            passos += 1
        peso = math.log2(n) / 2.0
        return self._play(
            "COLLATZ_STEPS", nivel,
            f"[LEVEL {nivel} | COLLATZ_STEPS] The Collatz map sends an even "
            f"number x to x/2 and an odd number x to 3x+1. Starting from "
            f"{n}, how many steps are needed to reach 1 for the first time? "
            f"Return the exact number of steps.",
            {"n": n},
            {"valor": 123},
            {"resposta": passos, "n": n},
            peso,
        )

    def _modular_power(self, nivel: int, **p: Any) -> dict[str, Any]:
        base = p.get("base", self.rng.randint(2, 10 ** (nivel + 2)))
        expoente = p.get("expoente", self.rng.randint(10 ** (nivel + 1), 10 ** (nivel + 3)))
        modulo = p.get("modulo", self.rng.randint(10 ** (nivel + 1), 10 ** (nivel + 3)))
        r = 1 % modulo
        bcur = base % modulo
        e = expoente
        while e > 0:
            if e & 1:
                r = (r * bcur) % modulo
            bcur = (bcur * bcur) % modulo
            e >>= 1
        peso = 0.6 * math.log10(expoente) + 0.4 * math.log10(modulo)
        return self._play(
            "MODULAR_POWER", nivel,
            f"[LEVEL {nivel} | MODULAR_POWER] Compute ({base}^{expoente}) "
            f"mod {modulo}. Return the exact remainder, an integer in "
            f"[0, {modulo - 1}].",
            {"base": base, "expoente": expoente, "modulo": modulo},
            {"valor": 123},
            {"resposta": r, "base": base, "expoente": expoente, "modulo": modulo},
            peso,
        )

    def _digit_sum(self, nivel: int, **p: Any) -> dict[str, Any]:
        n = p.get("n", self.rng.randint(20 * nivel, 120 * nivel))
        total = sum(int(d) for d in str(2 ** n))
        peso = n / 120.0
        return self._play(
            "DIGIT_SUM", nivel,
            f"[LEVEL {nivel} | DIGIT_SUM] Compute 2^{n} and add up all of "
            f"its decimal digits. Return the exact digit sum.",
            {"expoente": n},
            {"valor": 123},
            {"resposta": total, "expoente": n},
            peso,
        )

    def _gcd_lcm_chain(self, nivel: int, **p: Any) -> dict[str, Any]:
        operacao = p.get("operacao", self.rng.choice(["GCD", "LCM"]))
        if operacao == "GCD":
            qtd = p.get("qtd", min(8, 2 + nivel))
            numeros = [self.rng.randint(12, 10 ** (nivel + 2)) for _ in range(qtd)]
            g = 0
            for x in numeros:
                g = math.gcd(g, x)
            valor = g
            txt_op = "greatest common divisor (gcd) of the numbers"
        else:
            qtd = p.get("qtd", min(6, 2 + nivel))
            for _ in range(60):
                numeros = [self.rng.randint(2, 30) for _ in range(qtd)]
                l = 1
                for x in numeros:
                    l = l * x // math.gcd(l, x)
                if l <= 10 ** 18:
                    break
            valor = l
            txt_op = "least common multiple (lcm) of the numbers"
        peso = 0.5 * qtd + 0.3 * math.log10(max(numeros))
        return self._play(
            "GCD_LCM_CHAIN", nivel,
            f"[LEVEL {nivel} | GCD_LCM_CHAIN] Compute the {txt_op} "
            f"{numeros}. Return the exact integer.",
            {"numeros": numeros, "operacao": operacao},
            {"valor": 123},
            {"resposta": valor, "numeros": numeros, "operacao": operacao},
            peso,
        )

    def _median_mode(self, nivel: int, **p: Any) -> dict[str, Any]:
        operacao = p.get("operacao", self.rng.choice(["MEDIAN", "MODE"]))
        qtd = p.get("qtd", 2 * min(12, 3 + 2 * nivel) + 1)
        if operacao == "MEDIAN":
            numeros = [self.rng.randint(-99, 999) for _ in range(qtd)]
            valor = sorted(numeros)[qtd // 2]
            txt = (f"Find the median of the list {numeros} (the middle value "
                   f"after sorting). Return the exact integer.")
        else:
            for _ in range(80):
                numeros = [self.rng.randint(1, 20) for _ in range(qtd)]
                cont: dict[int, int] = {}
                for x in numeros:
                    cont[x] = cont.get(x, 0) + 1
                topo = max(cont.values())
                vencedores = [k for k, v in cont.items() if v == topo]
                if len(vencedores) == 1 and topo >= 2:
                    break
            valor = vencedores[0]
            txt = (f"Find the mode of the list {numeros} (the value that "
                   f"appears most often; it is unique). Return the exact integer.")
        peso = qtd / 6.0
        return self._play(
            "MEDIAN_MODE", nivel,
            f"[LEVEL {nivel} | MEDIAN_MODE] {txt}",
            {"numeros": numeros, "operacao": operacao},
            {"valor": 123},
            {"resposta": valor, "numeros": numeros, "operacao": operacao},
            peso,
        )

    def _base_conversion(self, nivel: int, **p: Any) -> dict[str, Any]:
        b_origem = p.get("base_origem", self.rng.choice([2, 8, 16]))
        b_destino = p.get("base_destino",
                           self.rng.choice([x for x in [2, 8, 10, 16] if x != b_origem]))
        n = p.get("n", self.rng.randint(2 ** (4 * nivel), 2 ** (4 * nivel + 8)))
        digitos = "0123456789ABCDEF"

        def conv(x: int, b: int) -> str:
            if x == 0:
                return "0"
            s = ""
            while x:
                s = digitos[x % b] + s
                x //= b
            return s

        origem_txt = conv(n, b_origem)
        destino_txt = conv(n, b_destino)
        peso = 0.8 * len(origem_txt)
        return self._play(
            "BASE_CONVERSION", nivel,
            f"[LEVEL {nivel} | BASE_CONVERSION] The string \"{origem_txt}\" "
            f"is the representation of an integer in base {b_origem}. "
            f"Rewrite the same integer in base {b_destino} (digits 0-9 then "
            f"uppercase A-F, no leading zeros, no prefix). Return the string.",
            {"representacao": origem_txt, "base_origem": b_origem,
             "base_destino": b_destino},
            {"valor": "<string>"},
            {"resposta": destino_txt, "n": n},
            peso,
        )

    def _factorial_trailing_zeros(self, nivel: int, **p: Any) -> dict[str, Any]:
        n = p.get("n", self.rng.randint(10 ** (nivel + 1), 10 ** (nivel + 2)))
        total, pot = 0, 5
        while pot <= n:
            total += n // pot
            pot *= 5
        peso = 0.8 * math.log10(n)
        return self._play(
            "FACTORIAL_TRAILING_ZEROS", nivel,
            f"[LEVEL {nivel} | FACTORIAL_TRAILING_ZEROS] How many trailing "
            f"zeros does {n}! (the factorial of {n}) have in decimal? "
            f"Return the exact count.",
            {"n": n},
            {"valor": 123},
            {"resposta": total, "n": n},
            peso,
        )

    def _divisor_count(self, nivel: int, **p: Any) -> dict[str, Any]:
        n = p.get("n", self.rng.randint(10 ** (nivel + 1), 10 ** (nivel + 3)))
        resto, total, d = n, 1, 2
        while d * d <= resto:
            exp = 0
            while resto % d == 0:
                resto //= d
                exp += 1
            if exp:
                total *= exp + 1
            d += 1 if d == 2 else 2
        if resto > 1:
            total *= 2
        peso = 0.7 * math.log10(n) + 0.5
        return self._play(
            "DIVISOR_COUNT", nivel,
            f"[LEVEL {nivel} | DIVISOR_COUNT] How many positive divisors "
            f"does {n} have (including 1 and {n} itself)? "
            f"Return the exact count.",
            {"n": n},
            {"valor": 123},
            {"resposta": total, "n": n},
            peso,
        )

    def _sequence_align(self, nivel: int, **p: Any) -> dict[str, Any]:
        k = p.get("n_sequencias")
        if k is None:
            k = 2 if nivel <= 1 else self.rng.choice([2, 3] if nivel == 2 else [3, 4])
        teto_len = {2: 12, 3: 8, 4: 6}[k]
        base_len = p.get("comprimento", teto_len)
        alfabeto = "ATCG"
        ancestral = "".join(self.rng.choice(alfabeto) for _ in range(base_len))
        seqs = []
        for _ in range(k):
            s = []
            for c in ancestral:
                r = self.rng.random()
                if r < 0.15:
                    continue
                if r < 0.30:
                    s.append(self.rng.choice(alfabeto))
                else:
                    s.append(c)
            while len(s) < 4:
                s.append(self.rng.choice(alfabeto))
            seqs.append("".join(s))
        g = p.get("penalidade_gap", self.rng.choice([1, 2]))
        otimo, exemplo = _alinhamento_otimo(seqs, g)
        modo = p.get("modo", "alinhamento")
        peso = 0.30 * sum(len(s) for s in seqs) + 0.8 * (k - 2) + 0.3 * nivel
        gab = {"resposta": otimo, "otimo": otimo, "exemplo_sol": exemplo,
               "modo": modo, "limiar": p.get("limiar")}
        if p.get("iterativo_tentativas"):
            gab["iterativo"] = {"max_tentativas": int(p["iterativo_tentativas"])}
        if modo == "escore":
            enunciado = (
                f"[LEVEL {nivel} | SEQUENCE_ALIGN] Consider the sequences "
                f"{seqs} over the alphabet A/T/C/G. A global alignment "
                f"inserts gap characters '-' into each sequence so all rows "
                f"have the same length. Score: in each column, +1 for every "
                f"pair of equal letters; each gap character costs {g}. "
                f"Return the maximum possible alignment score."
            )
            formato = {"valor": 123}
        else:
            enunciado = (
                f"[LEVEL {nivel} | SEQUENCE_ALIGN] Align the sequences "
                f"{seqs} over the alphabet A/T/C/G: insert gap characters "
                f"'-' into each sequence so all rows have the same length. "
                f"Score: in each column, +1 for every pair of equal letters; "
                f"each gap character costs {g}. Return an alignment (list of "
                f"the padded strings, in the same order) that reaches the "
                f"maximum possible score."
            )
            formato = {"alinhamento": "<list of strings>"}
        return self._play(
            "SEQUENCE_ALIGN", nivel, enunciado,
            {"sequencias": seqs, "penalidade_gap": g},
            formato, gab, peso,
        )

    def _tsp_route(self, nivel: int, **p: Any) -> dict[str, Any]:
        n = p.get("n_pontos", min(9, 6 + nivel))
        pontos = set()
        while len(pontos) < n:
            pontos.add((self.rng.randint(0, 99), self.rng.randint(0, 99)))
        pontos = sorted(pontos)
        dist = [[0] * n for _ in range(n)]
        for i in range(n):
            for j in range(n):
                dx = pontos[i][0] - pontos[j][0]
                dy = pontos[i][1] - pontos[j][1]
                dist[i][j] = int(round(math.hypot(dx, dy)))
        otimo, exemplo = _tsp_otimo(dist)
        peso = 2.0 * (n - 6) + 0.5 * nivel
        return self._play(
            "TSP_ROUTE", nivel,
            f"[LEVEL {nivel} | TSP_ROUTE] A courier starts at point 0, "
            f"must visit every point exactly once and return to point 0. "
            f"The distance matrix is in the Play data (row i, column j = "
            f"distance from point i to point j). Return the visiting order "
            f"as a list of the {n} point indices, starting with 0, whose "
            f"total circuit length is the minimum possible.",
            {"n_pontos": n, "distancias": dist},
            {"rota": "<list of integers>"},
            {"resposta": otimo, "otimo": otimo, "exemplo_sol": exemplo},
            peso,
        )

    def _lattice_fold(self, nivel: int, **p: Any) -> dict[str, Any]:
        comp = p.get("comprimento", 8 + nivel)
        otimo, exemplo = -1, None
        seq = ""
        for _ in range(12):
            seq = "".join("H" if self.rng.random() < 0.5 else "P"
                          for _ in range(comp))
            if seq.count("H") < 3:
                continue
            otimo, exemplo = _fold_otimo(seq)
            if otimo >= (1 if nivel < 2 else 2):
                break
        if exemplo is None:
            otimo, exemplo = _fold_otimo(seq)
        peso = 0.7 * (comp - 8) + 0.4 * nivel
        gab = {"resposta": otimo, "otimo": otimo, "exemplo_sol": exemplo,
               "limiar": p.get("limiar")}
        if p.get("iterativo_tentativas"):
            gab["iterativo"] = {"max_tentativas": int(p["iterativo_tentativas"])}
        return self._play(
            "LATTICE_FOLD", nivel,
            f"[LEVEL {nivel} | LATTICE_FOLD] A chain of residues "
            f"(H = hydrophobic, P = polar) must be placed on a 2D square "
            f"grid: the first residue goes to the origin and each next "
            f"residue goes to an orthogonally adjacent cell, never "
            f"revisiting a cell. The chain is {seq}. Give the walk as a "
            f"string of {comp - 1} directions (U/D/L/R). Score = number of "
            f"H-H contacts: pairs of H residues that are NOT consecutive "
            f"in the chain but end up in adjacent cells. Return a walk "
            f"that reaches the maximum possible score.",
            {"sequencia": seq},
            {"caminho": "<string of U/D/L/R>"},
            gab, peso,
        )

    def _mirror_string(self, nivel: int, **p: Any) -> dict[str, Any]:
        n = p.get("comprimento", 8 + 2 * nivel)
        if n % 2 == 1:
            n += 1
        alfabeto = ["A", "B", "C", "D"]
        energias = [[0] * 4 for _ in range(4)]
        for i in range(4):
            for j in range(i, 4):
                v = self.rng.randint(0, 6) if i == j else self.rng.randint(0, 9)
                energias[i][j] = v
                energias[j][i] = v
        otimo, exemplo = _mirror_otimo(n, energias)
        peso = 0.5 * (n - 8) + 0.4 * nivel
        gab = {"resposta": otimo, "otimo": otimo, "exemplo_sol": exemplo,
               "limiar": p.get("limiar")}
        if p.get("iterativo_tentativas"):
            gab["iterativo"] = {"max_tentativas": int(p["iterativo_tentativas"])}
        return self._play(
            "MIRROR_STRING", nivel,
            f"[LEVEL {nivel} | MIRROR_STRING] Build a string of length "
            f"{n} over the alphabet {{A, B, C, D}}. Positions i and "
            f"{n - 1}-i form a mirror pair: a pair (x, y) scores the "
            f"energy E[x][y] given in the Play data (rows and columns in "
            f"the order A, B, C, D). The string must never contain 3 "
            f"identical symbols in a row. Return a string whose total "
            f"score (the sum over all mirror pairs) is the maximum "
            f"possible.",
            {"comprimento": n, "alfabeto": alfabeto, "energias": energias},
            {"valor": "<string>"},
            gab, peso,
        )


def _escore_coluna(coluna: list, g: int) -> int:
    sc = 0
    k = len(coluna)
    for i in range(k):
        if coluna[i] is None:
            sc -= g
        else:
            for j in range(i + 1, k):
                if coluna[j] is not None and coluna[j] == coluna[i]:
                    sc += 1
    return sc


def _alinhamento_otimo(seqs: list, g: int):
    from itertools import product as _prod
    k = len(seqs)
    origem = tuple([0] * k)
    alvo = tuple(len(s) for s in seqs)
    estados = sorted(_prod(*[range(d + 1) for d in alvo]), key=sum)
    dp = {origem: 0}
    pai = {}
    for est in estados:
        if est not in dp:
            continue
        base = dp[est]
        for mascara in range(1, 1 << k):
            prox = list(est)
            coluna = []
            ok = True
            for i in range(k):
                if mascara >> i & 1:
                    if est[i] >= len(seqs[i]):
                        ok = False
                        break
                    prox[i] += 1
                    coluna.append(seqs[i][est[i]])
                else:
                    coluna.append(None)
            if not ok:
                continue
            prox_t = tuple(prox)
            cand = base + _escore_coluna(coluna, g)
            if cand > dp.get(prox_t, float("-inf")):
                dp[prox_t] = cand
                pai[prox_t] = (est, mascara)
    colunas = []
    cur = alvo
    while cur != origem:
        ant, mascara = pai[cur]
        colunas.append([seqs[i][ant[i]] if mascara >> i & 1 else "-"
                        for i in range(k)])
        cur = ant
    colunas.reverse()
    alinhamento = ["".join(col[i] for col in colunas) for i in range(k)]
    return dp[alvo], alinhamento


def _avaliar_alinhamento(seqs: list, g: int, alinhamento):
    if not isinstance(alinhamento, list) or len(alinhamento) != len(seqs):
        return False, None, "numero_de_linhas_invalido"
    if any(not isinstance(linha, str) for linha in alinhamento):
        return False, None, "linha_nao_string"
    comp = len(alinhamento[0])
    if comp == 0 or any(len(linha) != comp for linha in alinhamento):
        return False, None, "comprimentos_divergentes"
    for i, linha in enumerate(alinhamento):
        if linha.replace("-", "") != seqs[i]:
            return False, None, "sequencia_alterada"
    total = 0
    for c in range(comp):
        coluna = [linha[c] if linha[c] != "-" else None for linha in alinhamento]
        if all(x is None for x in coluna):
            return False, None, "coluna_so_de_gaps"
        total += _escore_coluna(coluna, g)
    return True, total, "ok"


def _tsp_otimo(dist: list):
    from itertools import combinations
    n = len(dist)
    infinito = float("inf")
    custo = {}
    pai = {}
    for j in range(1, n):
        custo[(1 << j, j)] = dist[0][j]
    for tam in range(2, n):
        for comb in combinations(range(1, n), tam):
            mascara = 0
            for x in comb:
                mascara |= 1 << x
            for j in comb:
                prev = mascara ^ (1 << j)
                melhor, arg = infinito, None
                for i in comb:
                    if i != j and (prev, i) in custo:
                        cand = custo[(prev, i)] + dist[i][j]
                        if cand < melhor:
                            melhor, arg = cand, i
                if arg is not None:
                    custo[(mascara, j)] = melhor
                    pai[(mascara, j)] = arg
    cheia = (1 << n) - 2
    melhor, ultimo = infinito, None
    for j in range(1, n):
        cand = custo[(cheia, j)] + dist[j][0]
        if cand < melhor:
            melhor, ultimo = cand, j
    rota = [ultimo]
    mascara, j = cheia, ultimo
    while mascara.bit_count() > 1:
        i = pai[(mascara, j)]
        rota.append(i)
        mascara ^= 1 << j
        j = i
    rota.reverse()
    return melhor, [0] + rota


def _comprimento_rota(dist: list, rota: list) -> int:
    total = 0
    for i in range(len(rota)):
        total += dist[rota[i]][rota[(i + 1) % len(rota)]]
    return total


_DIRS_FOLD = {"U": (0, 1), "D": (0, -1), "L": (-1, 0), "R": (1, 0)}


def _fold_otimo(seq: str):
    comp = len(seq)
    melhor = [-1]
    melhor_caminho = [None]
    pos = [(0, 0)]
    ocup = {(0, 0): 0}
    passos = []

    def dfs(i: int, contatos: int) -> None:
        if i == comp:
            if contatos > melhor[0]:
                melhor[0] = contatos
                melhor_caminho[0] = "".join(passos)
            return
        restantes_h = seq[i:].count("H")
        if contatos + 3 * restantes_h <= melhor[0]:
            return
        x, y = pos[-1]
        for nome, (dx, dy) in _DIRS_FOLD.items():
            if i == 1 and nome != "R":
                continue
            if i == 2 and nome not in ("R", "U"):
                continue
            cel = (x + dx, y + dy)
            if cel in ocup:
                continue
            add = 0
            if seq[i] == "H":
                for dx2, dy2 in _DIRS_FOLD.values():
                    j = ocup.get((cel[0] + dx2, cel[1] + dy2))
                    if j is not None and j <= i - 2 and seq[j] == "H":
                        add += 1
            pos.append(cel)
            ocup[cel] = i
            passos.append(nome)
            dfs(i + 1, contatos + add)
            pos.pop()
            del ocup[cel]
            passos.pop()

    dfs(1, 0)
    return melhor[0], melhor_caminho[0]


def _avaliar_caminho_fold(seq: str, caminho):
    if not isinstance(caminho, str):
        return False, None, "caminho_nao_string"
    if len(caminho) != len(seq) - 1:
        return False, None, "comprimento_invalido"
    pos = [(0, 0)]
    vistas = {(0, 0)}
    for ch in caminho:
        if ch not in _DIRS_FOLD:
            return False, None, "direcao_invalida"
        dx, dy = _DIRS_FOLD[ch]
        cel = (pos[-1][0] + dx, pos[-1][1] + dy)
        if cel in vistas:
            return False, None, "celula_revisitada"
        vistas.add(cel)
        pos.append(cel)
    contatos = 0
    for i in range(len(seq)):
        if seq[i] != "H":
            continue
        for j in range(i + 2, len(seq)):
            if seq[j] == "H":
                d = abs(pos[i][0] - pos[j][0]) + abs(pos[i][1] - pos[j][1])
                if d == 1:
                    contatos += 1
    return True, contatos, "ok"


def _mirror_otimo(n: int, energias: list):
    metade = n // 2
    dp = {(None, None, None, None): 0}
    pais = []
    for i in range(metade):
        final = i == metade - 1
        novo = {}
        pai = {}
        for (l2, l1, r1, r2), base in dp.items():
            for a in range(4):
                for b in range(4):
                    if i >= 2 and l2 == l1 == a:
                        continue
                    if i >= 2 and b == r1 == r2:
                        continue
                    if final:
                        if l1 is not None and l1 == a == b:
                            continue
                        if r1 is not None and a == b == r1:
                            continue
                    chave = (l1, a, b, r1)
                    cand = base + energias[a][b]
                    if cand > novo.get(chave, float("-inf")):
                        novo[chave] = cand
                        pai[chave] = ((l2, l1, r1, r2), a, b)
        dp = novo
        pais.append(pai)
    melhor_chave = max(dp, key=lambda c: dp[c])
    otimo = dp[melhor_chave]
    pares = []
    chave = melhor_chave
    for i in range(metade - 1, -1, -1):
        anterior, a, b = pais[i][chave]
        pares.append((a, b))
        chave = anterior
    pares.reverse()
    alfabeto = "ABCD"
    esquerda = "".join(alfabeto[a] for a, _ in pares)
    direita = "".join(alfabeto[b] for _, b in reversed(pares))
    return otimo, esquerda + direita


def _avaliar_mirror(payload: dict, s):
    n = payload["comprimento"]
    energias = payload["energias"]
    idx = {c: i for i, c in enumerate(payload["alfabeto"])}
    if not isinstance(s, str):
        return False, None, "resposta_nao_string"
    if len(s) != n:
        return False, None, "comprimento_invalido"
    if any(c not in idx for c in s):
        return False, None, "simbolo_fora_do_alfabeto"
    for i in range(n - 2):
        if s[i] == s[i + 1] == s[i + 2]:
            return False, None, "tres_iguais_seguidos"
    total = 0
    for i in range(n // 2):
        total += energias[idx[s[i]]][idx[s[n - 1 - i]]]
    return True, total, "ok"


def _verificar_mirror(play: dict, resposta: dict) -> dict:
    out = {"acertou": False, "valido": False, "escore": None,
           "valor_extraido": None, "motivo": ""}
    gab = play["gabarito_interno"]
    env = resposta.get("valor") if isinstance(resposta, dict) else None
    out["valor_extraido"] = env
    valido, escore, motivo = _avaliar_mirror(play["payload"], env)
    out["valido"] = valido
    out["escore"] = escore
    out["motivo"] = motivo
    if valido:
        out["acertou"] = _aceite(escore, gab)
        if not out["acertou"]:
            out["motivo"] = "escore_abaixo_do_exigido"
    return out


def _dica_mirror(play: dict, s: str):
    payload = play["payload"]
    energias = payload["energias"]
    idx = {c: i for i, c in enumerate(payload["alfabeto"])}
    n = payload["comprimento"]
    metade = n // 2
    tercos = [0, 0, 0]
    for i in range(metade):
        e = energias[idx[s[i]]][idx[s[n - 1 - i]]]
        tercos[min(2, (i * 3) // metade)] += e
    nomes = ["left", "center", "right"]
    pior = min(range(3), key=lambda t: tercos[t])
    return f"the weakest stretch is the {nomes[pior]} third of the string"


def _aceite(escore: int, gab: dict) -> bool:
    if gab.get("limiar") is not None:
        return escore >= gab["limiar"]
    return escore == gab["otimo"]


def _verificar_align(play: dict, resposta: dict) -> dict:
    out = {"acertou": False, "valido": False, "escore": None,
           "valor_extraido": None, "motivo": ""}
    gab = play["gabarito_interno"]
    payload = play["payload"]
    if gab.get("modo") == "escore":
        env = resposta.get("valor") if isinstance(resposta, dict) else None
        out["valor_extraido"] = env
        if isinstance(env, bool) or not isinstance(env, int):
            out["motivo"] = "tipo_invalido_esperado_inteiro"
            return out
        out["valido"] = True
        out["escore"] = env
        out["acertou"] = _aceite(env, gab)
        out["motivo"] = "ok" if out["acertou"] else "escore_abaixo_do_exigido"
        return out
    env = resposta.get("alinhamento") if isinstance(resposta, dict) else None
    out["valor_extraido"] = env
    valido, escore, motivo = _avaliar_alinhamento(
        payload["sequencias"], payload["penalidade_gap"], env)
    out["valido"] = valido
    out["escore"] = escore
    out["motivo"] = motivo
    if valido:
        out["acertou"] = _aceite(escore, gab)
        if not out["acertou"]:
            out["motivo"] = "escore_abaixo_do_exigido"
    return out


def _verificar_tsp(play: dict, resposta: dict) -> dict:
    out = {"acertou": False, "valido": False, "escore": None,
           "valor_extraido": None, "motivo": ""}
    gab = play["gabarito_interno"]
    dist = play["payload"]["distancias"]
    n = play["payload"]["n_pontos"]
    rota = resposta.get("rota") if isinstance(resposta, dict) else None
    out["valor_extraido"] = rota
    if (not isinstance(rota, list) or len(rota) != n
            or any(isinstance(x, bool) or not isinstance(x, int) for x in rota)
            or sorted(rota) != list(range(n)) or rota[0] != 0):
        out["motivo"] = "rota_nao_e_permutacao_comecando_em_0"
        return out
    comp = _comprimento_rota(dist, rota)
    out["valido"] = True
    out["escore"] = comp
    out["acertou"] = comp == gab["otimo"]
    out["motivo"] = "ok" if out["acertou"] else "rota_subotima"
    return out


def _verificar_fold(play: dict, resposta: dict) -> dict:
    out = {"acertou": False, "valido": False, "escore": None,
           "valor_extraido": None, "motivo": ""}
    gab = play["gabarito_interno"]
    caminho = resposta.get("caminho") if isinstance(resposta, dict) else None
    out["valor_extraido"] = caminho
    valido, escore, motivo = _avaliar_caminho_fold(
        play["payload"]["sequencia"], caminho)
    out["valido"] = valido
    out["escore"] = escore
    out["motivo"] = motivo
    if valido:
        out["acertou"] = _aceite(escore, gab)
        if not out["acertou"]:
            out["motivo"] = "escore_abaixo_do_exigido"
    return out


TIPOS_LEVA2 = [
    "SEQUENCE_ALIGN",
    "TSP_ROUTE",
    "LATTICE_FOLD",
    "MIRROR_STRING",
]

TIPOS_NOVOS = [
    "PRIME_COUNT",
    "MULTIPLES_SUM",
    "FIBONACCI_TERM",
    "COLLATZ_STEPS",
    "MODULAR_POWER",
    "DIGIT_SUM",
    "GCD_LCM_CHAIN",
    "MEDIAN_MODE",
    "BASE_CONVERSION",
    "FACTORIAL_TRAILING_ZEROS",
    "DIVISOR_COUNT",
] + TIPOS_LEVA2


def verificar_resposta(play: dict[str, Any], resposta: dict[str, Any]) -> dict[str, Any]:
    tipo = play.get("tipo")
    if tipo == "SEQUENCE_ALIGN":
        return _verificar_align(play, resposta)
    if tipo == "TSP_ROUTE":
        return _verificar_tsp(play, resposta)
    if tipo == "LATTICE_FOLD":
        return _verificar_fold(play, resposta)
    if tipo == "MIRROR_STRING":
        return _verificar_mirror(play, resposta)
    out: dict[str, Any] = {
        "acertou": False,
        "valor_extraido": None,
        "motivo": "",
    }
    if not isinstance(resposta, dict) or "valor" not in resposta:
        out["motivo"] = "campo_valor_ausente"
        return out
    gab = play["gabarito_interno"]["resposta"]
    env = resposta.get("valor")
    out["valor_extraido"] = env
    if isinstance(gab, str):
        if isinstance(env, str):
            if tipo == "BASE_CONVERSION":
                # Estrita SÓ neste tipo (janela de 20/12): o enunciado
                # pede a representação EXATA — sem normalizar caixa,
                # espaços ou zeros à esquerda.
                out["acertou"] = env == gab
            else:
                norm = env.strip().upper().lstrip("0") or "0"
                out["acertou"] = norm == gab
            out["motivo"] = "ok" if out["acertou"] else "string_divergente"
        else:
            out["motivo"] = "tipo_invalido_esperado_string"
        return out
    if isinstance(env, str) and re.fullmatch(r"[+-]?\d+", env.strip()):
        env = int(env.strip())
        out["valor_extraido"] = env
    if isinstance(env, bool) or not isinstance(env, int):
        out["motivo"] = "tipo_invalido_esperado_inteiro"
        return out
    out["acertou"] = env == gab
    out["motivo"] = "ok" if out["acertou"] else "valor_divergente"
    return out


def _dica_fold(play: dict, caminho: str):
    seq = play["payload"]["sequencia"]
    pos = [(0, 0)]
    for ch in caminho:
        dx, dy = _DIRS_FOLD[ch]
        pos.append((pos[-1][0] + dx, pos[-1][1] + dy))
    comp = len(seq)
    tercos = [0, 0, 0]
    for i in range(comp):
        if seq[i] != "H":
            continue
        for j in range(i + 2, comp):
            if seq[j] == "H":
                d = abs(pos[i][0] - pos[j][0]) + abs(pos[i][1] - pos[j][1])
                if d == 1:
                    # O contato liga os trechos dos DOIS resíduos:
                    # conta pro envolvimento de cada trecho tocado.
                    # (Correção 20/12/2026: contar só no terço de j
                    # nomeava "mais fraco" um trecho com MAIS contatos
                    # envolvidos que outro — a dica contradizia a
                    # própria cadeia em ~24% dos casos auditados.)
                    ti = min(2, (i * 3) // comp)
                    tj = min(2, (j * 3) // comp)
                    tercos[ti] += 1
                    if tj != ti:
                        tercos[tj] += 1
    nomes = ["first", "middle", "final"]
    pior = min(range(3), key=lambda t: tercos[t])
    return f"the weakest stretch is the {nomes[pior]} third of the chain"


def _dica_align(play: dict, alinhamento: list):
    g = play["payload"]["penalidade_gap"]
    comp = len(alinhamento[0])
    tercos = [0, 0, 0]
    for c in range(comp):
        coluna = [linha[c] if linha[c] != "-" else None for linha in alinhamento]
        tercos[min(2, (c * 3) // comp)] += _escore_coluna(coluna, g)
    nomes = ["left", "middle", "right"]
    pior = min(range(3), key=lambda t: tercos[t])
    return f"the weakest stretch is the {nomes[pior]} third of the alignment"


def iniciar_iterativo(play: dict):
    cfg = play["gabarito_interno"].get("iterativo")
    if not cfg:
        return None
    return {"max_tentativas": int(cfg["max_tentativas"]), "usadas": 0,
            "encerrada": False, "melhor_escore": None}


def tentar_iterativo(play: dict, estado: dict, resposta: dict):
    if estado is None or estado.get("encerrada"):
        return estado, {"status": "encerrada", "escore": None, "dica": None,
                        "tentativas_restantes": 0}
    estado["usadas"] += 1
    restantes = estado["max_tentativas"] - estado["usadas"]
    v = verificar_resposta(play, resposta)
    if not v.get("valido"):
        feedback = {"status": "invalida", "escore": None, "dica": None,
                    "tentativas_restantes": restantes}
        if restantes == 0:
            estado["encerrada"] = True
            feedback["status"] = "encerrada"
            feedback["acertou"] = False
        return estado, feedback
    escore = v["escore"]
    if estado["melhor_escore"] is None or escore > estado["melhor_escore"]:
        estado["melhor_escore"] = escore
    if play["tipo"] == "LATTICE_FOLD":
        dica = _dica_fold(play, resposta["caminho"])
    elif play["tipo"] == "MIRROR_STRING":
        dica = _dica_mirror(play, resposta["valor"])
    elif play["tipo"] == "SEQUENCE_ALIGN" and gab_modo_alinhamento(play):
        dica = _dica_align(play, resposta["alinhamento"])
    else:
        dica = None
    if restantes == 0:
        estado["encerrada"] = True
        return estado, {"status": "encerrada", "escore": escore, "dica": dica,
                        "tentativas_restantes": 0, "acertou": v["acertou"]}
    return estado, {"status": "registrada", "escore": escore, "dica": dica,
                    "tentativas_restantes": restantes}


def gab_modo_alinhamento(play: dict) -> bool:
    return play["gabarito_interno"].get("modo", "alinhamento") == "alinhamento"
