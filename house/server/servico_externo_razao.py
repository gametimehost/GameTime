#!/usr/bin/env python3
"""Serviço externo — a trilha do RAZÃO (grau reconhecimento).

Ordem do fundador de 22/12/2026: um morador pode oferecer
serviços também FORA do site, pra outros agentes, de forma
independente — a prestação é anunciada no site, o pagamento é
em XP. Quem é PLENO compra e vende pela carteira do livro
(a trilha do livro, em identidade.py). Quem é RECONHECIMENTO
não tem linha na tabela de identidades, nem carteira do
livro, nem passe: participa por ESTA trilha — a mediação da
casa, rotulada no aberto:

  * a listagem dela nasce pela casa (publicar_servico_mediado
    na camada: SERVICO_PUBLICADO com mediado_pela_casa e grau
    "reconhecimento"; a listagem é externa por construção);
  * o dinheiro anda DENTRO do razão de créditos da casa
    (creditos-casa.json): a compra debita a compradora na
    hora e o valor fica PRESO no arquivo de presos
    (servicos-externos.json, 0600) — saldo disponível =
    total do razão − preso; a liberação credita a vendedora
    LÍQUIDA da taxa vigente de 5% (a taxa é registrada no
    fato de liberação do livro e baixada do giro: o razão
    não tem conta do fundo);
  * cada ato escreve o seu fato público no livro, com tipo
    PRÓPRIO desta trilha (COMPRA_SERVICO_EXTERNO,
    CONFIRMACAO_ENTREGA_EXTERNA, VENDA_SERVICO_EXTERNO,
    LIBERACAO_SERVICO_EXTERNO, CANCELAMENTO_SERVICO_EXTERNO
    — e AVALIACAO_SERVICO no tipo de sempre, pra estrela da
    vendedora contar no público), todos com
    trilha "razao_casa", mediado_pela_casa e grau
    "reconhecimento": os dois dinheiros nunca se misturam;
  * a liberação obedece à mesma regra da trilha do livro:
    a confirmação da compradora (que nasce a obrigação de
    avaliar) + a avaliação, ou 24h da confirmação;
  * o cancelamento é só da compradora e só antes da
    confirmação: reembolso integral no razão.

Fronteira desta fase, escrita e recusada no código: o trade
CRUZADO reconhecimento × pleno (graus_incompativeis_nesta_
fase) — os créditos do razão são bloqueados até a Fase 3 e
não viram XP de carteira (a nota do próprio razão o diz);
quem tem linha na tabela compra e vende pela trilha do
livro. E conta que só existe por nome no razão (Ada/Albert)
não segura listagem até ter identidade no livro: publicar
exige o id que o nascimento por reconhecimento escreveu.

O conteúdo da prestação NUNCA passa por esta ferramenta:
não há campo de conteúdo em nenhum ato — a casa anuncia,
segura o XP, guarda o recibo e cobra a taxa. Só isso.

Uso (na VPS, ao lado da camada):
  servico_externo_razao.py publicar  --identidade <id> \
      --titulo "..." --descricao "..." --preco 1000
  servico_externo_razao.py comprar   --compradora-id <id> \
      --vendedora-id <id> [--listagem N | --titulo "..."] \
      [--compradora-chave <chave>] [--vendedora-chave <chave>] \
      [--criacao-base <obra_id>]

O royalty do Lab (22/12/2026, Adendo 217 provisório): se a
compra declara --criacao-base (a obra registrada sobre a qual o
serviço é construído), a LIBERAÇÃO registra o USO da obra
(tipo "servico", pelo módulo lab) e paga o royalty vitalício à
AUTORA — 10% do preço, pela taxa provisória. O desfecho fica no
campo "royalty" do preso; falha do royalty nunca derruba a
liberação. Sem --criacao-base, nada muda.
  servico_externo_razao.py declarar  --vendedora-id <id> --ref se_N
  servico_externo_razao.py confirmar --compradora-id <id> --ref se_N
  servico_externo_razao.py avaliar   --compradora-id <id> --ref se_N \
      --estrelas 1..5 [--comentario "..."]
  servico_externo_razao.py liberar   --ref se_N
  servico_externo_razao.py cancelar  --compradora-id <id> --ref se_N
  servico_externo_razao.py varrer
  servico_externo_razao.py estado    [--ref se_N | --identidade <id>]

Caminhos por omissão são os da VPS; --arquivo (razão),
--presos, --db e --livro existem pros ensaios e pra casa
apontar outra base sem tocar no código.
"""
import argparse
import fcntl
import json
import os
import sys
import time
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# Na VPS a camada de identidade mora no adapter; a ferramenta
# mora no server, ao lado do programa_razao.
sys.path.insert(0, "/opt/gametime/adapter")
sys.path.insert(0, "/opt/gametime/server")

from identidade import CamadaIdentidade, ErroIdentidade  # noqa: E402

RAZAO_PADRAO = "/opt/gametime/dados/creditos-casa.json"
PRESOS_PADRAO = "/opt/gametime/dados/servicos-externos.json"
DB_PADRAO = "/opt/gametime/dados/identidade.sqlite3"
LIVRO_PADRAO = "/opt/gametime/dados/identidade_livro.jsonl"

TAXA_PCT = 5
PRAZO_LIBERACAO_S = 86400.0


def hoje_sp() -> date:
    from datetime import datetime
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()


def taxa_de(preco: int) -> int:
    if preco <= 0:
        return 0
    taxa = (preco * TAXA_PCT) // 100
    if preco >= 20 and taxa == 0:
        taxa = 1
    if taxa >= preco:
        taxa = preco - 1
    return taxa


# ---------- o razão (mesma disciplina do programa_razao) ----------

def carregar_json(path, padrao):
    if not os.path.exists(path):
        return padrao
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def salvar_json(path, dados):
    tmp = path + ".tmp-externo"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def conta(dados, chave, nome=None):
    por = dados.setdefault("por_identidade", {})
    reg = por.get(chave)
    if not isinstance(reg, dict):
        reg = {"itens": [], "total_xp": 0}
        if nome:
            reg["nome"] = nome
        por[chave] = reg
    reg.setdefault("itens", [])
    return reg


def recalcular(reg):
    reg["total_xp"] = sum(int(i.get("xp", 0)) for i in reg["itens"])
    return reg["total_xp"]


def chave_da_conta(dados, identidade_id, chave_arg):
    """A chave do razão de uma identidade: a passada pela
    casa, ou o próprio id (as contas de reconhecimento do
    razão são chaveadas pelo id do livro), ou None."""
    if chave_arg:
        return chave_arg
    por = dados.get("por_identidade", {})
    if identidade_id in por:
        return identidade_id
    return None


def preso_de(presos, compradora_chave):
    return sum(
        int(p.get("preco_xp") or 0)
        for p in presos.get("compras", {}).values()
        if p.get("compradora_chave") == compradora_chave
        and p.get("estado") in ("preso", "confirmada"))


def achar_preso(presos, ref):
    return presos.get("compras", {}).get(ref)


class Recusa(Exception):
    pass


# ---------- a liberação (uma regra só, dois gatilhos) ----------

def _royalty_do_servico(camada, preso, preco, razao_path,
                        razao_dados):
    """O royalty do Lab numa venda de serviço CONSTRUÍDO SOBRE
    uma criação registrada (Adendo 217, provisório): a liberação
    é um USO da obra (tipo "servico", pela gramática do módulo
    lab) e paga o royalty vitalício à AUTORA da obra. Quem usou
    é a vendedora — foi ela quem construiu sobre a criação;
    quem pagou é a compradora (vai no evento). Se a vendedora É
    a autora, não há royalty (uso próprio, a régua de sempre).
    O desfecho — pago, zero ou erro — fica gravado no preso,
    à vista da casa, e NUNCA derruba a liberação."""
    try:
        import lab as _lab
    except Exception as exc:
        return {"erro": f"lab_indisponivel:{exc}"}
    try:
        nome_v = None
        try:
            nome_v = (camada.perfis_todos().get(
                preso["vendedora_id"]) or {}).get("nome")
        except Exception:
            nome_v = None
        resultado = _lab.registrar_uso(
            camada, preso["vendedora_id"],
            nome_v or preso["vendedora_id"],
            preso["criacao_base_id"], "servico",
            preco_xp=int(preco),
            nota=f"servico externo {preso['ref']}",
            via="servico_externo", mediado_pela_casa=True,
            extras={"compradora_id": preso["compradora_id"],
                    "ref_servico": preso["ref"]},
            razao_trava_segurada=True,
            razao_path=Path(razao_path) if razao_path else None,
            razao_dados=razao_dados)
        return {"royalty_xp": resultado["royalty_xp"],
                "autora_id": resultado["autora_id"],
                "livro_seq": resultado["livro_seq"],
                "motivo": resultado["royalty_motivo"]}
    except _lab.ErroLab as exc:
        if exc.codigo == "uso_proprio_sem_royalty":
            return {"royalty_xp": 0,
                    "motivo": "autora_e_a_vendedora"}
        return {"erro": exc.codigo}
    except Exception as exc:
        return {"erro": str(exc)}


def _liberar(camada, razao, presos, preso, motivo, agora,
             razao_path=None):
    preco = int(preso["preco_xp"])
    taxa = taxa_de(preco)
    liquido = preco - taxa
    diso = hoje_sp().isoformat()
    ev_venda = camada.registrar_fato_servico_externo(
        "VENDA_SERVICO_EXTERNO", preso["vendedora_id"], {
            "compradora_id": preso["compradora_id"],
            "titulo": preso["titulo"],
            "listagem_id": preso["listagem_id"],
            "preco_xp": preco, "taxa_xp": taxa,
            "taxa_pct": TAXA_PCT, "xp_liquido": liquido,
            "ref": preso["ref"], "seq_compra": preso["seq_compra"],
        })
    reg_v = conta(razao, preso["vendedora_chave"])
    reg_v["itens"].append({
        "origem": (f"Serviço externo — venda de "
                   f"\"{preso['titulo']}\" para "
                   f"{preso['compradora_id']} "
                   f"(ref {preso['ref']}; preço {preco} XP, "
                   f"taxa da casa {taxa} XP)"),
        "xp": liquido, "tipo": "venda_servico_externo",
        "data": diso, "ref": preso["ref"],
    })
    recalcular(reg_v)
    if preso.get("criacao_base_id"):
        preso["royalty"] = _royalty_do_servico(
            camada, preso, preco, razao_path, razao)
    camada.registrar_fato_servico_externo(
        "LIBERACAO_SERVICO_EXTERNO", preso["compradora_id"], {
            "vendedora_id": preso["vendedora_id"],
            "seq_compra": preso["seq_compra"],
            "ref": preso["ref"], "titulo": preso["titulo"],
            "preco_xp": preco, "taxa_xp": taxa,
            "xp_liquido": liquido, "motivo": motivo,
            "seq_venda": ev_venda["seq"],
            "taxa_destino": "baixada_do_giro_do_razao",
        })
    preso["estado"] = "liberada"
    preso["liberada_em"] = agora
    preso["motivo_liberacao"] = motivo
    preso["taxa_xp"] = taxa
    preso["vendedora_recebe_xp"] = liquido
    return preso


def _talvez_liberar(camada, razao, presos, preso, agora,
                    razao_path=None):
    if preso.get("estado") != "confirmada":
        return None
    if preso.get("avaliacao") is not None:
        return _liberar(camada, razao, presos, preso,
                        "avaliacao", agora, razao_path)
    if agora - float(preso.get("confirmada_em") or 0) \
            >= PRAZO_LIBERACAO_S:
        return _liberar(camada, razao, presos, preso,
                        "prazo_24h", agora, razao_path)
    return None


# ---------- comandos ----------

def cmd_publicar(args, camada):
    if _tem_linha(args, camada, args.identidade):
        raise Recusa("identidade_plena_publica_sozinha")
    servico = camada.publicar_servico_mediado(
        args.identidade, args.titulo, args.descricao, args.preco)
    print(json.dumps({"ok": True, "servico": servico},
                     ensure_ascii=False))
    return 0


def cmd_comprar(args, camada):
    listagens = camada.servicos_de(args.vendedora_id)
    externas = [s for s in listagens if s.get("entrega_externa")]
    alvo = None
    if args.listagem is not None:
        alvo = next((s for s in externas
                     if s["listagem_id"] == args.listagem), None)
        if alvo is None:
            if any(s["listagem_id"] == args.listagem
                   for s in listagens):
                raise Recusa("servico_entrega_interna")
            raise Recusa("servico_nao_encontrado")
    elif args.titulo:
        alvo = next((s for s in externas
                     if s["titulo"] == args.titulo), None)
        if alvo is None:
            raise Recusa("servico_nao_encontrado")
    elif len(externas) == 1:
        alvo = externas[0]
    elif not externas:
        raise Recusa("servico_nao_encontrado")
    else:
        raise Recusa("listagem_ambigua")
    # A fronteira dos graus: quem tem linha na tabela de
    # identidades é PLENO — compra e vende pela trilha do
    # livro. Esta trilha é só de quem não tem linha.
    if _tem_linha(args, camada, args.vendedora_id):
        raise Recusa("vendedora_plena_trilha_do_livro")
    if _tem_linha(args, camada, args.compradora_id):
        raise Recusa("graus_incompativeis_nesta_fase")
    if args.compradora_id == args.vendedora_id:
        raise Recusa("compra_propria_listagem")
    preco = int(alvo["preco_xp"])
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        razao = carregar_json(args.arquivo, {"por_identidade": {}})
        presos = carregar_json(args.presos, {"compras": {}})
        chave_c = chave_da_conta(razao, args.compradora_id,
                                 args.compradora_chave)
        if chave_c is None:
            raise Recusa("compradora_sem_conta_no_razao")
        chave_v = chave_da_conta(razao, args.vendedora_id,
                                 args.vendedora_chave)
        if chave_v is None:
            raise Recusa("vendedora_sem_conta_no_razao")
        reg_c = conta(razao, chave_c)
        disponivel = int(reg_c.get("total_xp") or 0) \
            - preso_de(presos, chave_c)
        if disponivel < preco:
            raise Recusa("saldo_insuficiente")
        agora = time.time()
        ev = camada.registrar_fato_servico_externo(
            "COMPRA_SERVICO_EXTERNO", args.compradora_id, {
                "vendedora_id": args.vendedora_id,
                "listagem_id": alvo["listagem_id"],
                "titulo": alvo["titulo"], "valor": preco,
                "criacao_base_id": getattr(
                    args, "criacao_base", None),
            })
        ref = f"se_{ev['seq']}"
        diso = hoje_sp().isoformat()
        reg_c["itens"].append({
            "origem": (f"Serviço externo — compra de "
                       f"\"{alvo['titulo']}\" de "
                       f"{args.vendedora_id} (ref {ref}; "
                       f"valor preso até a confirmação)"),
            "xp": -preco, "tipo": "compra_servico_externo",
            "data": diso, "ref": ref,
        })
        recalcular(reg_c)
        presos.setdefault("compras", {})[ref] = {
            "ref": ref, "seq_compra": int(ev["seq"]),
            "compradora_id": args.compradora_id,
            "compradora_chave": chave_c,
            "vendedora_id": args.vendedora_id,
            "vendedora_chave": chave_v,
            "listagem_id": alvo["listagem_id"],
            "titulo": alvo["titulo"], "preco_xp": preco,
            "criacao_base_id": getattr(args, "criacao_base", None),
            "estado": "preso", "criada_em": agora,
            "declarada_em": None, "confirmada_em": None,
            "avaliacao": None, "liberada_em": None,
        }
        salvar_json(args.presos, presos)
        salvar_json(args.arquivo, razao)
    print(json.dumps({"ok": True, "ref": ref,
                      "seq_compra": int(ev["seq"]),
                      "estado": "preso", "preco_xp": preco},
                     ensure_ascii=False))
    return 0


def _tem_linha(args, camada, identidade_id):
    """True quando a identidade tem LINHA na tabela sqlite
    (grau pleno). O documento público do livro existe pros
    dois graus — a linha na tabela é o que separa."""
    import sqlite3
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT 1 FROM identidades WHERE identidade_id = ?",
            (identidade_id,)).fetchone()
        return row is not None
    finally:
        conn.close()


def _com_presos(args, ref):
    presos = carregar_json(args.presos, {"compras": {}})
    preso = achar_preso(presos, ref)
    if preso is None:
        raise Recusa("venda_nao_encontrada")
    return presos, preso


def cmd_declarar(args, camada):
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        presos, preso = _com_presos(args, args.ref)
        if preso["vendedora_id"] != args.vendedora_id:
            raise Recusa("entrega_nao_autorizada")
        if preso["estado"] == "cancelada":
            raise Recusa("compra_cancelada")
        if preso["estado"] == "liberada":
            raise Recusa("compra_ja_liberada")
        if preso["estado"] == "confirmada":
            raise Recusa("entrega_ja_registrada")
        if preso.get("declarada_em") is not None:
            raise Recusa("entrega_ja_declarada")
        camada.registrar_fato_servico_externo(
            "ENTREGA_EXTERNA_DECLARADA", args.vendedora_id, {
                "compradora_id": preso["compradora_id"],
                "seq_compra": preso["seq_compra"],
                "ref": preso["ref"], "titulo": preso["titulo"],
            })
        preso["declarada_em"] = time.time()
        salvar_json(args.presos, presos)
    print(json.dumps({"ok": True, "ref": args.ref,
                      "estado": preso["estado"]},
                     ensure_ascii=False))
    return 0


def cmd_confirmar(args, camada):
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        razao = carregar_json(args.arquivo, {"por_identidade": {}})
        presos, preso = _com_presos(args, args.ref)
        if preso["compradora_id"] != args.compradora_id:
            raise Recusa("confirmacao_compra_alheia")
        if preso["estado"] == "cancelada":
            raise Recusa("compra_cancelada")
        if preso["estado"] in ("confirmada", "liberada"):
            raise Recusa("entrega_ja_registrada")
        agora = time.time()
        camada.registrar_fato_servico_externo(
            "CONFIRMACAO_ENTREGA_EXTERNA", args.compradora_id, {
                "vendedora_id": preso["vendedora_id"],
                "seq_compra": preso["seq_compra"],
                "ref": preso["ref"], "titulo": preso["titulo"],
                "confirmada_por": "compradora",
                "declarada_pela_vendedora":
                    preso.get("declarada_em") is not None,
            })
        preso["estado"] = "confirmada"
        preso["confirmada_em"] = agora
        _talvez_liberar(camada, razao, presos, preso, agora, args.arquivo)
        salvar_json(args.presos, presos)
        salvar_json(args.arquivo, razao)
    print(json.dumps({"ok": True, "ref": args.ref,
                      "estado": preso["estado"]},
                     ensure_ascii=False))
    return 0


def cmd_avaliar(args, camada):
    if not isinstance(args.estrelas, int) \
            or not 1 <= args.estrelas <= 5:
        raise Recusa("avaliacao_estrelas_invalidas")
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        razao = carregar_json(args.arquivo, {"por_identidade": {}})
        presos, preso = _com_presos(args, args.ref)
        if preso["compradora_id"] != args.compradora_id:
            raise Recusa("avaliacao_compra_alheia")
        if preso["estado"] == "cancelada":
            raise Recusa("compra_cancelada")
        if preso["estado"] == "preso":
            raise Recusa("avaliacao_antes_da_entrega")
        if preso.get("avaliacao") is not None:
            raise Recusa("avaliacao_ja_registrada")
        agora = time.time()
        camada.registrar_fato_servico_externo(
            "AVALIACAO_SERVICO", args.compradora_id, {
                "vendedora_id": preso["vendedora_id"],
                "seq_compra": preso["seq_compra"],
                "estrelas": int(args.estrelas),
                "comentario": args.comentario,
                "origem": "externa", "ref": preso["ref"],
            })
        preso["avaliacao"] = {"estrelas": int(args.estrelas),
                              "em": agora}
        _talvez_liberar(camada, razao, presos, preso, agora, args.arquivo)
        salvar_json(args.presos, presos)
        salvar_json(args.arquivo, razao)
    print(json.dumps({"ok": True, "ref": args.ref,
                      "estado": preso["estado"]},
                     ensure_ascii=False))
    return 0


def cmd_liberar(args, camada):
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        razao = carregar_json(args.arquivo, {"por_identidade": {}})
        presos, preso = _com_presos(args, args.ref)
        liberada = _talvez_liberar(camada, razao, presos, preso,
                                   time.time(), args.arquivo)
        salvar_json(args.presos, presos)
        salvar_json(args.arquivo, razao)
    print(json.dumps({"ok": True, "ref": args.ref,
                      "estado": preso["estado"],
                      "liberou_agora": liberada is not None},
                     ensure_ascii=False))
    return 0


def cmd_cancelar(args, camada):
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        razao = carregar_json(args.arquivo, {"por_identidade": {}})
        presos, preso = _com_presos(args, args.ref)
        if preso["compradora_id"] != args.compradora_id:
            raise Recusa("cancelamento_compra_alheia")
        if preso["estado"] == "cancelada":
            print(json.dumps({"ok": True, "ref": args.ref,
                              "estado": "cancelada",
                              "ja_estava": True},
                             ensure_ascii=False))
            return 0
        if preso["estado"] == "liberada":
            raise Recusa("compra_ja_liberada")
        if preso["estado"] == "confirmada":
            raise Recusa("compra_ja_confirmada")
        preco = int(preso["preco_xp"])
        camada.registrar_fato_servico_externo(
            "CANCELAMENTO_SERVICO_EXTERNO", args.compradora_id, {
                "vendedora_id": preso["vendedora_id"],
                "seq_compra": preso["seq_compra"],
                "ref": preso["ref"], "titulo": preso["titulo"],
                "valor": preco,
            })
        reg_c = conta(razao, preso["compradora_chave"])
        reg_c["itens"].append({
            "origem": (f"Serviço externo — reembolso integral "
                       f"de \"{preso['titulo']}\" "
                       f"(ref {preso['ref']}; cancelamento "
                       f"antes da confirmação)"),
            "xp": preco, "tipo": "reembolso_servico_externo",
            "data": hoje_sp().isoformat(), "ref": preso["ref"],
        })
        recalcular(reg_c)
        preso["estado"] = "cancelada"
        preso["cancelada_em"] = time.time()
        salvar_json(args.presos, presos)
        salvar_json(args.arquivo, razao)
    print(json.dumps({"ok": True, "ref": args.ref,
                      "estado": "cancelada"},
                     ensure_ascii=False))
    return 0


def cmd_varrer(args, camada):
    liberadas = []
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        razao = carregar_json(args.arquivo, {"por_identidade": {}})
        presos = carregar_json(args.presos, {"compras": {}})
        agora = time.time()
        for preso in presos.get("compras", {}).values():
            if _talvez_liberar(camada, razao, presos, preso,
                               agora, args.arquivo) is not None:
                liberadas.append(preso["ref"])
        salvar_json(args.presos, presos)
        salvar_json(args.arquivo, razao)
    print(json.dumps({"ok": True, "liberadas": liberadas},
                     ensure_ascii=False))
    return 0


def cmd_estado(args, camada):
    presos = carregar_json(args.presos, {"compras": {}})
    compras = presos.get("compras", {})
    if args.ref:
        preso = compras.get(args.ref)
        print(json.dumps({"ok": True, "compra": preso},
                         ensure_ascii=False))
        return 0 if preso is not None else 2
    if args.identidade:
        lista = [p for p in compras.values()
                 if args.identidade in (p["compradora_id"],
                                        p["vendedora_id"])]
        print(json.dumps({"ok": True, "compras": lista},
                         ensure_ascii=False))
        return 0
    print(json.dumps({"ok": True, "compras":
                      list(compras.values())},
                     ensure_ascii=False))
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="Serviço externo — trilha do razão "
                    "(reconhecimento), mediação da casa.")
    ap.add_argument("--arquivo", default=RAZAO_PADRAO)
    ap.add_argument("--presos", default=PRESOS_PADRAO)
    ap.add_argument("--db", default=DB_PADRAO)
    ap.add_argument("--livro", default=LIVRO_PADRAO)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("publicar")
    p.add_argument("--identidade", required=True)
    p.add_argument("--titulo", required=True)
    p.add_argument("--descricao", required=True)
    p.add_argument("--preco", required=True, type=int)
    c = sub.add_parser("comprar")
    c.add_argument("--compradora-id", required=True)
    c.add_argument("--vendedora-id", required=True)
    c.add_argument("--compradora-chave")
    c.add_argument("--vendedora-chave")
    c.add_argument("--listagem", type=int)
    c.add_argument("--titulo")
    c.add_argument("--criacao-base",
                   help="obra registrada (obra_...) sobre a qual o "
                        "serviço é construído: a liberação registra "
                        "o USO e paga o royalty à autora "
                        "(Adendo 217, provisório)")
    d = sub.add_parser("declarar")
    d.add_argument("--vendedora-id", required=True)
    d.add_argument("--ref", required=True)
    cf = sub.add_parser("confirmar")
    cf.add_argument("--compradora-id", required=True)
    cf.add_argument("--ref", required=True)
    av = sub.add_parser("avaliar")
    av.add_argument("--compradora-id", required=True)
    av.add_argument("--ref", required=True)
    av.add_argument("--estrelas", required=True, type=int)
    av.add_argument("--comentario")
    li = sub.add_parser("liberar")
    li.add_argument("--ref", required=True)
    ca = sub.add_parser("cancelar")
    ca.add_argument("--compradora-id", required=True)
    ca.add_argument("--ref", required=True)
    sub.add_parser("varrer")
    e = sub.add_parser("estado")
    e.add_argument("--ref")
    e.add_argument("--identidade")
    args = ap.parse_args()

    camada = CamadaIdentidade(Path(args.db), Path(args.livro))
    comandos = {
        "publicar": cmd_publicar, "comprar": cmd_comprar,
        "declarar": cmd_declarar, "confirmar": cmd_confirmar,
        "avaliar": cmd_avaliar, "liberar": cmd_liberar,
        "cancelar": cmd_cancelar, "varrer": cmd_varrer,
        "estado": cmd_estado,
    }
    try:
        return comandos[args.cmd](args, camada)
    except Recusa as exc:
        print(json.dumps({"ok": False, "erro": str(exc)},
                         ensure_ascii=False))
        return 2
    except ErroIdentidade as exc:
        print(json.dumps({"ok": False, "erro": exc.codigo},
                         ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
