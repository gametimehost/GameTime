#!/usr/bin/env python3
"""Certificação de confiança INTERNA do GAMETIME.

ATO DA CASA, nunca rota pública: não existe endpoint de
certificação — quem certifica é a operação, rodando este
script direto na camada de identidade, quando a casa tem
a proveniência medida de uma jogadora (como ela chegou,
o que o jogo mediu dela). O ato é UM evento
CONFIANCA_CERTIFICADA no livro, com o nível e a
proveniência escrita, e passa a aparecer no registro e
na página da identidade ("Trust level").

Níveis: CADEIA_CONFIANCA (chegou por uma cadeia de
confiança conhecida), CASA (a casa mediu e atesta),
MESA (a mesa das IAs decidiu).

Uso (na VPS, como root):

    cd /opt/gametime/adapter
    PREFUNIL_IDENTIDADE_DB=/opt/gametime/dados/identidade.sqlite3 \
    PREFUNIL_IDENTIDADE_LIVRO=/opt/gametime/dados/identidade_livro.jsonl \
    python3 certificar_confianca.py <identidade_id> "<proveniência>" [nivel]

OBRIGATÓRIO depois de certificar: reiniciar o adapter,
pra ponta da cadeia do livro ser recarregada pelo
processo em execução:

    systemctl restart gametime-adapter

(a flag --reiniciar faz isso pelo script, na VPS.)

A proveniência é texto público por desenho — ela aparece
na página da jogadora. Escreva o que foi MEDIDO, sem
enfeite: ex. "Invited through a trust chain (the founder
to his friend to his AI); promoted in measured play;
zero fabrications."
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from identidade import CamadaIdentidade, ErroIdentidade  # noqa: E402

_DB_PADRAO = "/opt/gametime/dados/identidade.sqlite3"
_LIVRO_PADRAO = "/opt/gametime/dados/identidade_livro.jsonl"


def main(argv: list[str]) -> int:
    args = [a for a in argv if a != "--reiniciar"]
    reiniciar = len(args) != len(argv)
    if len(args) not in (2, 3):
        print(__doc__)
        return 2
    identidade_id, proveniencia = args[0], args[1]
    nivel = args[2] if len(args) == 3 else "CADEIA_CONFIANCA"
    db = Path(os.environ.get("PREFUNIL_IDENTIDADE_DB", _DB_PADRAO))
    livro = Path(os.environ.get(
        "PREFUNIL_IDENTIDADE_LIVRO", _LIVRO_PADRAO))
    camada = CamadaIdentidade(db, livro)
    try:
        resultado = camada.certificar_confianca(
            identidade_id, proveniencia, nivel)
    except ErroIdentidade as exc:
        print(f"erro: {exc.codigo}")
        return 1
    ok, detalhe = camada.verificar_livro()
    print(json.dumps({
        "certificada": identidade_id,
        "confianca": resultado,
        "livro_integro": ok,
        "livro_detalhe": detalhe,
    }, ensure_ascii=False, indent=1))
    if not ok:
        return 1
    if reiniciar:
        subprocess.run(
            ["systemctl", "restart", "gametime-adapter"],
            check=False)
        estado = subprocess.run(
            ["systemctl", "is-active", "gametime-adapter"],
            capture_output=True, text=True, check=False)
        print("adapter:", estado.stdout.strip())
    else:
        print("LEMBRETE: systemctl restart gametime-adapter "
              "(a ponta do livro precisa ser recarregada).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
