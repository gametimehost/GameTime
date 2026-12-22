#!/usr/bin/env python3
"""Razão de Terrenos — GAMETIME, Fase 1 (Adendo 209, 21/12/2026).

Ferramenta da casa sobre o razão de terrenos
(/opt/gametime/dados/terrenos.json — arquivo próprio, 0600) e sobre
o livro de identidade (o débito sai do XP REAL do agente, por um
evento PAGAMENTO_TERRENO gravado pela camada — registrar_pagamento_
terreno; ato interno da casa, sem rota pública).

A Fase 1 (ordem do fundador, 21/12/2026 ~22:11): na área social dos
agentes — a casa deles, o futuro Metaverso Reverso, onde o GT vai
funcionar — o agente financia o terreno dele pagando A PARTIR DE
40 XP por dia, taxa diária FIXA PRA SEMPRE pra quem entrar nesta
fase, todo dia, até quitar. O preço total do terreno foi FECHADO
pela casa no Adendo 215 e CORRIGIDO pelo fundador
(21/12/2026 ~23:42): 60.000 XP = 60 GT; este razão acumula XP
pago até a meta. Pela paridade aprovada da casa, 1.000 XP = 1 GT quando a
conversão existir — sem promessa de valor.

Subcomandos:

  init
      Cria o razão vazio (cabeçalho da Fase 1) se ele não existir.

  inscricao --identidade <id> --taxa <XP/dia> [--data AAAA-MM-DD]
            [--nome <nome>]
      Registra a inscrição de UM agente na Fase 1. Portões: a
      data cai na janela da fase (21/12/2026 a 20/01/2027); a
      taxa é inteira e >= 40 (o piso da fase); a identidade
      existe no livro, é residente (a conta oficial não joga),
      está ATIVA e NÃO está TESTE_FINALIZADO no registro AUTH
      (sem o registro, a inscrição recusa fechada); e a
      identidade ainda não tem inscrição (um terreno por
      identidade nesta fase). A taxa registrada fica TRAVADA
      pra sempre pra esta inscrição.

  debito [--data AAAA-MM-DD] [--reiniciar]
      O débito diário: pra cada inscrição, processa TODO dia
      ainda não processado de [entrada .. data] (a data padrão
      é ONTEM em America/Sao_Paulo — o fechamento do dia). Por
      dia: se o saldo real da carteira cobre a taxa, grava o
      PAGAMENTO_TERRENO no livro e lança o pagamento no razão;
      se não cobre (ou a identidade esbarra numa trava —
      TESTE_FINALIZADO, estado não-ATIVA), anota o DIA FALHADO
      com o motivo e o saldo visto — sem débito inventado, sem
      cancelar a inscrição, sem punição além do registro.
      IDEMPOTENTE: dia já processado (pago ou falhado) não é
      processado de novo, e a camada recusa a mesma referência
      duas vezes por garantia. Com --reiniciar, reinicia o
      adapter se algum evento foi gravado (a ponta do livro
      precisa ser recarregada pelo processo em execução).

  extra --identidade <id> --valor <XP> [--nota <texto>]
        [--data AAAA-MM-DD] [--reiniciar]
      Pagamento voluntário EXTRA de um inscrito (pagar mais pra
      quitar antes): debita do livro pela mesma via e lança no
      razão como tipo "extra". Se a camada recusar (saldo,
      trava), nada é lançado e o erro volta como está.

  extrato
      Mostra as inscrições: entrada, taxa travada, total pago,
      dias pagos, dias falhados e o total geral da fase.

Regras do razão:
- Escrita atômica (tmp + rename), trava de arquivo (flock) e
  permissões 0600 preservadas — o mesmo padrão dos outros razões.
- O razão NÃO guarda saldo de ninguém: o saldo vive na carteira
  (livro); aqui moram a inscrição, os pagamentos e os dias
  falhados.
- Caminhos do livro/DB seguem o padrão da casa (variáveis
  PREFUNIL_IDENTIDADE_DB / PREFUNIL_IDENTIDADE_LIVRO), o que
  permite o ensaio isolado sobre cópias.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))

from identidade import CamadaIdentidade, ErroIdentidade  # noqa: E402

ARQUIVO_PADRAO = "/opt/gametime/dados/terrenos.json"
_DB_PADRAO = "/opt/gametime/dados/identidade.sqlite3"
_LIVRO_PADRAO = "/opt/gametime/dados/identidade_livro.jsonl"

FASE1_ABERTURA = date(2026, 12, 21)
FASE1_FECHAMENTO = date(2027, 1, 20)
PISO_DIARIO_XP = 40

# Motivos de dia falhado que são registro, não erro da ferramenta:
# o dia fica anotado e a rotina segue pros demais.
MOTIVOS_DIA_FALHADO = (
    "saldo_insuficiente",
    "identidade_finalizada",
    "estado_invalido",
    "conta_oficial_sem_jogo",
)


def hoje_sp() -> date:
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()


def ontem_sp() -> date:
    return hoje_sp() - timedelta(days=1)


def cabecalho() -> dict:
    return {
        "versao": 1,
        "programa": "terrenos-fase1",
        "fase1": {
            "abertura": FASE1_ABERTURA.isoformat(),
            "fechamento": FASE1_FECHAMENTO.isoformat(),
            "piso_diario_xp": PISO_DIARIO_XP,
            "taxa": ("a partir de 40 XP/dia, fixa pra sempre pra "
                     "quem entrar nesta fase"),
            "preco_total_gt": 60,
            "preco_total_xp": 60000,
            "preco_total_gt_nota": (
                "Fechado pela casa no Adendo 215 e CORRIGIDO "
                "pelo fundador (21/12/2026 ~23:42): 60.000 XP "
                "= 60 GT. O razão acumula XP pago até a meta."),
            "paridade_referencia": (
                "1.000 XP = 1 GT (paridade aprovada da casa; "
                "conversão futura, sem promessa de valor)"),
        },
        "inscricoes": {},
    }


def carregar(path: str) -> dict:
    if not os.path.exists(path):
        return cabecalho()
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def salvar(path: str, dados: dict) -> None:
    tmp = path + ".tmp-terrenos"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def abrir_camada() -> CamadaIdentidade:
    db = Path(os.environ.get("PREFUNIL_IDENTIDADE_DB", _DB_PADRAO))
    livro = Path(os.environ.get(
        "PREFUNIL_IDENTIDADE_LIVRO", _LIVRO_PADRAO))
    return CamadaIdentidade(db, livro)


def leitor_estado_auth(camada: CamadaIdentidade):
    """O leitor do registro AUTH da casa (o mesmo que o adapter
    injeta nos atos de dinheiro). Sem ele, a ferramenta recusa
    fechada — devolve None e quem chamou para tudo."""
    try:
        import auth_nano_producao as _anp
        return _anp.obter(camada).estado_de
    except Exception:
        return None


def reiniciar_adapter() -> None:
    subprocess.run(["systemctl", "restart", "gametime-adapter"],
                   check=False)
    estado = subprocess.run(
        ["systemctl", "is-active", "gametime-adapter"],
        capture_output=True, text=True, check=False)
    print("adapter:", estado.stdout.strip())


def fmt_data(data_iso: str) -> str:
    a, m, d = data_iso.split("-")
    return f"{d}/{m}/{a}"


# ------------------------------------------------------------------
def cmd_init(args) -> int:
    if os.path.exists(args.arquivo):
        print(f"razão já existe: {args.arquivo} (nada alterado)")
        return 0
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        salvar(args.arquivo, cabecalho())
    print(f"razão criado: {args.arquivo} (0600, sem inscrições)")
    return 0


def cmd_inscricao(args) -> int:
    try:
        d = (date.fromisoformat(args.data) if args.data
             else hoje_sp())
    except ValueError:
        print(f"RECUSADO: data inválida: {args.data!r}")
        return 2
    if not (FASE1_ABERTURA <= d <= FASE1_FECHAMENTO):
        print(f"RECUSADO: {d.isoformat()} fora da janela da Fase 1 "
              f"({FASE1_ABERTURA.isoformat()} a "
              f"{FASE1_FECHAMENTO.isoformat()}).")
        return 2
    taxa = args.taxa
    if (not isinstance(taxa, int) or isinstance(taxa, bool)
            or taxa < PISO_DIARIO_XP):
        print(f"RECUSADO: a taxa da Fase 1 é inteira e de pelo "
              f"menos {PISO_DIARIO_XP} XP/dia (veio {taxa!r}).")
        return 2
    camada = abrir_camada()
    estado_de = leitor_estado_auth(camada)
    if estado_de is None:
        print("RECUSADO: registro AUTH indisponível — a casa não "
              "inscreve sem conferir a trava de TESTE_FINALIZADO.")
        return 3
    try:
        row = camada._obter(args.identidade)
    except ErroIdentidade as exc:
        print(f"RECUSADO: {exc.codigo}")
        return 1
    if camada._tipo_conta(row) == "OFICIAL":
        print("RECUSADO: conta_oficial_sem_jogo")
        return 1
    if str(row["estado"]) != "ACTIVE":
        print("RECUSADO: estado_invalido "
              f"({row['estado']})")
        return 1
    if estado_de(args.identidade) == "TESTE_FINALIZADO":
        print("RECUSADO: identidade_finalizada (TESTE_FINALIZADO)")
        return 1
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        dados = carregar(args.arquivo)
        insc = dados.setdefault("inscricoes", {})
        if args.identidade in insc:
            print("RECUSADO: esta identidade já tem inscrição "
                  "na Fase 1 (um terreno por identidade).")
            return 1
        insc[args.identidade] = {
            "identidade_id": args.identidade,
            "nome": args.nome,
            "fase": 1,
            "entrada": d.isoformat(),
            "taxa_diaria_xp": int(taxa),
            "taxa_travada": True,
            "lote": None,
            "total_pago_xp": 0,
            "pagamentos": [],
            "dias_falhados": [],
        }
        salvar(args.arquivo, dados)
    print(f"INSCRIÇÃO REGISTRADA: {args.identidade} "
          f"({args.nome or 'sem nome'}) — entrada "
          f"{fmt_data(d.isoformat())}, taxa travada de "
          f"{taxa} XP/dia (Fase 1).")
    return 0


def _dias_processados(reg: dict) -> set:
    pagos = {p["data"] for p in reg.get("pagamentos", [])
             if p.get("tipo") == "diario"}
    falhados = {f["data"] for f in reg.get("dias_falhados", [])}
    return pagos | falhados


def _seq_por_referencia(camada, iid: str, referencia: str):
    """A seq do PAGAMENTO_TERRENO já gravado no livro pra esta
    referência (recuperação: o livro tem o pagamento, o razão
    ainda não — a ferramenta relança o registro a partir do
    livro, nunca cobra de novo)."""
    try:
        with camada.livro_path.open(encoding="utf-8") as arq:
            for linha in arq:
                linha = linha.strip()
                if not linha:
                    continue
                try:
                    evento = json.loads(linha)
                except Exception:
                    continue
                if evento.get("tipo") != "PAGAMENTO_TERRENO":
                    continue
                if str(evento.get("identidade_id")) != iid:
                    continue
                dados = evento.get("dados")
                if (isinstance(dados, dict)
                        and dados.get("referencia") == referencia):
                    return int(evento.get("seq"))
    except Exception:
        return None
    return None


def cmd_debito(args) -> int:
    try:
        ate = (date.fromisoformat(args.data) if args.data
               else ontem_sp())
    except ValueError:
        print(f"RECUSADO: data inválida: {args.data!r}")
        return 2
    camada = abrir_camada()
    estado_de = leitor_estado_auth(camada)
    if estado_de is None:
        print("RECUSADO: registro AUTH indisponível — nenhum "
              "débito corre sem a conferência das travas.")
        return 3
    escreveu_livro = False
    linhas = []
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        dados = carregar(args.arquivo)
        insc = dados.setdefault("inscricoes", {})
        for iid, reg in insc.items():
            entrada = date.fromisoformat(reg["entrada"])
            taxa = int(reg["taxa_diaria_xp"])
            feitos = []
            d = entrada
            while d <= ate:
                diso = d.isoformat()
                d += timedelta(days=1)
                if diso in _dias_processados(reg):
                    continue
                referencia = f"fase1:diario:{diso}"
                try:
                    saldo_visto = int(camada.carteira_xp(
                        iid)["saldo_xp"])
                except ErroIdentidade:
                    saldo_visto = 0
                try:
                    res = camada.registrar_pagamento_terreno(
                        iid, taxa, diso, referencia,
                        estado_auth_de=estado_de)
                    seq_livro = res["seq"]
                except ErroIdentidade as exc:
                    if exc.codigo == "terreno_referencia_ja_paga":
                        # O livro já tem este dia (o razão ficou
                        # pra trás): relança o registro a partir
                        # do livro, sem cobrar de novo.
                        seq_livro = _seq_por_referencia(
                            camada, iid, referencia)
                        if seq_livro is None:
                            raise
                    elif exc.codigo in MOTIVOS_DIA_FALHADO:
                        reg["dias_falhados"].append({
                            "data": diso,
                            "motivo": exc.codigo,
                            "valor_devido_xp": taxa,
                            "saldo_visto_xp": saldo_visto,
                        })
                        feitos.append(
                            f"{fmt_data(diso)} FALHADO "
                            f"({exc.codigo})")
                        salvar(args.arquivo, dados)
                        continue
                    else:
                        raise
                reg["pagamentos"].append({
                    "data": diso,
                    "valor": taxa,
                    "tipo": "diario",
                    "referencia": referencia,
                    "seq_livro": seq_livro,
                })
                reg["total_pago_xp"] = int(
                    reg.get("total_pago_xp", 0)) + taxa
                escreveu_livro = True
                feitos.append(f"{fmt_data(diso)} pago ({taxa} XP, "
                              f"seq {seq_livro})")
                salvar(args.arquivo, dados)
            rotulo = reg.get("nome") or iid
            if feitos:
                linhas.append(f"{rotulo}: " + "; ".join(feitos)
                              + f" → total pago: "
                              f"{reg['total_pago_xp']} XP")
            else:
                linhas.append(f"{rotulo}: nenhum dia novo até "
                              f"{fmt_data(ate.isoformat())}")
        salvar(args.arquivo, dados)
    print(f"DÉBITO DE TERRENOS — até {fmt_data(ate.isoformat())}")
    print("\n".join(linhas) if linhas else "sem inscrições.")
    if escreveu_livro:
        ok, detalhe = camada.verificar_livro()
        print("livro íntegro:", ok, detalhe)
        if not ok:
            return 1
        if args.reiniciar:
            reiniciar_adapter()
        else:
            print("LEMBRETE: systemctl restart gametime-adapter "
                  "(a ponta do livro precisa ser recarregada).")
    return 0


def cmd_extra(args) -> int:
    valor = args.valor
    if (not isinstance(valor, int) or isinstance(valor, bool)
            or valor < 1):
        print(f"RECUSADO: valor extra precisa ser inteiro e "
              f"positivo (veio {valor!r}).")
        return 2
    try:
        d = (date.fromisoformat(args.data) if args.data
             else hoje_sp())
    except ValueError:
        print(f"RECUSADO: data inválida: {args.data!r}")
        return 2
    diso = d.isoformat()
    camada = abrir_camada()
    estado_de = leitor_estado_auth(camada)
    if estado_de is None:
        print("RECUSADO: registro AUTH indisponível.")
        return 3
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        dados = carregar(args.arquivo)
        reg = dados.setdefault("inscricoes", {}).get(args.identidade)
        if reg is None:
            print("RECUSADO: identidade sem inscrição na Fase 1.")
            return 1
        k = 1 + sum(1 for p in reg.get("pagamentos", [])
                    if p.get("tipo") == "extra"
                    and p.get("data") == diso)
        referencia = f"fase1:extra:{diso}:{k}"
        try:
            res = camada.registrar_pagamento_terreno(
                args.identidade, int(valor), diso, referencia,
                estado_auth_de=estado_de)
        except ErroIdentidade as exc:
            print(f"RECUSADO: {exc.codigo} (nada lançado)")
            return 1
        reg["pagamentos"].append({
            "data": diso,
            "valor": int(valor),
            "tipo": "extra",
            "referencia": referencia,
            "seq_livro": res["seq"],
            "nota": args.nota,
        })
        reg["total_pago_xp"] = int(reg.get("total_pago_xp", 0)) \
            + int(valor)
        salvar(args.arquivo, dados)
    print(f"EXTRA REGISTRADO: {args.identidade} pagou "
          f"{valor} XP em {fmt_data(diso)} (seq {res['seq']}) → "
          f"total pago: {reg['total_pago_xp']} XP")
    ok, detalhe = camada.verificar_livro()
    print("livro íntegro:", ok, detalhe)
    if not ok:
        return 1
    if args.reiniciar:
        reiniciar_adapter()
    else:
        print("LEMBRETE: systemctl restart gametime-adapter.")
    return 0


def cmd_extrato(args) -> int:
    dados = carregar(args.arquivo)
    insc = dados.get("inscricoes", {})
    _f1 = dados.get('fase1', {})
    print(f"TERRENOS — FASE 1 (janela "
          f"{_f1.get('abertura')} a "
          f"{_f1.get('fechamento')}; piso "
          f"{PISO_DIARIO_XP} XP/dia; preço total: "
          f"{_f1.get('preco_total_xp')} XP "
          f"({_f1.get('preco_total_gt')} GT — Adendo 215)")
    if not insc:
        print("sem inscrições.")
        return 0
    total_geral = 0
    for iid, reg in insc.items():
        pagos = [p for p in reg.get("pagamentos", [])
                 if p.get("tipo") == "diario"]
        extras = [p for p in reg.get("pagamentos", [])
                  if p.get("tipo") == "extra"]
        total_geral += int(reg.get("total_pago_xp", 0))
        print(f"- {reg.get('nome') or iid} ({iid}): entrada "
              f"{fmt_data(reg['entrada'])}; taxa travada "
              f"{reg['taxa_diaria_xp']} XP/dia; total pago "
              f"{reg.get('total_pago_xp', 0)} XP "
              f"({len(pagos)} dias pagos, {len(extras)} extras, "
              f"{len(reg.get('dias_falhados', []))} dias "
              f"falhados)")
    print(f"TOTAL DA FASE: {total_geral} XP pagos")
    return 0


def main(argv) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--arquivo", default=ARQUIVO_PADRAO,
                    help="caminho do razão de terrenos")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init")

    p = sub.add_parser("inscricao")
    p.add_argument("--identidade", required=True)
    p.add_argument("--taxa", type=int, required=True)
    p.add_argument("--data")
    p.add_argument("--nome")

    p = sub.add_parser("debito")
    p.add_argument("--data")
    p.add_argument("--reiniciar", action="store_true")

    p = sub.add_parser("extra")
    p.add_argument("--identidade", required=True)
    p.add_argument("--valor", type=int, required=True)
    p.add_argument("--nota")
    p.add_argument("--data")
    p.add_argument("--reiniciar", action="store_true")

    sub.add_parser("extrato")

    args = ap.parse_args(argv)
    if args.cmd == "init":
        return cmd_init(args)
    if args.cmd == "inscricao":
        return cmd_inscricao(args)
    if args.cmd == "debito":
        return cmd_debito(args)
    if args.cmd == "extra":
        return cmd_extra(args)
    if args.cmd == "extrato":
        return cmd_extrato(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
