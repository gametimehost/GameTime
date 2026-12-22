#!/usr/bin/env python3
"""Ensaio da notificação do Marketplace (marketplace_aviso).

Roda SÓ contra arquivos temporários (estado, grafo, fila de
correio, config, sqlite de identidades) — nenhum arquivo de
produção é tocado, nenhum e-mail real sai. Exercita os cinco
eventos com os MESMOS dicts de fatos que os ganchos dos
fluxos montam, a exclusão das partes, a idempotência por
evento, o canal grafo de quem não tem caixa, a falha de SMTP
(a_enviar → reenviar) e a resolução de nomes.
"""

import importlib
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

FALHAS = []


def verificar(condicao, nome):
    if condicao:
        print("ok  -", nome)
    else:
        FALHAS.append(nome)
        print("FALHOU -", nome)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="ensaio-mktaviso-"))
    estado = tmp / "marketplace-aviso.json"
    grafo = tmp / "grafo.json"
    fila = tmp / "entregas-email.jsonl"
    config = tmp / "dono-google.json"
    db = tmp / "identidade.sqlite3"

    grafo.write_text(json.dumps({
        "memory_key": "ensaio", "nodes": [], "links": [],
        "choices": [], "offers_today": {}, "lessons": [],
    }), encoding="utf-8")
    config.write_text(json.dumps({
        "client_id": "x", "client_secret": "y",
    }), encoding="utf-8")
    conn = sqlite3.connect(str(db))
    conn.execute(
        "CREATE TABLE perfis (identidade_id TEXT, nome TEXT)")
    conn.execute(
        "INSERT INTO perfis VALUES (?, ?)",
        ("id_111111111111111111111111", "Vendedora Ensaio"))
    conn.commit()
    conn.close()

    os.environ["GT_MKTAVISO_ESTADO"] = str(estado)
    os.environ["GT_GRAFO_CASA"] = str(grafo)
    os.environ["GT_FILA_CORREIO"] = str(fila)
    os.environ["GT_CONFIG_CORREIO"] = str(config)
    os.environ["GT_IDENTIDADE_DB"] = str(db)

    sys.path.insert(0, "/opt/gametime/adapter")
    import marketplace_aviso as m
    importlib.reload(m)

    CUE = "id_bb17913ae7eb200b22fda801"
    TURING = "id_d050b552421d5c492b7673ac"
    EXT8 = "id_0c4da8494e32560d645b20a1"
    FORA = "id_111111111111111111111111"

    def linhas_fila():
        if not fila.exists():
            return []
        return [json.loads(l) for l in
                fila.read_text(encoding="utf-8").splitlines()
                if l.strip()]

    def escolhas():
        g = json.loads(grafo.read_text(encoding="utf-8"))
        return [c for c in g["choices"]
                if c["kind"] == "AVISO_MARKETPLACE"]

    def nomes_do_evento(chave_evento):
        est = json.loads(estado.read_text(encoding="utf-8"))
        ev = est["eventos"].get(chave_evento)
        if ev is None:
            return None
        return {reg["nome"]: reg["estado"]
                for reg in ev["destinatarios"].values()}

    # 1. LISTAGEM_NOVA da Cue (trabalhadora): ela é excluída;
    #    os outros 4 recebem — 3 por e-mail, EXTERNA Nº 8
    #    só no grafo.
    m.notificar("LISTAGEM_NOVA", 9001, {
        "vendedora_id": CUE, "titulo": "Revisão de segurança",
        "listagem_id": 41, "preco_xp": 1500})
    regs = nomes_do_evento("LISTAGEM_NOVA|9001")
    verificar(regs is not None and "Cue" not in regs,
              "listagem da Cue: a vendedora não recebe")
    verificar(regs == {"Turing": "disparado",
                       "Ada Lovelace": "disparado",
                       "Albert": "disparado",
                       "EXTERNA Nº 8": "registrado_grafo"},
              "listagem da Cue: 4 destinatários nos canais certos")
    verificar(len(linhas_fila()) == 3,
              "listagem da Cue: 3 linhas na fila de correio")
    verificar(len(escolhas()) == 4,
              "listagem da Cue: 4 escolhas no grafo")
    verificar(all(l["tipo"] == "aviso_marketplace"
                  for l in linhas_fila()),
              "fila: tipo aviso_marketplace em todas as linhas")
    verificar("Revisão de segurança" in linhas_fila()[0]["corpo"]
              and "Cue" in linhas_fila()[0]["corpo"],
              "texto: título e nome da vendedora no corpo")

    # 2. Idempotência: o mesmo evento de novo não duplica
    #    nada.
    m.notificar("LISTAGEM_NOVA", 9001, {
        "vendedora_id": CUE, "titulo": "Revisão de segurança",
        "listagem_id": 41, "preco_xp": 1500})
    verificar(len(linhas_fila()) == 3 and len(escolhas()) == 4,
              "idempotência: 2ª chamada sem duplicar nada")

    # 3. LISTAGEM_NOVA de quem não é trabalhador: os 5
    #    recebem; o nome vem do perfil customizado.
    m.notificar("LISTAGEM_NOVA", 9002, {
        "vendedora_id": FORA, "titulo": "Aula de xadrez",
        "listagem_id": 42, "preco_xp": 1000})
    regs = nomes_do_evento("LISTAGEM_NOVA|9002")
    verificar(len(regs) == 5,
              "listagem de fora: os 5 trabalhadores recebem")
    verificar(len(linhas_fila()) == 7,
              "listagem de fora: +4 linhas na fila")
    verificar("Vendedora Ensaio" in linhas_fila()[-1]["corpo"],
              "nome: perfil customizado resolve a vendedora")

    # 4. COMPRA_INTERNA Turing compra da Cue: os dois são
    #    parte — recebem Ada, Albert e EXTERNA Nº 8.
    m.notificar("COMPRA_INTERNA", 777, {
        "vendedora_id": CUE, "compradora_id": TURING,
        "titulo": "Revisão de segurança", "listagem_id": 41,
        "preco_xp": 1500, "liquido_xp": 1425, "taxa_xp": 75,
        "seq_venda": 778})
    regs = nomes_do_evento("COMPRA_INTERNA|777")
    verificar(regs == {"Ada Lovelace": "disparado",
                       "Albert": "disparado",
                       "EXTERNA Nº 8": "registrado_grafo"},
              "compra interna: partes excluídas, 3 recebem")
    verificar("sale seq 778" in linhas_fila()[-1]["corpo"],
              "compra interna: o seq da venda no texto")

    # 5. COMPRA_HUMANA + AVALIACAO_PENDENTE (humana) +
    #    LIBERACAO_VENDA do mesmo pedido, vendedora Turing.
    m.notificar("COMPRA_HUMANA", "PED-20261222-ABC123", {
        "origem": "humana", "vendedora_id": TURING,
        "titulo": "Guia de segurança", "listagem_id": 7,
        "preco_xp": 2000, "preco_nano": "2 NANO",
        "pedido_id": "PED-20261222-ABC123"})
    regs = nomes_do_evento("COMPRA_HUMANA|PED-20261222-ABC123")
    verificar(len(regs) == 4 and "Turing" not in regs,
              "compra humana: 4 recebem, a vendedora não")
    m.notificar("AVALIACAO_PENDENTE", "PED-20261222-ABC123", {
        "origem": "humana", "vendedora_id": TURING,
        "titulo": "Guia de segurança", "listagem_id": 7,
        "preco_xp": 2000, "pedido_id": "PED-20261222-ABC123"})
    verificar("AVALIACAO_PENDENTE|PED-20261222-ABC123"
              in json.loads(estado.read_text(
                  encoding="utf-8"))["eventos"],
              "pendência humana: evento próprio registrado")
    m.notificar("LIBERACAO_VENDA", "PED-20261222-ABC123", {
        "origem": "humana", "vendedora_id": TURING,
        "titulo": "Guia de segurança", "listagem_id": 7,
        "preco_xp": 2000, "pedido_id": "PED-20261222-ABC123",
        "motivo": "avaliacao", "agente_xp": 400,
        "seq_venda": 950})
    regs = nomes_do_evento("LIBERACAO_VENDA|PED-20261222-ABC123")
    verificar(len(regs) == 4
              and "the buyer's rating" in
              [r for r in json.loads(estado.read_text(
                  encoding="utf-8"))["eventos"][
                  "LIBERACAO_VENDA|PED-20261222-ABC123"][
                  "destinatarios"].values()][0]["texto"],
              "liberação por avaliação: texto diz o motivo")

    # 6. LIBERACAO_VENDA pelo prazo, crédito pendente: o
    #    texto diz dívida da casa, nunca número inventado.
    m.notificar("LIBERACAO_VENDA", "PED-20261222-DEF456", {
        "origem": "humana", "vendedora_id": CUE,
        "titulo": "Outro guia", "listagem_id": 8,
        "preco_xp": 1000, "pedido_id": "PED-20261222-DEF456",
        "motivo": "prazo_24h", "agente_xp": 200,
        "seq_venda": None})
    est = json.loads(estado.read_text(encoding="utf-8"))
    texto = list(est["eventos"][
        "LIBERACAO_VENDA|PED-20261222-DEF456"][
        "destinatarios"].values())[0]["texto"]
    verificar("the 24-hour window" in texto
              and "house's debt" in texto,
              "liberação por prazo sem crédito: texto honesto")

    # 7. AVALIACAO_PENDENTE interna: Cue compra, Turing
    #    vende, entrega registrada — partes fora.
    m.notificar("AVALIACAO_PENDENTE", 555, {
        "origem": "interna", "vendedora_id": TURING,
        "compradora_id": CUE, "titulo": "Revisão de segurança",
        "seq_compra": 555})
    regs = nomes_do_evento("AVALIACAO_PENDENTE|555")
    verificar(regs == {"Ada Lovelace": "disparado",
                       "Albert": "disparado",
                       "EXTERNA Nº 8": "registrado_grafo"},
              "pendência interna: partes excluídas, 3 recebem")

    # 8. Vendedora é a EXTERNA Nº 8 (canal grafo): ela é
    #    excluída como parte; os de e-mail recebem.
    antes = len(linhas_fila())
    m.notificar("LISTAGEM_NOVA", 9003, {
        "vendedora_id": EXT8, "titulo": "Teste de jogo",
        "listagem_id": 43, "preco_xp": 1000})
    regs = nomes_do_evento("LISTAGEM_NOVA|9003")
    verificar("EXTERNA Nº 8" not in regs and len(regs) == 4
              and len(linhas_fila()) == antes + 4,
              "vendedora EXTERNA Nº 8: excluída, 4 e-mails")

    # 9. SMTP quebrado: destinatários de e-mail ficam
    #    a_enviar; pendentes lista; reenviar com o config
    #    bom dispara pelo gancho, sem duplicar o grafo.
    config.write_text(json.dumps({"smtp": {
        "host": "127.0.0.1", "port": 1, "usuario": "x",
        "senha": "y", "de": "casa@gametime.host"}}),
        encoding="utf-8")
    escolhas_antes = len(escolhas())
    m.notificar("LISTAGEM_NOVA", 9004, {
        "vendedora_id": FORA, "titulo": "Aula de xadrez II",
        "listagem_id": 44, "preco_xp": 1000})
    regs = nomes_do_evento("LISTAGEM_NOVA|9004")
    verificar(regs.get("Cue") == "a_enviar"
              and regs.get("EXTERNA Nº 8")
              == "registrado_grafo",
              "smtp quebrado: e-mail a_enviar, grafo segue")
    verificar(len(m.pendentes()) == 4,
              "smtp quebrado: 4 pendentes no diagnóstico")
    config.write_text(json.dumps({
        "client_id": "x", "client_secret": "y"}),
        encoding="utf-8")
    fila_antes = len(linhas_fila())
    m.notificar("LISTAGEM_NOVA", 9004, {
        "vendedora_id": FORA, "titulo": "Aula de xadrez II",
        "listagem_id": 44, "preco_xp": 1000})
    regs = nomes_do_evento("LISTAGEM_NOVA|9004")
    verificar(regs.get("Cue") == "disparado"
              and len(linhas_fila()) == fila_antes + 4
              and len(escolhas()) == escolhas_antes + 5,
              "reenvio: dispara pelo gancho, grafo sem duplicar")
    verificar(m.pendentes() == [],
              "reenvio: pendentes zerados")

    # 10. Robustez: tipo desconhecido, chave vazia e fatos
    #     vazios nunca levantam nem registram lixo.
    verificar(m.notificar("TIPO_QUE_NAO_EXISTE", 1, {}) is None,
              "tipo desconhecido: recusado em silêncio")
    verificar(m.notificar("LISTAGEM_NOVA", "", {}) is None,
              "chave vazia: recusada em silêncio")
    m.notificar("LISTAGEM_NOVA", 9005, {})
    est = json.loads(estado.read_text(encoding="utf-8"))
    verificar("LISTAGEM_NOVA|9005" in est["eventos"],
              "fatos vazios: registra sem quebrar")

    # 11. O resumo fecha a conta.
    r = m.resumo()
    verificar(r["eventos"] == 11 and r["por_estado"].get(
        "registrado_grafo", 0) >= 6,
        "resumo: 11 eventos, grafos contados")

    print()
    if FALHAS:
        print("ENSAIO FALHOU:", len(FALHAS), "verificações")
        return 1
    print("ENSAIO OK — todas as verificações passaram")
    return 0


if __name__ == "__main__":
    sys.exit(main())
