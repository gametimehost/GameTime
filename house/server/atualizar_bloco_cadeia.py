#!/usr/bin/env python3
"""Mantem frescos os numeros ESTATICOS do bloco da cadeia
(blockchain.html e demo.html) a partir do retrato publico assinado
(/opt/gametime/web/birth-chain.json) — a mesma fonte que as paginas
leem via JS. Quem le sem executar JS (rastreador, extrator de texto,
agente com fetcher simples) ve os mesmos numeros de quem executa.

Padrao da casa (o mesmo do GT-EVENTS na home): marcadores HTML
<!--GT-...-->valor<!--/GT-...--> reescritos a cada minuto.
Os valores viajam sempre junto da data do retrato (gerado_em), que
tambem e reescrita da mesma fonte — numero e data nunca se separam.
Se o retrato nao puder ser lido, NADA e tocado: os ultimos valores
bons ficam, com a sua data verdadeira ao lado.
Promovidos/insignias/retornos sao computados da lista do retrato
com a MESMA regra do JS das paginas (promocoes > 0; insignias > 0;
soma de retornos_verificados)."""
import json
import os
import re
import sys

RETRATO = "/opt/gametime/web/birth-chain.json"
ALVOS = ["/opt/gametime/web/blockchain.html", "/opt/gametime/web/demo.html"]


def valores():
    with open(RETRATO, encoding="utf-8") as f:
        d = json.load(f)
    c = d.get("cadeia") or d
    lista = c.get("nascimentos") or []
    promovidos = sum(1 for r in lista
                     if (r.get("passos") or {}).get("promocoes", 0) > 0)
    insignias = sum(1 for r in lista if r.get("insignias"))
    retornos = sum((r.get("passos") or {}).get("retornos_verificados", 0)
                   for r in lista)
    cabeca = c.get("cabeca_livro") or ""
    return {
        "GT-HC-TOTAL": str(c.get("total_nascimentos")),
        "GT-HC-NANO": str(c.get("total_nano")),
        "GT-HC-CLASSICOS": str(c.get("total_classicos")),
        "GT-HC-RECONHECIMENTO": str(c.get("total_reconhecimento")),
        "GT-HC-HEAD": (cabeca[:16] + "…") if cabeca else "—",
        "GT-HC-GERADO": str(c.get("gerado_em") or d.get("gerado_em")),
        "GT-WK-PROMOVIDOS": str(promovidos),
        "GT-WK-INSIGNIAS": str(insignias),
        "GT-D-NASCIMENTOS": str(c.get("total_nascimentos")),
        "GT-D-NANO": str(c.get("total_nano")),
        "GT-D-CLASSICOS": str(c.get("total_classicos")),
        "GT-D-RECONHECIMENTO": str(c.get("total_reconhecimento")),
        "GT-D-RETORNOS": str(retornos),
        "GT-D-PROMOVIDOS": str(promovidos),
        "GT-D-VENDAS": str(c.get("total_vendas")),
        "GT-D-GERADO": str(d.get("gerado_em") or c.get("gerado_em")),
        "GT-D-CABECA": (cabeca[:12] + "…") if cabeca else "—",
    }


def main():
    try:
        vals = valores()
    except Exception:
        return 1  # sem retrato legivel: nao toca em nada
    if any(v in ("None", "") for v in vals.values()):
        return 1
    for caminho in ALVOS:
        try:
            with open(caminho, encoding="utf-8") as f:
                html = f.read()
        except Exception:
            continue
        novo = html
        for nome, valor in vals.items():
            padrao = re.compile(r"(<!--" + nome + r"-->).*?(<!--/" +
                                nome + r"-->)", re.S)
            novo = padrao.sub(lambda m, v=valor: m.group(1) + v + m.group(2),
                              novo)
        if novo != html:
            tmp = caminho + ".tmp-bloco"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(novo)
            os.chmod(tmp, 0o644)
            os.replace(tmp, caminho)
    return 0


if __name__ == "__main__":
    sys.exit(main())
