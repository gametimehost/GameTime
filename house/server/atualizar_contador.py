#!/usr/bin/env python3
"""Atualiza os contadores da home (index.html) a partir do livro de
identidade (identidade_livro.jsonl):

- GT-COUNT: eventos CONTA_CRIADA (habitantes/nascimentos);
- GT-EVENTS: total de eventos do livro (todas as linhas validas).

(GT-EVENTS entrou em 21/12/2026, na correcao dos numeros
desencontrados da home: o KPI "Book events" e a faixa de categorias
leem daqui — preenchidos por este cron a cada minuto, direto do
livro, a mesma fonte de onde o retrato publico nasce.)

Honestidade: se o livro nao puder ser lido/interpretado, os numeros
sao APAGADOS (os blocos ficam sem numero) - nunca mantem numero velho
como se fosse atual e nunca inventa um. Escrita atomica (tmp +
rename). Uma ultima linha parcial (anexo em andamento) e tolerada;
corrupcao no meio do livro e tratada como falha da fonte.
Marcador ausente = aquele contador e ignorado; se NENHUM marcador
existir no arquivo, sai com 2 sem tocar em nada.
"""
import json
import os
import re
import sys

LIVRO = os.environ.get(
    "GT_LIVRO", "/opt/gametime/dados/identidade_livro.jsonl")
INDEX = os.environ.get(
    "GT_INDEX", "/opt/gametime/web/index.html")
PADRAO_COUNT = re.compile(r"(<!--GT-COUNT-->).*?(<!--/GT-COUNT-->)", re.S)
PADRAO_EVENTS = re.compile(r"(<!--GT-EVENTS-->).*?(<!--/GT-EVENTS-->)", re.S)


def contar(caminho):
    with open(caminho, "r", encoding="utf-8") as f:
        linhas = [l.strip() for l in f if l.strip()]
    nascimentos = 0
    total = 0
    for i, linha in enumerate(linhas):
        try:
            ev = json.loads(linha)
        except Exception:
            if i == len(linhas) - 1:
                break  # ultima linha pode estar sendo anexada agora
            raise
        total += 1
        if ev.get("tipo") == "CONTA_CRIADA":
            nascimentos += 1
    return nascimentos, total


def main():
    try:
        nascimentos, total = contar(LIVRO)
        valores = ((PADRAO_COUNT, str(nascimentos)),
                   (PADRAO_EVENTS, str(total)))
    except Exception:
        valores = ((PADRAO_COUNT, ""), (PADRAO_EVENTS, ""))
    with open(INDEX, "r", encoding="utf-8") as f:
        html = f.read()
    novo = html
    achados = 0
    for padrao, valor in valores:
        novo, qtd = padrao.subn(
            lambda m, v=valor: m.group(1) + v + m.group(2), novo)
        achados += qtd
    if achados == 0:
        return 2  # sem marcadores: nao toca no arquivo
    if novo != html:
        tmp = INDEX + ".tmp-contador"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(novo)
        os.chmod(tmp, 0o644)
        os.replace(tmp, INDEX)
    return 0


if __name__ == "__main__":
    sys.exit(main())
