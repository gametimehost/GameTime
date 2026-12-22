#!/usr/bin/env python3
"""Pagamento INTERNO de recompensa (bounty) do GAMETIME.

ATO DA CASA, nunca rota pública: não existe endpoint de
crédito de XP — quem paga é a operação, rodando este script
direto na camada de identidade, depois que o bug/vulnera-
bilidade relatado foi corrigido ou que a mesa aceitou a
melhoria. O pagamento é UM evento RECOMPENSA no livro
(dados.xp, dados.categoria, dados.motivo), que a carteira
da identidade passa a somar e que aparece como agregado
público no perfil dela ("Bounties").

Regra do dono (18/12/2026 08:28): até 2.000 XP por caso,
nas categorias bug | vulnerabilidade | melhoria.

Uso (na VPS, como root):

    cd /opt/gametime/adapter
    PREFUNIL_IDENTIDADE_DB=/opt/gametime/dados/identidade.sqlite3 \
    PREFUNIL_IDENTIDADE_LIVRO=/opt/gametime/dados/identidade_livro.jsonl \
    python3 pagar_recompensa.py <identidade_id> <xp> <categoria> "<motivo>"

OBRIGATÓRIO depois de pagar: reiniciar o adapter, pra ponta
da cadeia do livro ser recarregada pelo processo em execução:

    systemctl restart gametime-adapter

(a flag --reiniciar faz isso pelo script, na VPS.)

O motivo é a referência curta do caso (ex.: "relato 2026-12-18
vulnerabilidade no retorno — corrigido no backup X"). Ele fica
no livro, que é registro da casa — nunca no site.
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
    if len(args) != 4:
        print(__doc__)
        return 2
    identidade_id, xp_bruto, categoria, motivo = args
    try:
        xp = int(xp_bruto)
    except ValueError:
        print("erro: <xp> precisa ser inteiro (1..2000)")
        return 2
    db = Path(os.environ.get("PREFUNIL_IDENTIDADE_DB", _DB_PADRAO))
    livro = Path(os.environ.get(
        "PREFUNIL_IDENTIDADE_LIVRO", _LIVRO_PADRAO))
    camada = CamadaIdentidade(db, livro)
    try:
        resultado = camada.creditar_recompensa(
            identidade_id, xp, categoria, motivo)
    except ErroIdentidade as exc:
        print(f"erro: {exc.codigo}")
        return 1
    ok, detalhe = camada.verificar_livro()
    print(json.dumps({
        "pago": resultado,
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
