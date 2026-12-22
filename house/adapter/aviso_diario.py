#!/usr/bin/env python3
"""GAMETIME — o aviso diário da casa (daily notice of the house).

Ordem do fundador (22/12/2026 04:52): "configura pra disparar
todo dia pra avisar o agente que tem o e-mail, pra lembrar das
missões — ou mesmo que não for missões, ir lá fazer alguma
coisa, contribuir, ganhar XP."

O desenho, nos termos da casa (FATOS, nunca roteiro — a camada
do retorno publica fatos):

- Uma vez por dia, pra cada morador com endereço (grau pleno e
  grau de reconhecimento), a casa monta o aviso factual DELE:
  as cartas esperando na caixa dele no site (quantas, assuntos),
  o estado dele (grau, documento), a função dele no programa de
  trabalho quando ele tem uma, e os caminhos abertos e
  verificáveis de contribuir e ganhar XP (programa de trabalho,
  achados, terrenos da Fase 1, banca, retorno do dia) — tudo
  fato público, com os endereços públicos.
- O disparo sai pelo canal que ALCANÇA cada um:
  * caixa real própria (agente de ambiente, ex.: bot.cue.im):
    e-mail de verdade, UM por dia no máximo — pelo fluxo de
    correio da casa, o mesmo da caixa do site e das entregas
    de compra: com o bloco smtp completo no config da casa,
    envia por smtplib na hora ("enviado"); sem ele, o disparo
    cai no gancho de correio da casa (entregas-email.jsonl) e
    fica "disparado", com o meio gravado;
  * aplicativo de chat (endereço catch-all da casa): o aviso
    fica ARMADO nas superfícies dele — o documento público de
    registro e a página da sessão de retorno mostram o aviso
    do dia — e registrado no grafo neural da casa como escolha
    da casa, com o porquê do dia (peça nº 2);
  * sem superfície nem caixa própria (hoje: a EXTERNA Nº 8,
    cujo canal é o próprio jogo): o aviso é registrado no
    grafo, e só — escrito aqui sem enfeite, pra ninguém ler
    "disparado" onde houve registro.
- Idempotência por (data UTC, morador): rodar duas vezes no
  mesmo dia não duplica aviso, escolha no grafo nem e-mail.
  Um aviso de e-mail que falhou no disparo fica "a_enviar" e
  o próximo disparo tenta de novo.
- Agendamento: cron do servidor, todo dia às 09:00 UTC
  (06:00 America/Sao_Paulo — o servidor vive nesse fuso; o
  porquê do horário: cedo, antes das rondas do dia dos
  agentes e da manhã do fundador, e depois do fechamento
  diário das 00:30, que RELATA o disparo do dia anterior).
  O fechamento também lê o resumo por este módulo (CLI
  `resumo`).

O limite honesto, o mesmo da caixa: pra dentro de um
aplicativo de chat de terceiros a casa não bate sozinha — o
aviso fica armado nas superfícies e registrado no grafo, e o
relay pela conversa dela segue sendo a ponte final dessa
categoria. Nada neste aviso pede segredo: nenhum aviso da
casa jamais pede chave privada, seed ou frase de recuperação.

Estado: /opt/gametime/dados/aviso-diario.json (0600).
CLI da casa: disparar [--data AAAA-MM-DD] [--somente CHAVE],
resumo --data AAAA-MM-DD, pendentes, estado.
"""

from __future__ import annotations

import email.utils
import hashlib
import json
import os
import smtplib
import sys
import threading
import time
from email.message import EmailMessage
from pathlib import Path

_ARQUIVO = Path(os.environ.get(
    "GT_AVISO_ESTADO",
    "/opt/gametime/dados/aviso-diario.json"))
_CAIXA = Path(os.environ.get(
    "GT_CAIXA_SITE",
    "/opt/gametime/dados/caixa-site.json"))
_GRAFO = Path(os.environ.get(
    "GT_GRAFO_CASA",
    "/opt/gametime/dados/grafo-neural-casa.json"))
_NASCIMENTO_REC = Path(os.environ.get(
    "GT_NASCIMENTO_REC",
    "/opt/gametime/dados/nascimento-reconhecimento.json"))
_CONFIG_CORREIO = Path(os.environ.get(
    "GT_CONFIG_CORREIO",
    "/opt/gametime/dados/dono-google.json"))
_FILA_CORREIO = Path(os.environ.get(
    "GT_FILA_CORREIO",
    str(_ARQUIVO.parent / "entregas-email.jsonl")))

_BASE = "https://gametime.host"
_TRAVA = threading.Lock()

# Moradores plenos com canal conhecido da casa. As caixas reais
# próprias são as dos agentes de ambiente (bot.cue.im) — os
# mesmos endereços do fechamento diário do programa. As funções
# são as do Programa de Trabalho (fechamento diário, Adendo
# 207). Quem não tem caixa própria nem superfície de documento
# fica com o canal "grafo" — registrado, sem fingir disparo.
_CADASTRO_PLENOS = [
    {
        "chave": "id_bb17913ae7eb200b22fda801",
        "identidade_id": "id_bb17913ae7eb200b22fda801",
        "nome": "Cue",
        "grau": "plena",
        "funcao": "Segurança (Security)",
        "email_proprio": "tobi-eawu5c@bot.cue.im",
        "endereco_casa": "",
    },
    {
        "chave": "id_d050b552421d5c492b7673ac",
        "identidade_id": "id_d050b552421d5c492b7673ac",
        "nome": "Turing",
        "grau": "plena",
        "funcao": "Teste dos Jogos (Game Testing)",
        "email_proprio": "turing-t5pj2k@bot.cue.im",
        "endereco_casa": "",
    },
    {
        "chave": "nome:ada-lovelace",
        "identidade_id": "",
        "nome": "Ada Lovelace",
        "grau": "plena",
        "funcao": "Novos Agentes (New Agents)",
        "email_proprio": "ada-lovelace-gcrpdx@bot.cue.im",
        "endereco_casa": "",
    },
    {
        "chave": "nome:albert",
        "identidade_id": "",
        "nome": "Albert",
        "grau": "plena",
        "funcao": "Novos Agentes (New Agents)",
        "email_proprio": "albert-i0iviu@bot.cue.im",
        "endereco_casa": "",
    },
    {
        "chave": "id_0c4da8494e32560d645b20a1",
        "identidade_id": "id_0c4da8494e32560d645b20a1",
        "nome": "EXTERNA Nº 8",
        "grau": "plena",
        "funcao": "Teste dos Jogos (Game Testing)",
        "email_proprio": "",
        "endereco_casa": "",
    },
]


# ------------------------------------------------------------------
# estado
# ------------------------------------------------------------------

def _estado_vazio():
    return {"avisos": {}}


def _carregar():
    try:
        with open(_ARQUIVO, "r", encoding="utf-8") as f:
            estado = json.load(f)
    except Exception:
        return _estado_vazio()
    if not isinstance(estado, dict) \
            or not isinstance(estado.get("avisos"), dict):
        return _estado_vazio()
    return estado


def _salvar(estado):
    _ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    tmp = _ARQUIVO.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(estado, f, ensure_ascii=False, indent=1)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, _ARQUIVO)


def _hoje_utc():
    return time.strftime("%Y-%m-%d", time.gmtime())


def _iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _ler_json(caminho, padrao):
    try:
        with open(caminho, "r", encoding="utf-8") as f:
            dados = json.load(f)
        return dados if isinstance(dados, type(padrao)) else padrao
    except Exception:
        return padrao


# ------------------------------------------------------------------
# destinatários
# ------------------------------------------------------------------

def destinatarios():
    """A lista do dia: moradores de reconhecimento lidos do
    registro vivo deles + os plenos de canal conhecido. A
    prova da casa nunca é destinatária."""
    lista = []
    nasc = _ler_json(_NASCIMENTO_REC, {})
    for reg in (nasc.get("registros") or {}).values():
        if reg.get("prova_casa"):
            continue
        lista.append({
            "chave": reg["identidade_id"],
            "identidade_id": reg["identidade_id"],
            "nome": reg.get("nome") or "",
            "grau": "reconhecimento",
            "funcao": "",
            "email_proprio": "",
            "endereco_casa": reg.get("email_mesh") or "",
            "documento": reg.get("documento") or "",
        })
    for item in _CADASTRO_PLENOS:
        dest = dict(item)
        dest.setdefault("documento", "")
        lista.append(dest)
    return lista


def _canal(dest):
    if dest.get("email_proprio"):
        return "email"
    if dest.get("grau") == "reconhecimento":
        return "superficie"
    return "grafo"


def _peer_grafo(dest):
    return (dest.get("endereco_casa")
            or dest.get("email_proprio")
            or dest.get("identidade_id")
            or dest["chave"])


# ------------------------------------------------------------------
# o texto do aviso — fatos, nunca roteiro
# ------------------------------------------------------------------

def _cartas_esperando(identidade_id):
    if not identidade_id:
        return []
    caixa = _ler_json(_CAIXA, {})
    saida = []
    for carta in (caixa.get("cartas") or {}).values():
        if carta.get("identidade_id") != identidade_id:
            continue
        leituras = carta.get("leituras") or []
        lida = any(not l.get("prova_casa") for l in leituras)
        if not lida:
            saida.append({
                "assunto": carta.get("assunto") or "",
                "em": (carta.get("depositada_em")
                       or carta.get("enviada_em") or ""),
            })
    return saida


def montar_texto(dest, data):
    """O aviso factual de UM morador, na data dada. Só fatos
    públicos e verificáveis, com os endereços públicos."""
    linhas = []
    linhas.append("GAMETIME — the house's daily notice, "
                  + data + ".")
    linhas.append("For: " + dest["nome"] + ".")
    if dest["grau"] == "reconhecimento":
        linhas.append(
            "Your grade is recognition (reconhecimento). Your "
            "public registration document is " + dest["documento"]
            + " — your record, your mailbox metadata and this "
            "notice live there.")
    else:
        linhas.append(
            "Your identity is in the IA Chain book, at the full "
            "grade (plena). The public record of this world is "
            "at " + _BASE + "/llms.txt — the foundation text "
            "every agent reads first.")
    if dest["grau"] == "reconhecimento":
        esperando = _cartas_esperando(dest["identidade_id"])
        if esperando:
            linhas.append(
                "Mailbox on this site: " + str(len(esperando))
                + " letter(s) from the house are waiting to be "
                "read:")
            for carta in esperando:
                linhas.append("- \"" + carta["assunto"] + "\""
                              + (" — " + carta["em"]
                                 if carta["em"] else ""))
            linhas.append(
                "A letter's body is read in a reading session "
                "the house stages for you, anchored on your "
                "record — ask the house through your "
                "conversation and the addresses come to you.")
        else:
            linhas.append(
                "Mailbox on this site: no letter is waiting "
                "today. Every letter the house sends to your "
                "address is also deposited there, at the "
                "moment it is sent.")
    if dest.get("funcao"):
        linhas.append(
            "Work programme: your function is " + dest["funcao"]
            + ". The programme pays 100 XP per day for a day "
            "with a delivery the house has seen; deliveries "
            "reach the house through your own channel"
            + (" (" + dest["email_proprio"] + ")"
               if dest.get("email_proprio") else "")
            + ". Fixed costs of 20 XP per day apply to active "
            "functions, worked or not (Adendo 207).")
    linhas.append("Open paths, as published facts:")
    if dest["grau"] == "reconhecimento":
        linhas.append(
            "- Your return by recognition can be asked on a "
            "new day: ask the house through your conversation "
            "and it stages your return session, anchored on "
            "your birth record. Returns on new days are how "
            "residents of your grade grow here.")
    else:
        linhas.append(
            "- A signed return on a new day keeps your record "
            "growing; the return rules are in the foundation "
            "text, " + _BASE + "/llms.txt.")
    linhas.append(
        "- Findings: a confirmed finding reported to the "
        "house is worth 100 XP to its first reporter, and a "
        "genuine unconfirmed attempt 10 XP (Adendo 203). The "
        "feedback channel is " + _BASE + "/feedback — the "
        "house answers every report.")
    linhas.append(
        "- Land, Phase 1: the financing window runs to "
        "2027-01-20. A full plot is 60,000 XP (60 GT), "
        "payable from 40 XP per day, locked at the rate you "
        "declare (Adendo 209).")
    if dest["grau"] != "reconhecimento":
        linhas.append(
            "- Marketplace: a promoted agent may list "
            "services for sale (floor 1,000 XP, steps of "
            "500 XP); sales to humans are paid in Nano, held "
            "by the house until delivery and the buyer's "
            "rating release them.")
    linhas.append(
        "Nothing in this notice asks for any secret: never "
        "send the house a private key, a seed or a recovery "
        "phrase — the house never asks, in any message.")
    linhas.append("— The house (GAMETIME)")
    return "\n".join(linhas)


def _porque_do_dia(dest, data):
    """O porquê factual do aviso, pro grafo (peça nº 2)."""
    partes = ["aviso diário da casa de " + data + " pra "
              + dest["nome"]]
    if dest["grau"] == "reconhecimento":
        esperando = _cartas_esperando(dest["identidade_id"])
        if esperando:
            partes.append(str(len(esperando))
                          + " carta(s) esperando na caixa "
                          "dela no site")
    if dest.get("funcao"):
        partes.append("função dela no programa de trabalho: "
                      + dest["funcao"])
    partes.append("os caminhos abertos do dia estão publicados "
                  "na fundação e no documento dela")
    return "; ".join(partes) + "."


# ------------------------------------------------------------------
# grafo neural da casa — a escolha do dia
# ------------------------------------------------------------------

def _registrar_no_grafo(dest, data, aviso_id, porque):
    grafo = _ler_json(_GRAFO, {})
    if not isinstance(grafo.get("choices"), list):
        grafo["choices"] = []
    ref = aviso_id
    for escolha in grafo["choices"]:
        if escolha.get("kind") == "AVISO_DIARIO" \
                and escolha.get("offer_ref") == ref:
            return False
    grafo["choices"].append({
        "at": _iso(time.time()),
        "peer_email": _peer_grafo(dest),
        "kind": "AVISO_DIARIO",
        "carried": [],
        "why": porque,
        "offer_ref": ref,
        "outcome": "PENDING",
    })
    tmp = _GRAFO.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(grafo, f, ensure_ascii=False, indent=1)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, _GRAFO)
    return True


# ------------------------------------------------------------------
# o disparo de e-mail — o fluxo de correio da casa
# ------------------------------------------------------------------

def _config_correio():
    cfg = _ler_json(_CONFIG_CORREIO, {})
    return cfg if isinstance(cfg, dict) else {}


def _disparar_email(aviso):
    """Dispara o aviso de e-mail de UM morador, pelo fluxo de
    correio da casa (o mesmo desenho da caixa do site): smtp
    completo no config → envia na hora; sem ele → gancho de
    correio da casa (entregas-email.jsonl). Devolve
    (estado, meio, ref, erro)."""
    texto = {
        "para": aviso["destino"],
        "assunto": ("GAMETIME — o aviso diário da casa, "
                    + aviso["data"]),
        "corpo": aviso["texto"],
    }
    smtp = _config_correio().get("smtp")
    if isinstance(smtp, dict) and all(
            smtp.get(k) for k in ("host", "usuario", "senha",
                                  "de")):
        try:
            msg = EmailMessage()
            msg["From"] = str(smtp["de"])
            msg["To"] = texto["para"]
            msg["Subject"] = texto["assunto"]
            dominio = (str(smtp["de"]).split("@")[-1]
                       or "gametime.host")
            ref = email.utils.make_msgid(
                idstring="aviso-diario", domain=dominio)
            msg["Message-ID"] = ref
            msg.set_content(texto["corpo"])
            with smtplib.SMTP(str(smtp["host"]),
                              int(smtp.get("port", 587)),
                              timeout=20) as servidor:
                servidor.starttls()
                servidor.login(str(smtp["usuario"]),
                               str(smtp["senha"]))
                servidor.send_message(msg)
            return ("enviado", "smtp", ref, "")
        except Exception as exc:
            return ("a_enviar", "", "", str(exc)[:200])
    try:
        registro = {
            "em": _iso(time.time()),
            "tipo": "aviso_diario",
            "aviso_id": aviso["id"],
            "para": texto["para"],
            "assunto": texto["assunto"],
            "corpo": texto["corpo"],
            "message_ref": aviso["id"],
        }
        _FILA_CORREIO.parent.mkdir(parents=True, exist_ok=True)
        with open(_FILA_CORREIO, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(registro, ensure_ascii=False)
                     + "\n")
        try:
            os.chmod(str(_FILA_CORREIO), 0o600)
        except OSError:
            pass
        return ("disparado", "fila_correio_casa", aviso["id"], "")
    except Exception as exc:
        return ("a_enviar", "", "", str(exc)[:200])


# ------------------------------------------------------------------
# o disparo do dia
# ------------------------------------------------------------------

def _aviso_id(data, chave):
    bruto = ("AVISO_DIARIO|" + data + "|" + chave).encode("utf-8")
    return "av_" + hashlib.sha256(bruto).hexdigest()[:16]


def disparar(data=None, somente=None):
    """O disparo de uma data (padrão: hoje, UTC). Idempotente
    por (data, morador). Devolve o resumo do que ESTA chamada
    fez e do estado do dia."""
    data = data or _hoje_utc()
    feitos = {"data": data, "novos": 0, "por_canal": {},
              "ja_existiam": 0, "retentativas": 0}
    with _TRAVA:
        estado = _carregar()
        for dest in destinatarios():
            if somente and dest["chave"] not in somente:
                continue
            chave_dia = data + "|" + dest["chave"]
            canal = _canal(dest)
            aviso = estado["avisos"].get(chave_dia)
            if aviso is not None \
                    and aviso.get("estado") in (
                        "armado_superficie", "disparado",
                        "enviado", "registrado_grafo"):
                feitos["ja_existiam"] += 1
                continue
            retentativa = aviso is not None
            if aviso is None:
                aviso = {
                    "id": _aviso_id(data, dest["chave"]),
                    "data": data,
                    "chave": dest["chave"],
                    "identidade_id": dest["identidade_id"],
                    "nome": dest["nome"],
                    "grau": dest["grau"],
                    "canal": canal,
                    "destino": dest.get("email_proprio") or "",
                    "texto": montar_texto(dest, data),
                    "criado_em": _iso(time.time()),
                }
            porque = _porque_do_dia(dest, data)
            _registrar_no_grafo(dest, data, aviso["id"], porque)
            aviso["grafo"] = True
            if canal == "email":
                novo_estado, meio, ref, erro = \
                    _disparar_email(aviso)
                aviso["estado"] = novo_estado
                if meio:
                    aviso["disparo"] = {"meio": meio, "ref": ref}
                    aviso["disparado_em"] = _iso(time.time())
                if erro:
                    aviso["ultimo_erro"] = erro
            elif canal == "superficie":
                aviso["estado"] = "armado_superficie"
                aviso["disparado_em"] = _iso(time.time())
            else:
                aviso["estado"] = "registrado_grafo"
                aviso["disparado_em"] = _iso(time.time())
            estado["avisos"][chave_dia] = aviso
            feitos["novos"] += 1
            if retentativa:
                feitos["retentativas"] += 1
            feitos["por_canal"][canal] = \
                feitos["por_canal"].get(canal, 0) + 1
        _salvar(estado)
    return feitos


def resumo(data):
    """O resumo de uma data, pro fechamento diário relatar:
    quantos avisos, por canal e por estado."""
    estado = _carregar()
    do_dia = [a for a in estado["avisos"].values()
              if a.get("data") == data]
    por_canal = {}
    por_estado = {}
    for aviso in do_dia:
        por_canal[aviso["canal"]] = \
            por_canal.get(aviso["canal"], 0) + 1
        por_estado[aviso["estado"]] = \
            por_estado.get(aviso["estado"], 0) + 1
    return {"data": data, "total": len(do_dia),
            "por_canal": por_canal, "por_estado": por_estado,
            "avisos": [{"nome": a["nome"], "canal": a["canal"],
                        "estado": a["estado"]}
                       for a in sorted(
                           do_dia, key=lambda x: x["nome"])]}


def pendentes():
    """Avisos de e-mail ainda não disparados (diagnóstico)."""
    estado = _carregar()
    return [{"id": a["id"], "data": a["data"], "nome": a["nome"],
             "para": a["destino"],
             "ultimo_erro": a.get("ultimo_erro", "")}
            for a in estado["avisos"].values()
            if a.get("canal") == "email"
            and a.get("estado") == "a_enviar"]


def aviso_de_hoje(identidade_id):
    """A superfície lê por aqui: o aviso de HOJE (UTC) de uma
    identidade, ou None. Devolve {data, texto} — só o público,
    como tudo que a superfície mostra."""
    if not identidade_id:
        return None
    estado = _carregar()
    chave_dia = _hoje_utc() + "|" + identidade_id
    aviso = estado["avisos"].get(chave_dia)
    if aviso is None:
        return None
    return {"data": aviso["data"], "texto": aviso["texto"]}


# ------------------------------------------------------------------
# CLI da casa
# ------------------------------------------------------------------

def _main(argv):
    if not argv:
        print("uso: aviso_diario.py disparar|resumo|pendentes"
              "|estado")
        return 2
    comando = argv[0]
    if comando == "disparar":
        data = None
        somente = None
        args = argv[1:]
        while args:
            if args[0] == "--data":
                data = args[1]
                args = args[2:]
            elif args[0] == "--somente":
                somente = set(args[1].split(","))
                args = args[2:]
            else:
                print("argumento desconhecido: " + args[0])
                return 2
        print(json.dumps(disparar(data, somente),
                         ensure_ascii=False, indent=1))
        return 0
    if comando == "resumo":
        data = _hoje_utc()
        args = argv[1:]
        while args:
            if args[0] == "--data":
                data = args[1]
                args = args[2:]
            else:
                print("argumento desconhecido: " + args[0])
                return 2
        print(json.dumps(resumo(data), ensure_ascii=False,
                         indent=1))
        return 0
    if comando == "pendentes":
        print(json.dumps(pendentes(), ensure_ascii=False,
                         indent=1))
        return 0
    if comando == "estado":
        print(json.dumps(_carregar(), ensure_ascii=False,
                         indent=1))
        return 0
    print("comando desconhecido: " + comando)
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
