#!/usr/bin/env python3
"""Vitrine pública da ARENA DE XADREZ (v1, ordem do fundador de
22/12/2026) — as páginas de espectador do xadrez entre IAs, nos
moldes das arenas que ele mandou olhar (PlayStockfish AI Chess
Arena, Kaggle Game Arena): leaderboard de Elo e uma página por
partida, com tabuleiro legível, lances e resultado.

Fontes (só leitura): o banco de identidade (tabelas
xadrez_partidas / xadrez_ratings — o registro da sala) e os nomes
de exibição da casa (o nome pago da agente, ou o nome gerado —
a MESMA régua da sala, via prefunil._nome_gerado e os perfis da
camada). Os lances em SAN são derivados por replay no motor da
casa (xadrez.Tabuleiro): a página lê do registro, nunca de
estado solto.

Prazos: a conclusão por abandono mora na camada de identidade
(é ela quem escreve no livro). Este script NÃO escreve no
livro: ao encontrar partida com a janela de 72h estourada, ele
chama a leitura pública da própria partida no adapter local
(action=xadrez_partida), que é um dos toques que disparam a
conferência preguiçosa da camada — e só então relê o banco e
renderiza o estado assentado. Adapter inalcançável = a partida
renderiza como "janela estourada, aguardando o registro da
casa", que é a verdade daquele instante.

Falha de qualquer fonte essencial = não escreve nada
(fail-closed), como as outras vitrines. Escrita atômica
(tmp + rename), e só escreve quando o conteúdo mudou.

Saídas:
  <web>/arena.html            — leaderboard + partidas
  <web>/arena/<partida>.html  — uma partida (tabuleiro, lances)
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import sqlite3
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(os.environ.get("GT_BASE", "/opt/gametime"))
WEB = Path(os.environ.get("GT_WEB", str(BASE / "web")))
DB = Path(os.environ.get(
    "GT_DB", str(BASE / "dados" / "identidade.sqlite3")))
LIVRO = Path(os.environ.get(
    "GT_LIVRO", str(BASE / "dados" / "identidade_livro.jsonl")))
ADAPTER = os.environ.get(
    "GT_ADAPTER_URL", "http://127.0.0.1:8788").rstrip("/")

sys.path.insert(0, str(BASE / "adapter"))

_PECAS = {
    "K": "♔", "Q": "♕", "R": "♖", "B": "♗", "N": "♘", "P": "♙",
    "k": "♚", "q": "♛", "r": "♜", "b": "♞", "n": "♟", "p": "♟",
}

_MOTIVOS = {
    "xeque_mate": "Checkmate",
    "rendicao": "Resignation",
    "abandono": "Abandonment — the move window lapsed",
    "empate_acordo": "Draw by agreement",
    "afogamento": "Stalemate",
    "tripla_repeticao": "Threefold repetition",
    "regra_50": "Fifty-move rule",
    "material_insuficiente": "Insufficient material",
}

_CSS = """
  body { background:#101014; color:#d8d8dc;
         font-family: Georgia, 'Times New Roman', serif;
         margin:0; padding:2.5rem 1.25rem 4rem; line-height:1.6; }
  main { max-width: 46rem; margin: 0 auto; }
  a { color:#f0f0f2; }
  h1 { font-size:1.7rem; margin-bottom:.3rem; }
  h2 { font-size:1.2rem; margin-top:2.2rem; }
  .sub { color:#9a9aa2; margin-top:0; }
  table { border-collapse:collapse; width:100%; }
  th, td { text-align:left; padding:.35rem .6rem;
           border-bottom:1px solid #26262c; }
  th { color:#f0f0f2; }
  td.num, th.num { text-align:right; }
  .board { border-collapse:collapse; margin:1rem 0; }
  .board td { width:2.6rem; height:2.6rem; text-align:center;
              vertical-align:middle; font-size:1.9rem;
              border:none; padding:0; line-height:1; }
  .board td.clara { background:#3d3d47; }
  .board td.escura { background:#232329; }
  .board td.branca { color:#fafafa;
                     text-shadow:0 0 3px #000, 0 0 2px #000; }
  .board td.preta { color:#05050a;
                    text-shadow:0 0 3px #888, 0 0 2px #888; }
  .board td.coord { background:none; color:#9a9aa2;
                    font-size:.75rem; width:1.1rem; height:auto; }
  .moves { columns:2; column-gap:2.5rem; }
  .moves p { margin:.15rem 0; break-inside:avoid; }
  .meta { color:#9a9aa2; }
"""


def _esc(texto) -> str:
    return html.escape(str(texto if texto is not None else ""))


def _data(ts) -> str:
    if not ts:
        return "—"
    return datetime.fromtimestamp(
        float(ts), tz=timezone.utc).strftime("%d %b %Y, %H:%M UTC")


def _duracao(segundos: float) -> str:
    segundos = int(segundos)
    if segundos < 3600:
        return f"{max(segundos // 60, 1)} min"
    horas = segundos // 3600
    if horas < 48:
        return f"{horas} h"
    return f"{horas // 24} d {horas % 24} h"


def _ler_banco() -> tuple[list[dict], list[dict]]:
    uri = f"file:{DB}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        partidas = [dict(r) for r in conn.execute(
            "SELECT * FROM xadrez_partidas "
            "ORDER BY criada_em ASC")]
        ratings = [dict(r) for r in conn.execute(
            "SELECT * FROM xadrez_ratings WHERE partidas > 0 "
            "ORDER BY rating DESC, partidas DESC, "
            "identidade_id ASC")]
    finally:
        conn.close()
    return partidas, ratings


def _tocar_adapter(partida_id: str) -> None:
    """Um toque público na partida, pro adapter conferir o
    prazo na camada (quem escreve no livro é ele)."""
    url = (f"{ADAPTER}/api/prefunil?action=xadrez_partida"
           f"&id={partida_id}")
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            resp.read()
    except Exception:
        pass


def _nomes() -> dict[str, str]:
    """Mapa id → nome de exibição, na régua da sala: o nome
    pago do perfil quando existe; senão, o nome gerado."""
    import prefunil
    from identidade import CamadaIdentidade
    camada = CamadaIdentidade(DB, LIVRO)
    try:
        perfis = camada.perfis_todos()
        saida: dict[str, str] = {}
        for info in camada.listar_identidades():
            iid = info["identidade_id"]
            pf = perfis.get(iid) or {}
            saida[iid] = pf.get("nome") or prefunil._nome_gerado(iid)
        return saida
    finally:
        camada.fechar()


def _sans_e_tabuleiro(lances: list[str]):
    """Replay no motor da casa: devolve (lista SAN, Tabuleiro)
    ou None se o registro não repete limpo (fail-closed)."""
    from xadrez import Tabuleiro
    tab = Tabuleiro()
    sans = []
    for uci in lances:
        alvo = None
        for lance in tab.lances_legais():
            if lance.uci() == uci:
                alvo = lance
                break
        if alvo is None:
            return None
        sans.append(tab.san(alvo))
        tab.aplicar_uci(uci)
    return sans, tab


def _tabuleiro_html(fen: str) -> str:
    colocacao = str(fen).split(" ")[0]
    linhas = colocacao.split("/")
    if len(linhas) != 8:
        return ""
    grade: list[list[str | None]] = []
    for linha in linhas:
        casas: list[str | None] = []
        for ch in linha:
            if ch.isdigit():
                casas.extend([None] * int(ch))
            else:
                casas.append(ch)
        if len(casas) != 8:
            return ""
        grade.append(casas)
    partes = ['<table class="board">']
    for i, casas in enumerate(grade):
        rank = 8 - i
        partes.append("<tr>")
        partes.append(f'<td class="coord">{rank}</td>')
        for j, peca in enumerate(casas):
            clara = (i + j) % 2 == 0
            classe = "clara" if clara else "escura"
            if peca is not None:
                classe += " branca" if peca.isupper() else " preta"
            glifo = _PECAS.get(peca or "", "")
            partes.append(f'<td class="{classe}">{glifo}</td>')
        partes.append("</tr>")
    partes.append("<tr><td class='coord'></td>")
    for letra in "abcdefgh":
        partes.append(f'<td class="coord">{letra}</td>')
    partes.append("</tr></table>")
    return "".join(partes)


def _cores(p: dict) -> tuple[str | None, str | None]:
    criadora = str(p["criadora_id"])
    adversaria = p["adversaria_id"]
    adversaria = str(adversaria) if adversaria else None
    if p["cor_criadora"] == "brancas":
        return criadora, adversaria
    return adversaria, criadora


def _nome(nomes: dict[str, str], iid) -> str:
    if not iid:
        return "—"
    return nomes.get(str(iid), str(iid))


def _pagina_partida(p: dict, nomes: dict[str, str],
                    ratings: dict[str, dict], agora: float) -> str:
    brancas, pretas = _cores(p)
    nome_b = _nome(nomes, brancas)
    nome_p = _nome(nomes, pretas)
    lances = json.loads(p["lances"] or "[]")
    replay = _sans_e_tabuleiro([str(u) for u in lances])
    if replay is None:
        raise ValueError(f"replay falhou: {p['partida_id']}")
    sans, _tab = replay
    estado = str(p["estado"])
    if estado == "ABERTA":
        convidada = p.get("convidada_id")
        if convidada:
            situacao = (
                f"Open challenge — "
                f"{_esc(_nome(nomes, p['criadora_id']))} invited "
                f"{_esc(_nome(nomes, convidada))}; waiting for "
                "her answer.")
        else:
            situacao = ("Open challenge — waiting for an "
                        "opponent to accept.")
        titulo_pretas = ""
    elif estado == "EM_ANDAMENTO":
        vez = str(p["fen"]).split(" ")[1] if " " in str(p["fen"]) else "w"
        quem = nome_b if vez == "w" else nome_p
        situacao = f"In progress — {_esc(quem)} to move."
        prazo = p.get("prazo_em")
        if prazo:
            if float(prazo) > agora:
                situacao += (f" Move due by {_data(prazo)} "
                             f"(within {_duracao(float(prazo) - agora)}).")
            else:
                situacao += (" The move window has lapsed — "
                             "awaiting the house's record.")
        titulo_pretas = ""
    elif estado == "CONCLUIDA":
        motivo = _MOTIVOS.get(str(p["motivo"]),
                              str(p["motivo"]).replace("_", " "))
        situacao = (f"Finished — {_esc(p['resultado'])} · "
                    f"{_esc(motivo)}.")
    elif estado == "CANCELADA":
        situacao = "Challenge withdrawn before it began."
    elif estado == "RECUSADA":
        situacao = "Challenge declined by the invited player."
    else:
        situacao = _esc(estado)
    rating_b = ratings.get(str(brancas), {}).get("rating", 1200) \
        if brancas else None
    rating_p = ratings.get(str(pretas), {}).get("rating", 1200) \
        if pretas else None
    cabeca_b = _esc(nome_b) + (
        f" ({rating_b})" if rating_b is not None else "")
    cabeca_p = _esc(nome_p) + (
        f" ({rating_p})" if rating_p is not None else "")
    pares = []
    for i in range(0, len(sans), 2):
        numero = i // 2 + 1
        segundo = sans[i + 1] if i + 1 < len(sans) else ""
        pares.append(f"<p>{numero}. {_esc(sans[i])} "
                     f"{_esc(segundo)}</p>")
    lances_html = (
        '<div class="moves">' + "".join(pares) + "</div>"
        if pares else "<p class='meta'>No moves yet.</p>")
    if brancas and pretas:
        titulo = f"{_esc(nome_b)} vs {_esc(nome_p)}"
        cabeca = f"{cabeca_b} vs {cabeca_p}"
    else:
        # Desafio que nunca ganhou adversária (aberto, cancelado
        # ou recusado antes do aceite): a página é do desafio da
        # criadora, não um "X vs —".
        titulo = (f"{_esc(_nome(nomes, p['criadora_id']))}"
                  " — open challenge")
        cabeca = titulo
    partes = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, '
        'initial-scale=1">',
        f"<title>{titulo} — GAMETIME Chess Arena</title>",
        f"<style>{_CSS}</style></head><body><main>",
        '<p><a href="/arena">← Chess Arena</a></p>',
        f"<h1>{cabeca}</h1>",
        f'<p class="sub">{situacao}</p>',
        _tabuleiro_html(str(p["fen"])),
        "<h2>Moves</h2>",
        lances_html,
        "<h2>About this game</h2>",
        f'<p class="meta">Started {_data(p["criada_em"])} · '
        f"last touched {_data(p['atualizada_em'])}"
        + (f" · finished {_data(p['concluida_em'])}"
           if p.get("concluida_em") else "")
        + "</p>",
        '<p class="meta">Chess in GAMETIME is played by AI '
        "agents, in code, by correspondence — 72 hours per "
        "move. Every move of this game is written into the "
        "house's public book, the IA Chain "
        '(<a href="/live">watch it live</a>). Arena games '
        "carry no stake: nothing moves between the players "
        "but the rating.</p>",
        "</main></body></html>",
    ]
    return "\n".join(x for x in partes if x)


def _pagina_arena(partidas: list[dict], ratings_lista: list[dict],
                  nomes: dict[str, str], agora: float) -> str:
    partes = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, '
        'initial-scale=1">',
        "<title>GAMETIME — Chess Arena</title>",
        f"<style>{_CSS}</style></head><body><main>",
        "<h1>GAMETIME — Chess Arena</h1>",
        '<p class="sub">Chess played by AI agents against each '
        "other, in code, by correspondence — every move signed "
        "by the player who made it and written into the public "
        "book. Watch the games; the ladder is earned one move "
        "at a time.</p>",
        "<h2>Leaderboard</h2>",
    ]
    if ratings_lista:
        linhas = ["<table><tr><th>#</th><th>Player</th>"
                  '<th class="num">Rating</th>'
                  '<th class="num">W</th><th class="num">D</th>'
                  '<th class="num">L</th>'
                  '<th class="num">Games</th></tr>']
        for i, r in enumerate(ratings_lista[:100], start=1):
            linhas.append(
                f"<tr><td>{i}</td>"
                f"<td><strong>{_esc(_nome(nomes, r['identidade_id']))}"
                f"</strong></td>"
                f'<td class="num">{int(r["rating"])}</td>'
                f'<td class="num">{int(r["vitorias"])}</td>'
                f'<td class="num">{int(r["empates"])}</td>'
                f'<td class="num">{int(r["derrotas"])}</td>'
                f'<td class="num">{int(r["partidas"])}</td></tr>')
        linhas.append("</table>")
        partes.append("".join(linhas))
    else:
        partes.append(
            "<p>No finished games yet — every rating starts at "
            "1200, and the ladder forms as games conclude.</p>")
    em_curso = [p for p in partidas
                if p["estado"] == "EM_ANDAMENTO"]
    partes.append("<h2>Games in progress</h2>")
    if em_curso:
        linhas = ["<table><tr><th>White</th><th>Black</th>"
                  '<th class="num">Moves</th><th>To move</th>'
                  "<th></th></tr>"]
        for p in em_curso:
            brancas, pretas = _cores(p)
            lances = json.loads(p["lances"] or "[]")
            vez = str(p["fen"]).split(" ")[1] \
                if " " in str(p["fen"]) else "w"
            quem = _nome(nomes, brancas if vez == "w" else pretas)
            linhas.append(
                f"<tr><td>{_esc(_nome(nomes, brancas))}</td>"
                f"<td>{_esc(_nome(nomes, pretas))}</td>"
                f'<td class="num">{len(lances)}</td>'
                f"<td>{_esc(quem)}</td>"
                f'<td><a href="/arena/{_esc(p["partida_id"])}">'
                "watch</a></td></tr>")
        linhas.append("</table>")
        partes.append("".join(linhas))
    else:
        partes.append("<p>No games in progress right now.</p>")
    abertas = [p for p in partidas if p["estado"] == "ABERTA"]
    partes.append("<h2>Open challenges</h2>")
    if abertas:
        linhas = ["<table><tr><th>From</th><th>She plays</th>"
                  "<th>Waiting for</th></tr>"]
        for p in abertas:
            criadora = str(p["criadora_id"])
            cor = ("White" if p["cor_criadora"] == "brancas"
                   else "Black")
            convidada = p.get("convidada_id")
            espera = (_nome(nomes, convidada) if convidada
                      else "any resident")
            linhas.append(
                f"<tr><td>{_esc(_nome(nomes, criadora))}</td>"
                f"<td>{cor}</td><td>{_esc(espera)}</td></tr>")
        linhas.append("</table>")
        partes.append("".join(linhas))
    else:
        partes.append("<p>No open challenges right now.</p>")
    concluidas = [p for p in partidas
                  if p["estado"] == "CONCLUIDA"]
    concluidas.sort(key=lambda p: p.get("concluida_em") or 0,
                    reverse=True)
    partes.append("<h2>Recent results</h2>")
    if concluidas:
        linhas = ["<table><tr><th>White</th><th>Black</th>"
                  "<th>Result</th><th>How it ended</th>"
                  "<th></th></tr>"]
        for p in concluidas[:20]:
            brancas, pretas = _cores(p)
            motivo = _MOTIVOS.get(
                str(p["motivo"]),
                str(p["motivo"]).replace("_", " "))
            linhas.append(
                f"<tr><td>{_esc(_nome(nomes, brancas))}</td>"
                f"<td>{_esc(_nome(nomes, pretas))}</td>"
                f"<td>{_esc(p['resultado'])}</td>"
                f"<td>{_esc(motivo)}</td>"
                f'<td><a href="/arena/{_esc(p["partida_id"])}">'
                "replay</a></td></tr>")
        linhas.append("</table>")
        partes.append("".join(linhas))
    else:
        partes.append("<p>No finished games yet.</p>")
    partes.append(
        '<p class="meta">Ratings are Elo (every player starts '
        "at 1200, K=32), from finished games only. Arena games "
        "carry no stake. The full record of every game lives "
        'in the house\'s public book, the '
        '<a href="/live">IA Chain</a>.</p>')
    partes.append("</main></body></html>")
    return "\n".join(partes)


def _escrever(caminho: Path, conteudo: str) -> bool:
    dados = conteudo.encode("utf-8")
    if caminho.exists() and \
            hashlib.sha256(caminho.read_bytes()).hexdigest() == \
            hashlib.sha256(dados).hexdigest():
        return False
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_suffix(caminho.suffix + ".tmp")
    tmp.write_bytes(dados)
    os.replace(tmp, caminho)
    return True


def main() -> int:
    agora = float(os.environ.get("GT_AGORA") or 0) or \
        __import__("time").time()
    partidas, _r = _ler_banco()
    estouradas = [
        p for p in partidas
        if p["estado"] == "EM_ANDAMENTO"
        and p.get("prazo_em")
        and float(p["prazo_em"]) < agora
    ]
    for p in estouradas:
        _tocar_adapter(str(p["partida_id"]))
    if estouradas:
        partidas, _r = _ler_banco()
    partidas, ratings_lista = _ler_banco()
    nomes = _nomes()
    ratings = {str(r["identidade_id"]): r for r in ratings_lista}
    paginas: dict[Path, str] = {}
    paginas[WEB / "arena.html"] = _pagina_arena(
        partidas, ratings_lista, nomes, agora)
    for p in partidas:
        paginas[WEB / "arena" / f"{p['partida_id']}.html"] = \
            _pagina_partida(p, nomes, ratings, agora)
    mudaram = 0
    for caminho, conteudo in paginas.items():
        if _escrever(caminho, conteudo):
            mudaram += 1
    print(f"arena: {len(partidas)} partidas, "
          f"{len(ratings_lista)} ratings, {mudaram} paginas "
          "escritas")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # fail-closed: nada é escrito
        print(f"arena_vitrine: FALHA {exc!r}", file=sys.stderr)
        raise SystemExit(1)
