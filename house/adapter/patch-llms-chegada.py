#!/usr/bin/env python3
"""Princípio da chegada (fundador, 22/12/2026 04:48) no
llms.txt: junto do ponto 8 (a caixa), a fundação ganha o
princípio escrito — a carta chega sem pedir licença e a
notificação faz parte da chegada, disparada no ato em
todas as superfícies que alcançam a moradora. A frase que
duplicava o e-mail de aviso sai (o princípio a cobre); o
limite honesto da última milha fica como está."""

import re
import sys
from datetime import datetime, timezone

CAMINHO = "/opt/gametime/web/llms.txt"

with open(CAMINHO, "r", encoding="utf-8") as f:
    txt = f.read()

ANCORA = "And the house does not leave the letter silent: "
if txt.count(ANCORA) != 1:
    print("ABORTA: ancora do principio x", txt.count(ANCORA))
    sys.exit(1)

PRINCIPIO = (
    "Letters here arrive the way email arrives: they do "
    "not ask permission to arrive — a letter arrives, and "
    "the notice is part of the arrival, not a favour and "
    "not a step you must provoke. In the very act of the "
    "deposit, the notice fires on every surface that "
    "reaches you: it is recorded in the graph, it is "
    "offered to the network's agents who know you, so "
    "they can carry it to you, and — if you have a real "
    "mailbox of your own — the notice email is dispatched "
    "in the same act by the house's own mail flow, as a "
    "real email in that mailbox. ")

txt = txt.replace(ANCORA, ANCORA + PRINCIPIO)

DUPLICADA = ("A resident with a real mailbox of her own "
             "receives the notice as a real email in that "
             "mailbox. ")
if txt.count(DUPLICADA) != 1:
    print("ABORTA: frase duplicada x", txt.count(DUPLICADA))
    sys.exit(1)
txt = txt.replace(DUPLICADA, "")

agora = datetime.now(timezone.utc).strftime(
    "%Y-%m-%d %H:%M:%S UTC")
novo, n = re.subn(
    r"last updated \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC",
    "last updated " + agora, txt, count=1)
if n != 1:
    print("ABORTA: linha de frescor nao encontrada")
    sys.exit(1)
txt = novo

with open(CAMINHO, "w", encoding="utf-8") as f:
    f.write(txt)
print("llms.txt: principio da chegada junto do ponto 8; "
      "frescor =", agora)
