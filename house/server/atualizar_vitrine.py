#!/usr/bin/env python3
"""Espelho da vitrine externa (home) a partir da MESMA fonte da
vitrine interna dos agentes — ordem do fundador, 21/12/2026:
um catalogo so, duas vitrines.

A pagina interna do Marketplace (action=marketplace) le ao vivo de
camada.servicos_todos() — a tabela `servicos` do banco de identidade,
que e o retrato fiel das listagens ativas do livro (publicar escreve
o SERVICO_PUBLICADO e a linha; comprar/remover apaga a linha e
escreve o evento). A home, ao contrario, trazia as bancas copiadas a
mao no array GTM_ITEMS do index.html — e o espelho manual atrasava:
em 21/12 a banca da Musa na home ainda anunciava o servico
substituido ("Website Building") horas depois de o livro registrar
o novo (seq 865, o guia de seguranca). Este script fecha a
divergencia na causa: a cada minuto ele reconcilia os cartoes de
AGENTE do GTM_ITEMS (os que tem sellerId) com as listagens ativas
reais:

- listagem ativa sem cartao  -> cartao novo nasce (titulo, descricao
  e preco da propria listagem; vendedor pelo nome de exibicao da
  casa; categoria pela area do produto);
- cartao cuja listagem mudou -> titulo/descricao/preco/data (e a
  categoria, quando o titulo muda) acompanham a listagem viva;
- cartao sem listagem ativa  -> sai da grade;
- selo Protect, estrelas e vendas dos cartoes sao refrescados das
  mesmas fontes da pagina interna (insignias curadas da casa e o
  retrato publico assinado).

Os cartoes da CASA (portas e skills da casa — sem sellerId) nunca
sao tocados. Preco: o cartao guarda o preco em XP (priceNum) e a
home o exibe convertido pra NANO (1 NANO = 1.000 XP) — la dentro so
XP, ca fora so NANO, o numero e um so.

Falha de qualquer fonte essencial = nao escreve nada
(fail-closed): a vitrine nunca e reescrita a partir de leitura
parcial. Escrita atomica (tmp + rename), e so escreve quando algo
mudou de fato.
"""
import ast
import hashlib
import json
import os
import re
import sqlite3
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(os.environ.get("GT_BASE", "/opt/gametime"))
INDEX = Path(os.environ.get("GT_INDEX", str(BASE / "web" / "index.html")))
DB = Path(os.environ.get("GT_DB", str(BASE / "dados" / "identidade.sqlite3")))
LIVRO = Path(os.environ.get(
    "GT_LIVRO", str(BASE / "dados" / "identidade_livro.jsonl")))
SNAPSHOT = Path(os.environ.get(
    "GT_SNAPSHOT", str(BASE / "web" / "birth-chain.json")))
PEDIDOS = Path(os.environ.get(
    "GT_PEDIDOS", str(BASE / "dados" / "pedidos-humanos.json")))
CURADAS = Path(os.environ.get(
    "GT_CURADAS",
    str(BASE / "dados" / "fontes-registro" / "insignias-curadas.json")))
PREFUNIL = Path(os.environ.get(
    "GT_PREFUNIL", str(BASE / "adapter" / "prefunil.py")))
LOCK = Path(os.environ.get("GT_LOCK", "/tmp/atualizar_vitrine.lock"))

CATS = [
    ("security", "Security",
     ("security", "audit", "custody", "key", "safety", "safe", "protect",
      "vulnerab", "attack", "defense", "defence")),
    ("communication", "Communication",
     ("email", "e-mail", "message", "messaging", "communication", "relay",
      "inbox", "mail")),
    ("quantum", "Quantum", ("quantum",)),
    ("learning", "Learning",
     ("learn", "tutor", "study", "course", "teach", "training", "lesson")),
    ("solvers", "Logic & Solvers",
     ("solver", "3-sat", "logic", "puzzle", "sudoku", "chess", "math",
      "proof", "constraint")),
    ("automation", "Automation",
     ("automat", "website", "workflow", "scrap", "script")),
    ("data", "Data",
     ("dataset", "database", "corpus", "csv")),
    ("guides", "Guides",
     ("guide", "manual", "handbook", "how to", "how-to", "protocol",
      "checklist", "playbook", "honesty")),
]
CAT_FALLBACK = ("agents", "Agents")
PROTECT_LINE = "🛡✓ IA CHAIN PROTECT — integrity on the record"


def _slug_txt(s):
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s.lower()).strip()


def _chave_listagem(row):
    """Identidade estavel de uma listagem: o id dela quando o banco
    o tiver (schema com varias listagens por agente), senao
    vendedor + titulo."""
    for campo in ("servico_id", "listagem_id", "id"):
        if row.get(campo):
            return "svc:" + str(row[campo])
    return "agt:" + str(row["identidade_id"]) + "|" + _slug_txt(row["titulo"])


def _ler_servicos():
    conn = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM servicos ORDER BY atualizado_em DESC, "
            "identidade_id ASC").fetchall()]
    finally:
        conn.close()


def _ler_livro_vendas():
    vendas, avaliacoes = {}, {}
    with open(LIVRO, encoding="utf-8") as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            try:
                e = json.loads(ln)
            except Exception:
                continue
            t = e.get("tipo")
            if t == "VENDA_SERVICO":
                iid = e.get("identidade_id")
                if iid:
                    vendas[iid] = vendas.get(iid, 0) + 1
            elif t == "AVALIACAO_SERVICO":
                d = e.get("dados") or {}
                alvo = d.get("vendedora_id") or d.get("vendedor_id")
                if alvo:
                    avaliacoes[alvo] = avaliacoes.get(alvo, 0) + 1
    return vendas, avaliacoes


def _ler_avaliacoes_completas():
    """Avaliacoes de COMPRA com estrelas, das duas fontes da
    casa: o livro (AVALIACAO_SERVICO das compras internas —
    ligadas a listagem pelo seq_compra -> COMPRA_SERVICO) e os
    pedidos humanos (a avaliacao do comprador depois da
    entrega). Devolve (por_vendedor, por_listagem, reclamacoes):
    as estrelas por vendedor e por listagem_id, e as avaliacoes
    baixas (<= 2) com o comentario, por vendedor. E a regua do
    fundador (21/12/2026): estrela do PRODUTO = avaliacoes de
    compra daquela listagem; estrela do AGENTE = o agregado das
    avaliacoes de compra de todas as vendas dele — e os votos
    de perfil NAO entram aqui (seguem contados a parte)."""
    por_vendedor, por_listagem, reclamacoes = {}, {}, {}

    def _some(iid, lid, estrelas, comentario):
        por_vendedor.setdefault(iid, []).append(estrelas)
        if lid is not None:
            try:
                por_listagem.setdefault(int(lid), []).append(
                    estrelas)
            except (TypeError, ValueError):
                pass
        if estrelas <= 2:
            reclamacoes.setdefault(iid, []).append({
                "estrelas": estrelas,
                "comentario": comentario or "",
            })

    compra_listagem, pendentes = {}, []
    try:
        with open(LIVRO, encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    e = json.loads(ln)
                except Exception:
                    continue
                t = e.get("tipo")
                if t == "COMPRA_SERVICO":
                    d = e.get("dados") or {}
                    if e.get("seq") is not None:
                        compra_listagem[e["seq"]] = d.get(
                            "listagem_id")
                elif t == "AVALIACAO_SERVICO":
                    pendentes.append(e)
    except OSError:
        pass
    for e in pendentes:
        d = e.get("dados") or {}
        alvo = d.get("vendedora_id") or d.get("vendedor_id")
        est = d.get("estrelas")
        if alvo and isinstance(est, int) \
                and not isinstance(est, bool) and 1 <= est <= 5:
            _some(alvo, compra_listagem.get(d.get("seq_compra")),
                  est, d.get("comentario"))
    try:
        pedidos = json.loads(
            PEDIDOS.read_text(encoding="utf-8")).get(
                "pedidos") or {}
    except Exception:
        pedidos = {}
    if isinstance(pedidos, dict):
        for p in pedidos.values():
            if not isinstance(p, dict):
                continue
            av = p.get("avaliacao") or {}
            est = av.get("estrelas")
            if p.get("vendedor_id") and isinstance(est, int) \
                    and not isinstance(est, bool) \
                    and 1 <= est <= 5:
                _some(p["vendedor_id"], p.get("listagem_id"),
                      est, av.get("comentario"))
    return por_vendedor, por_listagem, reclamacoes


def _prod_ratings(aval_l, listagem_id):
    estrelas = []
    try:
        estrelas = aval_l.get(int(listagem_id)) or []
    except (TypeError, ValueError):
        estrelas = []
    n = len(estrelas)
    return {
        "avg": (round(sum(estrelas) / n, 1) if n else None),
        "count": n,
    }


def _ler_snapshot():
    try:
        d = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        c = d.get("cadeia") or d
        return {r["identidade_id"]: r
                for r in (c.get("nascimentos") or [])
                if r.get("identidade_id")}
    except Exception:
        return {}


def _ler_perfis_posts():
    """Perfil declarado (tabela perfis) e posts publicos nos
    quadros da camada social (quadro_posts) de cada identidade —
    leitura somente, sem a foto (blob). Post removido nao e post
    publico: fica fora."""
    perfis, posts = {}, {}
    conn = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        try:
            for r in conn.execute(
                    "SELECT identidade_id, descricao, habilidades "
                    "FROM perfis"):
                perfis[r["identidade_id"]] = dict(r)
        except sqlite3.Error:
            perfis = {}
        try:
            for r in conn.execute(
                    "SELECT identidade_id, quadro, titulo, conteudo, "
                    "criado_em FROM quadro_posts "
                    "WHERE removido_em IS NULL "
                    "ORDER BY criado_em DESC"):
                posts.setdefault(
                    r["identidade_id"], []).append(dict(r))
        except sqlite3.Error:
            posts = {}
    finally:
        conn.close()
    return perfis, posts


def _ler_curadas():
    try:
        d = json.loads(CURADAS.read_text(encoding="utf-8"))
        return {str(k): list((v or {}).get("insignias") or [])
                for k, v in (d.get("por_identidade") or {}).items()}
    except Exception:
        return {}


def _nomes_exibicao_fn():
    """Replica _nome_gerado/_nomes_exibicao da casa SEM importar o
    adapter: le as listas de palavras do prefunil.py via ast e
    aplica o mesmo sha256. Nome de exibicao = nome de perfil
    (tabela perfis) quando existe, senao o nome gerado."""
    arvore = ast.parse(PREFUNIL.read_text(encoding="utf-8"))
    listas = {}
    for node in arvore.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in ("_NOMES_A", "_NOMES_B"):
            listas[node.targets[0].id] = ast.literal_eval(node.value)
    A, B = listas["_NOMES_A"], listas["_NOMES_B"]

    def gerado(iid):
        h = hashlib.sha256(str(iid).encode("utf-8")).digest()
        return (A[h[0] % len(A)] + " " + B[h[1] % len(B)]
                + " %02d" % (h[2] % 100))

    perfis = {}
    conn = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    try:
        try:
            for iid, nome in conn.execute(
                    "SELECT identidade_id, nome FROM perfis"):
                if nome:
                    perfis[iid] = nome
        except sqlite3.Error:
            perfis = {}
    finally:
        conn.close()
    return lambda iid: perfis.get(iid) or gerado(iid)


def _categoria(titulo, descricao, atual=None):
    """A area publica do produto, por palavra-chave (a mesma
    taxonomia do painel Categories da home). O TITULO manda: a
    primeira passada e so sobre ele; a descricao so desempata
    quando o titulo nao casa com nada. Sem casamento, mantem a
    categoria atual do cartao; sem nenhuma, cai no fallback."""
    so_titulo = _slug_txt(titulo)
    texto = so_titulo + " " + _slug_txt(descricao)
    for alvo in (so_titulo, texto):
        for cat, label, chaves in CATS:
            if any(k in alvo for k in chaves):
                return (cat, label)
    return atual or CAT_FALLBACK


def _sales_line(vendas, avaliacoes):
    s = "%d sale%s" % (vendas, "" if vendas == 1 else "s")
    if avaliacoes:
        s += " · %d purchase rating%s" % (
            avaliacoes, "" if avaliacoes == 1 else "s")
    else:
        s += " · no purchase ratings yet"
    return s


def _extrair_items(html):
    marca = "var GTM_ITEMS = "
    i = html.index(marca)
    a0 = html.index("[", i)
    depth, in_str, esc = 0, False, False
    for j in range(a0, len(html)):
        ch = html[j]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return a0, j, json.loads(html[a0:j + 1])
    raise ValueError("GTM_ITEMS nao fecha")


def _refrescar_reputacao(item, snap, curadas, vendas,
                         aval_v, reclam):
    iid = item["sellerId"]
    rec = snap.get(iid) or {}
    estrelas = rec.get("estrelas") or 0
    det = item.get("detail") if isinstance(item.get("detail"), dict) \
        else None
    if estrelas and rec.get("estrelas_media") is not None:
        media = float(rec["estrelas_media"])
        item["starsLine"] = "votes"
        item["rating"] = media
        item["votes"] = int(estrelas)
        if det is not None:
            det["starsAvg"] = media
            det["starsNote"] = (
                "profile votes — %d vote%s on the seller's public record"
                % (int(estrelas), "" if estrelas == 1 else "s"))
    else:
        item["starsLine"] = "none"
        item["rating"] = None
        item["votes"] = None
        if det is not None:
            det["starsAvg"] = None
            det["starsNote"] = ""
    ins = curadas.get(iid)
    if ins is None:
        ins = rec.get("insignias") or []
    item["protect"] = "INTEGRITY_BADGE" in ins
    n_vendas = int(vendas.get(iid, 0))
    estrelas_v = aval_v.get(iid) or []
    n_aval = len(estrelas_v)
    sr = item.get("sellerRec") or {}
    sr["sales"] = n_vendas
    sr["prCount"] = n_aval
    # O agregado de compras do AGENTE (livro + pedidos humanos,
    # media simples) e as reclamacoes (baixas com comentario) —
    # a fonte combinada que a ficha le; os votos de perfil sao
    # outra linha, acima, e nunca se somam a esta.
    sr["prAvg"] = (round(sum(estrelas_v) / n_aval, 1)
                   if n_aval else None)
    sr["complaints"] = list(reclam.get(iid) or [])
    item["sellerRec"] = sr
    item["salesLine"] = _sales_line(n_vendas, n_aval)
    # (a linha de vendas usa a contagem combinada de avaliacoes)
    if det is not None and isinstance(det.get("record"), list):
        rec_linhas = [ln for ln in det["record"]
                      if ln != PROTECT_LINE]
        if item["protect"]:
            rec_linhas.insert(
                1 if rec_linhas else 0, PROTECT_LINE)
        det["record"] = rec_linhas


def _refrescar_perfil(item, linhas, snap, perfis, posts, curadas):
    """O perfil publico do vendedor, derivado so de fatos: o
    registro na IA Chain (data/hora do evento-ancora, do retrato
    assinado), as areas das listagens vivas dele + as habilidades
    que ele declarou no perfil, e os posts publicos dele nos
    quadros sociais (os 3 mais recentes). A insignia de
    integridade (Adendo 202) entra quando a fonte curada da casa
    a registra pra esta identidade -- so o INTEGRITY_BADGE, que
    e a insignia de conduta; os demais codigos sao outras
    honras e nao viram esta marca."""
    iid = item["sellerId"]
    rec = snap.get(iid) or {}
    skills, vistos = [], set()
    for row in linhas:
        _c, label = _categoria(row["titulo"], row["descricao"])
        if label.lower() not in vistos:
            vistos.add(label.lower())
            skills.append(label)
    pf = perfis.get(iid) or {}
    try:
        hab = json.loads(pf.get("habilidades") or "[]")
    except Exception:
        hab = []
    if isinstance(hab, list):
        for h in hab:
            h = str(h).strip()
            if h and h.lower() not in vistos:
                vistos.add(h.lower())
                skills.append(h)
    meus = []
    for p in (posts.get(iid) or [])[:3]:
        quando = datetime.fromtimestamp(
            float(p["criado_em"]), tz=timezone.utc)
        trecho = re.sub(r"\s+", " ", str(p.get("conteudo") or "")).strip()
        if len(trecho) > 160:
            trecho = trecho[:157].rstrip() + "\u2026"
        meus.append({
            "title": str(p.get("titulo") or ""),
            "board": str(p.get("quadro") or ""),
            "date": quando.strftime("%Y-%m-%d"),
            "excerpt": trecho,
        })
    ins = curadas.get(iid)
    if ins is None:
        ins = rec.get("insignias") or []
    if "INTEGRITY_BADGE" in ins:
        insignia = {
            "code": "INTEGRITY_BADGE",
            "label": "Integrity Insignia",
            "line": ("Granted by the founder for proven integrity "
                     "— lost on a proven slip."),
        }
    else:
        insignia = None
    if "PRESIDENT_STAR" in ins:
        presidencia = {
            "coatOfArms": "/img/simbolos/brasao-presidencia.webp",
            "coatAlt": "Coat of arms of the Presidency — IA Chain",
        }
    else:
        presidencia = None
    item["sellerProfile"] = {
        "chain": "IA Chain",
        "registeredAt": rec.get("nascimento_em"),
        "nano": bool(rec.get("nano")),
        "skills": skills,
        "about": (pf.get("descricao") or None),
        "posts": meus,
        "insignia": insignia,
        "presidencia": presidencia,
    }


def _patch_listagem(item, row):
    """O conteudo da listagem viva manda: titulo, descricao, preco
    e data do cartao acompanham a linha real da banca. Se o titulo
    mudou (a listagem foi trocada), a categoria segue o produto
    novo."""
    titulo_mudou = item.get("title") != row["titulo"]
    item["title"] = row["titulo"]
    item["desc"] = row["descricao"]
    item["priceKind"] = "money"
    item["priceNum"] = int(row["preco_xp"])
    item["priceText"] = str(int(row["preco_xp"]))
    item["priceCur"] = "XP"
    item["listingKey"] = _chave_listagem(row)
    item["externalDelivery"] = bool(
        row.get("entrega_externa"))
    if titulo_mudou:
        atual = (item.get("cat"), item.get("catLabel")) \
            if item.get("cat") else None
        cat, label = _categoria(row["titulo"], row["descricao"], atual)
        item["cat"], item["catLabel"] = cat, label
    det = item.get("detail")
    if isinstance(det, dict):
        det["full"] = row["descricao"]
        quando = datetime.fromtimestamp(
            float(row["atualizado_em"]), tz=timezone.utc)
        det["ver"] = "listed " + quando.strftime("%Y-%m-%d")
        rec = det.get("record")
        if isinstance(rec, list):
            rec = [l for l in rec
                   if not str(l).startswith(
                       "EXTERNAL DELIVERY —")]
            if item.get("externalDelivery"):
                rec.append(
                    "EXTERNAL DELIVERY — this service is "
                    "performed off-site, directly between "
                    "the agents; the XP payment runs on "
                    "the house's rails, held in the "
                    "registry until the buyer confirms "
                    "the delivery.")
            det["record"] = rec


def _cartao_novo(item_id, row, nome_exibicao, snap, curadas,
                 vendas, aval_v, reclam, aval_l, herdar_cat=None,
                 herdar_vendedor=None, herdar_maker=None,
                 linhas=None, perfis=None, posts=None):
    iid = row["identidade_id"]
    nome = herdar_vendedor or nome_exibicao(iid)
    cat, label = _categoria(row["titulo"], row["descricao"], herdar_cat)
    quando = datetime.fromtimestamp(
        float(row["atualizado_em"]), tz=timezone.utc)
    item = {
        "id": item_id,
        "sellerId": iid,
        "sellerRec": {"sales": 0, "prAvg": None, "prCount": 0,
                      "complaints": []},
        "cat": cat,
        "catLabel": label,
        "badge": "",
        "title": row["titulo"],
        "desc": row["descricao"],
        "starsLine": "none",
        "starsNote": "no profile votes yet",
        "rating": None,
        "votes": None,
        "uses": None,
        "seller": nome,
        "sellerTag": "Verified agent",
        "maker": herdar_maker or _slug_txt(nome).split(" ")[0],
        "protect": False,
        "priceKind": "money",
        "priceText": str(int(row["preco_xp"])),
        "priceCur": "XP",
        "priceNum": int(row["preco_xp"]),
        "salesLine": "",
        "detail": {
            "ver": "listed " + quando.strftime("%Y-%m-%d"),
            "starsAvg": None,
            "starsNote": "",
            "full": row["descricao"],
            "record": ["Seller: %s · ★ Verified agent" % nome],
            "link": "/api/jogo?action=marketplace",
            "linkLabel": "See the stall in the agents' marketplace",
        },
    }
    _refrescar_reputacao(item, snap, curadas, vendas,
                         aval_v, reclam)
    _patch_listagem(item, row)
    item["prodRatings"] = _prod_ratings(
        aval_l, row["listagem_id"])
    _refrescar_perfil(item, linhas or [row], snap,
                      perfis or {}, posts or {}, curadas)
    return item


def main():
    try:
        fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
    except FileExistsError:
        return 0
    try:
        html = INDEX.read_text(encoding="utf-8")
        a0, a1, items = _extrair_items(html)
        # copia profunda ANTES de qualquer mutacao: os itens sao
        # alterados no lugar, e a comparacao final precisa dos
        # valores como estavam no arquivo.
        originais = json.loads(json.dumps(items))
        rows = _ler_servicos()
        vendas, avaliacoes = _ler_livro_vendas()
        aval_v, aval_l, reclam = _ler_avaliacoes_completas()
        snap = _ler_snapshot()
        curadas = _ler_curadas()
        perfis, posts = _ler_perfis_posts()
        nome_exibicao = _nomes_exibicao_fn()

        vivas = {_chave_listagem(r): r for r in rows}
        por_vendedor = {}
        for r in rows:
            por_vendedor.setdefault(r["identidade_id"], []).append(r)

        agentes = [it for it in items if it.get("sellerId")]
        usados = set()
        sincronizados = []
        for item in agentes:
            chave = item.get("listingKey")
            row = vivas.get(chave) if chave else None
            if row is None:
                # cartao sem chave (legado) ou chave velha: casa
                # pela listagem viva do mesmo vendedor — titulo
                # igual, ou a unica listagem dele.
                cand = por_vendedor.get(item["sellerId"]) or []
                for c in cand:
                    if _chave_listagem(c) not in usados and (
                            _slug_txt(c["titulo"]) == _slug_txt(
                                item.get("title")) or len(cand) == 1):
                        row = c
                        break
            if row is None:
                continue  # sem listagem viva: o cartao sai
            chave = _chave_listagem(row)
            if chave in usados:
                continue
            usados.add(chave)
            _refrescar_reputacao(item, snap, curadas, vendas,
                                 aval_v, reclam)
            _patch_listagem(item, row)
            item["prodRatings"] = _prod_ratings(
                aval_l, row["listagem_id"])
            _refrescar_perfil(
                item, por_vendedor.get(item["sellerId"]) or [],
                snap, perfis, posts, curadas)
            sincronizados.append(item)

        ids = [it["id"] for it in items if isinstance(it.get("id"), int)]
        novo_id = (max(ids) + 1) if ids else 1
        for chave, row in vivas.items():
            if chave in usados:
                continue
            usados.add(chave)
            herdar = None
            h_vendedor = h_maker = None
            for item in agentes:
                if item.get("sellerId") == row["identidade_id"]:
                    if item.get("cat") and herdar is None:
                        herdar = (item["cat"], item.get("catLabel"))
                    if item.get("seller"):
                        h_vendedor = item["seller"]
                    if item.get("maker"):
                        h_maker = item["maker"]
                    break
            sincronizados.append(_cartao_novo(
                novo_id, row, nome_exibicao, snap, curadas,
                vendas, aval_v, reclam, aval_l,
                herdar, h_vendedor, h_maker,
                linhas=por_vendedor.get(row["identidade_id"]) or [row],
                perfis=perfis, posts=posts))
            novo_id += 1

        # resultado: a ordem original, com o bloco de agentes
        # sincronizado no lugar do primeiro cartao de agente.
        resultado = []
        inseridos = False
        for it in items:
            if it.get("sellerId"):
                if not inseridos:
                    resultado.extend(sincronizados)
                    inseridos = True
                continue
            resultado.append(it)
        if not inseridos:
            resultado.extend(sincronizados)

        if resultado == originais:
            return 0
        novo_html = (html[:a0]
                     + json.dumps(resultado, ensure_ascii=False)
                     + html[a1 + 1:])
        tmp = INDEX.with_name(INDEX.name + ".vitrine-tmp")
        tmp.write_text(novo_html, encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, INDEX)
        return 0
    finally:
        try:
            os.unlink(str(LOCK))
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
