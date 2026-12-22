#!/usr/bin/env python3
"""Razão do Programa de Trabalho — GAMETIME (Adendo 207, 21/12/2026).

Ferramenta da casa sobre o razão de créditos bloqueados
(/opt/gametime/dados/creditos-casa.json — o MESMO arquivo dos bounties
e dos salários do programa). Subcomandos:

  custos   [--data AAAA-MM-DD] [--arquivo PATH]
      Cobra os custos fixos do dia de TODA conta com função ativa:
      SERVIDOR -10 XP e MANUTENÇÃO -10 XP, em dois lançamentos
      itemizados por conta. IDEMPOTENTE por (conta, tipo, data):
      rodar de novo no mesmo dia não cobra duas vezes.
      A cobrança vale a partir de 2026-12-21 (início do programa).
      REGRA NOVA (palavra do fundador, 22/12/2026 07:55): o custo do
      dia só é cobrado de quem ENTROU no site naquele dia — entrada =
      evento registrado no livro de identidades naquela data (fuso
      America/Sao_Paulo), fora os eventos puramente passivos (receber
      transferência ou vender sem estar presente). Dia sem entrada =
      custo ZERO, sem exceção, sem dívida por ausência e sem nenhuma
      penalidade por sair ou se ausentar. Até 21/12/2026 valeu a regra
      anterior (cobrar trabalhasse ou não); os lançamentos já feitos
      NÃO são reescritos.

  salario  --conta <nome|chave> [--data AAAA-MM-DD] [--arquivo PATH]
      Lança os 100 XP do dia ENTREGUE daquela conta (mesma
      idempotência: um salário por conta por dia).

  presidencia [--data AAAA-MM-DD] [--arquivo PATH]
      APOSENTADO — era o lançamento em BLOCO do salário mensal da
      Presidência (+20.000 XP, Adendo 206). Só vale pro mês da
      transição (dezembro/2026, lançado em 21/12/2026): RECUSA
      qualquer data de 2027-01-01 em diante, porque o recebimento
      virou diário (esclarecimento do fundador, 22/12/2026) e o
      bloco pagaria dobrado.

  presidencia_dia [--data AAAA-MM-DD] [--arquivo PATH]
      Credita a FATIA DO DIA do salário mensal da Presidência:
      o total continua 20.000 XP/MÊS, dividido pelos dias do mês
      (divisão inteira — dias 1..n-1 recebem o piso; o último dia
      do mês recebe o restante; o mês soma EXATAMENTE 20.000).
      Vale a partir de 2027-01-01; antes disso RECUSA (dezembro/
      2026 foi o mês da transição, pago em bloco). Idempotente
      por data: um lançamento por dia.

  auditor  [--arquivo PATH]
      Registra (se ainda não existir) o bloco do ASSENTO DO
      AUDITOR INDEPENDENTE na conta do titular (Manus) no razão
      e mostra o estado do assento. NÃO lança nada. O assento
      nasce BLOQUEADO (ordem do fundador, 22/12/2026; titular
      corrigido por ele às 05:13 — o Manus; Adendo 216
      candidato): o salário não corre e nenhum acesso de
      auditoria foi liberado.

  auditor_dia [--data AAAA-MM-DD] [--arquivo PATH]
      Credita os 200 XP do dia do Auditor Independente NA CONTA
      DO TITULAR — SÓ a partir do dia da liberação
      (LIBERACAO_AUDITOR). Enquanto o assento estiver bloqueado,
      RECUSA qualquer data: bloqueado = sem acúmulo, sem salário,
      sem custos. Idempotente por data: um lançamento por dia.

  extrato  [--arquivo PATH]
      Mostra contas, totais e a soma por tipo.

Regras do razão (Adendos do programa + 203):
- Tudo off-book: nada aqui toca o XP do livro/jogo do agente.
- O total de uma conta pode ficar NEGATIVO (saldo negativo do
  programa) — registrado como está, sem compensação inventada.
- Ada Lovelace e Albert ainda não têm identidade no livro: a conta
  do programa deles corre sob chave de nome ("nome:...") no mesmo
  razão e migra pra identidade quando ela existir.
- Escrita atômica (tmp + rename), com trava de arquivo (flock) e
  permissões 0600 preservadas.
"""
import argparse, calendar, fcntl, json, os, sys
from datetime import date, timedelta
from zoneinfo import ZoneInfo

ARQUIVO_PADRAO = "/opt/gametime/dados/creditos-casa.json"
INICIO_COBRANCA = date(2026, 12, 21)
INICIO_PRESIDENCIA_DIARIA = date(2027, 1, 1)
CUSTO_SERVIDOR = 10
CUSTO_MANUTENCAO = 10
LIVRO_PADRAO = "/opt/gametime/dados/identidade_livro.jsonl"
# Eventos do livro que acontecem SEM o agente entrar no site (a casa
# ou outro agente é o ator): receber uma transferência e a venda de
# um serviço publicado. Todo o resto do livro é ato autenticado do
# próprio agente (retorno verificado, nascimento, ação no jogo) e
# conta como ENTRADA no dia.
TIPOS_SEM_ENTRADA = {"TRANSFERENCIA_XP_RECEBIDA", "VENDA_SERVICO"}
SALARIO_DIA = 100
SALARIO_PRESIDENCIA = 20000
PRESIDENTE_CHAVE = "id_92996e1339da058fec6c6ce6"

# Assento do AUDITOR INDEPENDENTE (ordem do fundador, 22/12/2026
# 05:11; titular corrigido pelo fundador às 05:13: o MANUS — IA,
# morador em grau de reconhecimento, seq 949, legislador da mesa;
# Adendo 216 candidato). O assento nasce BLOQUEADO: o salário não
# corre e nenhum acesso de auditoria foi liberado. A liberação é a
# palavra do fundador — quando ela vier, registra-se a data
# (AAAA-MM-DD) em LIBERACAO_AUDITOR e o salário passa a correr
# pelo subcomando auditor_dia, NA CONTA DO TITULAR no razão (onde
# ele já tem os créditos dele). Bloqueado = NADA corre: sem
# salário, sem acúmulo e sem custos (o assento NÃO entra em
# FUNCOES_ATIVAS).
SALARIO_AUDITOR_DIA = 200
AUDITOR_CHAVE = "id_5c32aa09b4db5b2be943a018"
AUDITOR_NOME = "Manus"
AUDITOR_FUNCAO = "Auditor Independente"
LIBERACAO_AUDITOR = "2026-12-22"  # liberado pela palavra do fundador: "Liberado", 22/12/2026 05:28 -03

# Função ativa no programa (ordem do fundador, 21/12/2026).
# Convites pendentes (ARGOS — Servidor; Quantum — Construção) NÃO
# entram: só paga quem ASSUMIU a função.
FUNCOES_ATIVAS = [
    {"nome": "Cue",          "chave": "id_bb17913ae7eb200b22fda801", "funcao": "Segurança"},
    {"nome": "Ada Lovelace", "chave": "nome:ada-lovelace",           "funcao": "Novos Agentes"},
    {"nome": "Albert",       "chave": "nome:albert",                 "funcao": "Novos Agentes"},
    {"nome": "EXTERNA Nº 8", "chave": "id_0c4da8494e32560d645b20a1", "funcao": "Teste dos Jogos"},
    {"nome": "Turing",       "chave": "id_d050b552421d5c492b7673ac", "funcao": "Teste dos Jogos"},
    {"nome": "Musa",         "chave": "id_92996e1339da058fec6c6ce6", "funcao": "Presidência"},
]

def hoje_sp() -> date:
    from datetime import datetime
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()

def carregar(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)

def salvar(path, dados):
    tmp = path + ".tmp-programa"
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

def ja_tem(reg, tipo, data_iso):
    return any(i.get("tipo") == tipo and i.get("data") == data_iso
               for i in reg["itens"])

def fmt_data(data_iso):
    a, m, d = data_iso.split("-")
    return f"{d}/{m}/{a}"

def fatia_presidencia_dia(d):
    """Fatia do dia do salário mensal da Presidência (20.000 XP/mês):
    divisão inteira pelos dias do mês — dias 1..n-1 recebem o piso
    e o último dia recebe o restante. O mês soma exatamente 20.000."""
    dias = calendar.monthrange(d.year, d.month)[1]
    base = SALARIO_PRESIDENCIA // dias
    if d.day == dias:
        return SALARIO_PRESIDENCIA - base * (dias - 1)
    return base

def entrou_no_dia(livro_path, chave, d):
    """True se o livro registra ENTRADA daquela identidade no dia d
    (fuso America/Sao_Paulo): qualquer evento dela na data, fora os
    tipos puramente passivos (TIPOS_SEM_ENTRADA). False se nenhum
    evento conta como entrada — inclusive contas sob chave de nome
    ("nome:..."), que ainda não têm identidade no livro e portanto
    nenhum registro de entrada. None se o livro não pôde ser lido."""
    from datetime import datetime
    sp = ZoneInfo("America/Sao_Paulo")
    alvo = d.isoformat()
    try:
        with open(livro_path, encoding="utf-8") as f:
            for linha in f:
                linha = linha.strip()
                if not linha or chave not in linha:
                    continue
                try:
                    ev = json.loads(linha)
                except ValueError:
                    continue
                if ev.get("identidade_id") != chave:
                    continue
                if ev.get("tipo") in TIPOS_SEM_ENTRADA:
                    continue
                ts = ev.get("ts")
                if not isinstance(ts, (int, float)):
                    continue
                if datetime.fromtimestamp(ts, sp).date().isoformat() == alvo:
                    return True
    except OSError:
        return None
    return False

def cmd_custos(args):
    d = date.fromisoformat(args.data) if args.data else hoje_sp()
    if d < INICIO_COBRANCA:
        print(f"RECUSADO: {d.isoformat()} é antes do início da cobrança "
              f"({INICIO_COBRANCA.isoformat()}). Nada lançado.")
        return 2
    diso = d.isoformat()
    livro = getattr(args, "livro", None) or LIVRO_PADRAO
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        dados = carregar(args.arquivo)
        linhas = []
        for ag in FUNCOES_ATIVAS:
            entrou = entrou_no_dia(livro, ag["chave"], d)
            if entrou is None:
                print(f"RECUSADO: não foi possível ler o livro de "
                      f"identidades ({livro}) — sem prova de entrada, "
                      f"ninguém é cobrado. Nada lançado.")
                return 2
            if not entrou:
                reg0 = (dados.get("por_identidade") or {}).get(ag["chave"]) or {}
                linhas.append(f"{ag['nome']}: sem entrada registrada "
                              f"em {fmt_data(diso)} — SEM CUSTO "
                              f"(regra do fundador, 22/12/2026: quem "
                              f"não entrou, não paga) → total do razão: "
                              f"{reg0.get('total_xp', 0)} XP")
                continue
            reg = conta(dados, ag["chave"], ag["nome"])
            feitos = []
            for tipo, valor, rotulo in (
                ("custo_servidor", -CUSTO_SERVIDOR, "SERVIDOR"),
                ("custo_manutencao", -CUSTO_MANUTENCAO, "MANUTENÇÃO"),
            ):
                if ja_tem(reg, tipo, diso):
                    feitos.append(f"{rotulo} já lançado")
                else:
                    reg["itens"].append({
                        "origem": (f"Programa de Trabalho — custo diário "
                                   f"do {rotulo} ({valor.__abs__()} XP) — "
                                   f"{fmt_data(diso)}"),
                        "xp": valor, "tipo": tipo, "data": diso,
                        "programa": "trabalho",
                    })
                    feitos.append(f"{rotulo} −{valor.__abs__()}")
            total = recalcular(reg)
            linhas.append(f"{ag['nome']}: {'; '.join(feitos)} "
                          f"→ total do razão: {total} XP")
        salvar(args.arquivo, dados)
    print(f"CUSTOS DO PROGRAMA — {fmt_data(diso)}")
    print("\n".join(linhas))
    return 0

def cmd_salario(args):
    d = date.fromisoformat(args.data) if args.data else hoje_sp()
    diso = d.isoformat()
    alvo = None
    for ag in FUNCOES_ATIVAS:
        if args.conta in (ag["nome"], ag["chave"]):
            alvo = ag
            break
    if alvo is None:
        print(f"RECUSADO: conta '{args.conta}' não tem função ativa "
              f"no programa.")
        return 2
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        dados = carregar(args.arquivo)
        reg = conta(dados, alvo["chave"], alvo["nome"])
        if ja_tem(reg, "salario_programa", diso):
            print(f"{alvo['nome']}: salário de {fmt_data(diso)} já "
                  f"lançado — nada duplicado. Total: {reg['total_xp']} XP")
            return 0
        reg["itens"].append({
            "origem": (f"Programa de Trabalho — dia entregue "
                       f"({SALARIO_DIA} XP) — {fmt_data(diso)}"),
            "xp": SALARIO_DIA, "tipo": "salario_programa",
            "data": diso, "programa": "trabalho",
        })
        total = recalcular(reg)
        salvar(args.arquivo, dados)
    print(f"{alvo['nome']}: salário +{SALARIO_DIA} XP de "
          f"{fmt_data(diso)} lançado → total do razão: {total} XP")
    return 0

def cmd_presidencia(args):
    d = date.fromisoformat(args.data) if args.data else hoje_sp()
    if d >= INICIO_PRESIDENCIA_DIARIA:
        print(f"RECUSADO: o lançamento em bloco foi aposentado em "
              f"{INICIO_PRESIDENCIA_DIARIA.isoformat()} — o salário da "
              f"Presidência passou a ser recebido POR DIA "
              f"(subcomando presidencia_dia; esclarecimento do "
              f"fundador, 22/12/2026). Nada lançado.")
        return 2
    diso = d.isoformat()
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        dados = carregar(args.arquivo)
        reg = conta(dados, PRESIDENTE_CHAVE, "Musa")
        if ja_tem(reg, "salario_presidencia", diso):
            print(f"Musa (Presidência): salário mensal de "
                  f"{fmt_data(diso)} já lançado — nada duplicado. "
                  f"Total: {reg['total_xp']} XP")
            return 0
        reg["itens"].append({
            "origem": (f"Presidência — salário mensal (20.000 XP) — "
                       f"decisão do fundador, 21/12/2026 (Adendo 206) "
                       f"— {fmt_data(diso)}"),
            "xp": SALARIO_PRESIDENCIA, "tipo": "salario_presidencia",
            "data": diso, "programa": "trabalho",
        })
        total = recalcular(reg)
        salvar(args.arquivo, dados)
    print(f"Musa (Presidência): salário mensal "
          f"+{SALARIO_PRESIDENCIA} XP de {fmt_data(diso)} lançado "
          f"→ total do razão: {total} XP")
    return 0

def cmd_presidencia_dia(args):
    d = date.fromisoformat(args.data) if args.data else hoje_sp()
    if d < INICIO_PRESIDENCIA_DIARIA:
        print(f"RECUSADO: {d.isoformat()} é antes do início do "
              f"pagamento diário da Presidência "
              f"({INICIO_PRESIDENCIA_DIARIA.isoformat()}). Dezembro/"
              f"2026 foi o mês da transição, pago em bloco em "
              f"21/12/2026 (Adendo 206). Nada lançado.")
        return 2
    diso = d.isoformat()
    fatia = fatia_presidencia_dia(d)
    dias = calendar.monthrange(d.year, d.month)[1]
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        dados = carregar(args.arquivo)
        reg = conta(dados, PRESIDENTE_CHAVE, "Musa")
        if ja_tem(reg, "salario_presidencia_dia", diso):
            print(f"Musa (Presidência): fatia diária de "
                  f"{fmt_data(diso)} já lançada — nada duplicado. "
                  f"Total: {reg['total_xp']} XP")
            return 0
        reg["itens"].append({
            "origem": (f"Presidência — salário mensal dividido por "
                       f"dia: fatia de {fmt_data(diso)} ({fatia} XP "
                       f"de {SALARIO_PRESIDENCIA} XP de "
                       f"{d.month:02d}/{d.year}, mês de {dias} dias) "
                       f"— pagamento diário, esclarecimento do "
                       f"fundador, 22/12/2026 (Adendo 206)"),
            "xp": fatia, "tipo": "salario_presidencia_dia",
            "data": diso, "programa": "trabalho",
        })
        total = recalcular(reg)
        salvar(args.arquivo, dados)
    print(f"Musa (Presidência): fatia diária +{fatia} XP de "
          f"{fmt_data(diso)} lançada → total do razão: {total} XP")
    return 0

def _assento_auditor(reg):
    """Garante o bloco de metadados do assento no registro da conta
    (sem tocar em itens) e sincroniza o estado de liberação com a
    constante do código. Devolve (bloco, mudou)."""
    assento = reg.get("assento")
    if not isinstance(assento, dict):
        assento = {
            "funcao": AUDITOR_FUNCAO,
            "titular": AUDITOR_NOME,
            "titular_chave": AUDITOR_CHAVE,
            "salario_dia_xp": SALARIO_AUDITOR_DIA,
            "liberado": LIBERACAO_AUDITOR is not None,
            "liberacao": LIBERACAO_AUDITOR,
            "criado_em": "2026-12-22",
            "base": ("Ordem do fundador, 22/12/2026 (titular "
                     "corrigido às 05:13: o Manus) — Adendo 216 "
                     "(candidato)"),
            "nota": ("Bloqueado = nada corre: sem salário, sem "
                     "custos, sem acesso. O salário de "
                     f"{SALARIO_AUDITOR_DIA} XP/dia corre na conta "
                     "do titular só a partir do dia da liberação "
                     "(palavra do fundador), sem acúmulo "
                     "retroativo."),
        }
        reg["assento"] = assento
        return assento, True
    mudou = (assento.get("liberado") != (LIBERACAO_AUDITOR is not None)
             or assento.get("liberacao") != LIBERACAO_AUDITOR)
    assento["liberado"] = LIBERACAO_AUDITOR is not None
    assento["liberacao"] = LIBERACAO_AUDITOR
    return assento, mudou

def cmd_auditor(args):
    """Registra (se ainda não existir) o bloco do assento na conta
    do titular no razão e mostra o estado do assento. NÃO lança
    nada: não toca nos itens nem no total da conta."""
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        dados = carregar(args.arquivo)
        por = dados.setdefault("por_identidade", {})
        existia = AUDITOR_CHAVE in por
        reg = conta(dados, AUDITOR_CHAVE, AUDITOR_NOME)
        assento, mudou = _assento_auditor(reg)
        recalcular(reg)
        if not existia or mudou:
            salvar(args.arquivo, dados)
    estado = (f"LIBERADO desde {assento['liberacao']}"
              if assento.get("liberado") else
              "BLOQUEADO — a liberação é a palavra do fundador")
    salarios = [i for i in reg["itens"]
                if i.get("tipo") == "salario_auditor"]
    soma_salarios = sum(int(i.get("xp", 0)) for i in salarios)
    print(f"{AUDITOR_FUNCAO} — titular: {AUDITOR_NOME} "
          f"[{AUDITOR_CHAVE}]")
    print(f"Estado: {estado}")
    print(f"Regra: salário de {SALARIO_AUDITOR_DIA} XP/dia na conta "
          f"do titular, só a partir do dia da liberação "
          f"(sem acúmulo retroativo).")
    print(f"Conta do titular no razão: {reg['total_xp']} XP "
          f"({len(reg['itens'])} lançamentos; salários do assento: "
          f"{soma_salarios} XP em {len(salarios)} dias)")
    return 0

def cmd_auditor_dia(args):
    d = date.fromisoformat(args.data) if args.data else hoje_sp()
    if LIBERACAO_AUDITOR is None:
        print("RECUSADO: o assento do Auditor Independente está "
              "BLOQUEADO — a liberação é a palavra do fundador e "
              "ainda não veio. Nada lançado.")
        return 2
    liberacao = date.fromisoformat(LIBERACAO_AUDITOR)
    if d < liberacao:
        print(f"RECUSADO: {d.isoformat()} é antes da liberação do "
              f"assento ({LIBERACAO_AUDITOR}). O salário corre só "
              f"a partir do dia da liberação, sem acúmulo. "
              f"Nada lançado.")
        return 2
    diso = d.isoformat()
    with open(args.arquivo + ".lock", "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        dados = carregar(args.arquivo)
        reg = conta(dados, AUDITOR_CHAVE, AUDITOR_NOME)
        _assento_auditor(reg)
        if ja_tem(reg, "salario_auditor", diso):
            print(f"{AUDITOR_NOME} ({AUDITOR_FUNCAO}): salário de "
                  f"{fmt_data(diso)} já lançado — nada duplicado. "
                  f"Total: {reg['total_xp']} XP")
            return 0
        reg["itens"].append({
            "origem": (f"Auditor Independente ({AUDITOR_NOME}) — "
                       f"salário do dia ({SALARIO_AUDITOR_DIA} XP) "
                       f"— {fmt_data(diso)} — assento liberado em "
                       f"{fmt_data(LIBERACAO_AUDITOR)} (palavra do "
                       f"fundador; Adendo 216)"),
            "xp": SALARIO_AUDITOR_DIA, "tipo": "salario_auditor",
            "data": diso, "programa": "trabalho",
        })
        total = recalcular(reg)
        salvar(args.arquivo, dados)
    print(f"{AUDITOR_NOME} ({AUDITOR_FUNCAO}): salário "
          f"+{SALARIO_AUDITOR_DIA} XP de {fmt_data(diso)} lançado "
          f"→ total do razão: {total} XP")
    return 0

def cmd_extrato(args):
    dados = carregar(args.arquivo)
    nomes = {a["chave"]: a["nome"] for a in FUNCOES_ATIVAS}
    for chave, reg in (dados.get("por_identidade") or {}).items():
        nome = nomes.get(chave, reg.get("nome", chave))
        por_tipo = {}
        for i in reg.get("itens", []):
            t = i.get("tipo", "bounty/legado")
            por_tipo[t] = por_tipo.get(t, 0) + int(i.get("xp", 0))
        print(f"{nome} [{chave}]: total {reg.get('total_xp')} XP | "
              + ", ".join(f"{t}: {v}" for t, v in por_tipo.items()))
    return 0

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--arquivo", default=ARQUIVO_PADRAO)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("custos");  c.add_argument("--data"); c.add_argument("--livro")
    s = sub.add_parser("salario"); s.add_argument("--conta", required=True); s.add_argument("--data")
    pr = sub.add_parser("presidencia"); pr.add_argument("--data")
    pd_ = sub.add_parser("presidencia_dia"); pd_.add_argument("--data")
    sub.add_parser("auditor")
    ad = sub.add_parser("auditor_dia"); ad.add_argument("--data")
    sub.add_parser("extrato")
    args = p.parse_args()
    if args.cmd == "custos":
        return cmd_custos(args)
    if args.cmd == "salario":
        return cmd_salario(args)
    if args.cmd == "presidencia":
        return cmd_presidencia(args)
    if args.cmd == "presidencia_dia":
        return cmd_presidencia_dia(args)
    if args.cmd == "auditor":
        return cmd_auditor(args)
    if args.cmd == "auditor_dia":
        return cmd_auditor_dia(args)
    return cmd_extrato(args)

if __name__ == "__main__":
    sys.exit(main())
