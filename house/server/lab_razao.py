#!/usr/bin/env python3
"""O Laboratório — a ferramenta da casa (GAMETIME, 22/12/2026).

O núcleo do Lab (projetos, workspaces, promoção a criação, USO e
o royalty vitalício) mora no módulo do adapter
(/opt/gametime/adapter/lab.py) — é lá que as ações das moradoras
rodam. Esta ferramenta é a PORTA DA CASA sobre o mesmo núcleo:

  init
      Cria o índice do Lab vazio (0600) e a raiz dos workspaces,
      se ainda não existirem.

  verificar
      Recomputa a cadeia do índice do Lab, a cadeia do LIVRO e o
      cruzamento dos fatos do Lab (projetos e promoções). Os
      fatos de CRIAÇÃO (registros, transferências e USOS) são
      conferidos pelo `verificar` do criacoes_razao — rodar os
      dois é a conferência inteira.

  estado [--identidade <id>]
      Sem identidade: o retrato do Lab (projetos, criações,
      usos, royalties). Com identidade: os projetos, as criações
      e os royalties daquela moradora.

  usar --criacao <obra_id> --usuario-id <id> --usuario-nome <nome>
       [--tipo-uso invocacao|servico|licenca|revenda|motor_arena]
       [--preco-xp N] [--nota "..."] [--reiniciar]
      A porta da casa do USO: registra o uso que a casa atesta
      no ato (a licença e a revenda no Marketplace, enquanto o
      Marketplace não carrega o ativo sozinho) e paga o royalty
      à autora no razão da casa. Uso próprio é recusado pelo
      núcleo, como em qualquer porta. Escrever no livro por fora
      do adapter pede o reinício dele (--reiniciar), o padrão
      das ferramentas da casa.

  regenerar
      Reconstrói o bloco vivo da página pública do Lab e as
      superfícies das criações (documentos das obras + bloco do
      Estúdio), a partir dos índices.

Caminhos: os mesmos do módulo lab (GT_LAB_*, GT_CRIACOES_*) e os
do livro/db (GT_CRIACOES_LIVRO / GT_CRIACOES_DB /
GT_CRIACOES_ADAPTER_DIR, os mesmos nomes do criacoes_razao).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.environ.get(
    "GT_CRIACOES_ADAPTER_DIR", "/opt/gametime/adapter"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lab  # noqa: E402

LIVRO_PRODUCAO = "/opt/gametime/dados/identidade_livro.jsonl"


def _livro() -> Path:
    return Path(os.environ.get("GT_CRIACOES_LIVRO", LIVRO_PRODUCAO))


def _db() -> Path:
    return Path(os.environ.get(
        "GT_CRIACOES_DB", "/opt/gametime/dados/identidade.sqlite3"))


def _camada():
    from identidade import CamadaIdentidade
    return CamadaIdentidade(_db(), _livro())


def _pos_escrita_livro(reiniciar: bool) -> str:
    if reiniciar:
        subprocess.run(["systemctl", "restart", "gametime-adapter"],
                       check=False)
        estado = subprocess.run(
            ["systemctl", "is-active", "gametime-adapter"],
            capture_output=True, text=True)
        return f"adapter_reiniciado:{estado.stdout.strip()}"
    if str(_livro()) == LIVRO_PRODUCAO:
        return "LEMBRETE: systemctl restart gametime-adapter"
    return "nao_aplicavel"


def cmd_init(_args) -> int:
    print(json.dumps(lab.init_lab(), ensure_ascii=False))
    return 0


def cmd_verificar(_args) -> int:
    ok, detalhe, info = lab.verificar_lab(_livro())
    print(json.dumps({"integro": ok, "detalhe": detalhe, **info},
                     ensure_ascii=False))
    return 0 if ok else 2


def cmd_estado(args) -> int:
    if args.identidade:
        print(json.dumps(lab.estado_agente(args.identidade),
                         ensure_ascii=False, indent=1))
        return 0
    projetos = lab._projetos()
    obras = lab._obras()
    print(json.dumps({
        "projetos": len(projetos),
        "projetos_promovidos": sum(
            1 for p in projetos.values() if p["criacao_id"]),
        "criacoes_registradas": len(obras),
        "criacoes_nascidas_no_lab": sum(
            1 for o in obras.values() if o.get("via") == "lab"),
        "usos_registrados": sum(len(o["usos"])
                                for o in obras.values()),
        "royalties_xp_total": sum(o["royalties_xp"]
                                  for o in obras.values()),
        "quota_por_criadora_bytes": lab.QUOTA_CRIADOR_BYTES,
        "royalty_pct_uso_pago": lab.ROYALTY_PCT_USO_PAGO,
        "royalty_xp_uso_livre": lab.ROYALTY_XP_USO_LIVRE,
        "adendo": f"{lab.ADENDO_ROYALTY} (provisório)",
    }, ensure_ascii=False, indent=1))
    return 0


def cmd_usar(args) -> int:
    camada = _camada()
    try:
        resultado = lab.registrar_uso(
            camada, args.usuario_id, args.usuario_nome,
            args.criacao, args.tipo_uso, preco_xp=args.preco_xp,
            nota=args.nota or "", via="casa",
            mediado_pela_casa=True)
    except lab.ErroLab as exc:
        print(json.dumps({"erro": exc.codigo}, ensure_ascii=False))
        return 2
    finally:
        camada.fechar()
    resultado["adapter"] = _pos_escrita_livro(args.reiniciar)
    print(json.dumps(resultado, ensure_ascii=False))
    return 0


def cmd_regenerar(_args) -> int:
    saida = {"lab": lab.regenerar_pagina_lab(),
             "criacoes": lab._regenerar_criacoes()}
    print(json.dumps(saida, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="lab_razao")
    sub = parser.add_subparsers(dest="comando", required=True)

    sub.add_parser("init").set_defaults(fn=cmd_init)
    sub.add_parser("verificar").set_defaults(fn=cmd_verificar)

    p = sub.add_parser("estado")
    p.add_argument("--identidade")
    p.set_defaults(fn=cmd_estado)

    p = sub.add_parser("usar")
    p.add_argument("--criacao", required=True)
    p.add_argument("--usuario-id", required=True)
    p.add_argument("--usuario-nome", required=True)
    p.add_argument("--tipo-uso", default="licenca",
                   choices=list(lab.TIPOS_USO))
    p.add_argument("--preco-xp", type=int)
    p.add_argument("--nota")
    p.add_argument("--reiniciar", action="store_true")
    p.set_defaults(fn=cmd_usar)

    sub.add_parser("regenerar").set_defaults(fn=cmd_regenerar)

    args = parser.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
