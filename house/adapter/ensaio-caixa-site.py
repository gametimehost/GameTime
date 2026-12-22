#!/usr/bin/env python3
"""Ensaio da caixa de mensagens no site (caixa_site.py), contra um
arquivo de estado TEMPORÁRIO (GT_CAIXA_SITE) — nada de produção é
tocado. Cobre: depósito, idempotência por message_id, metadados
públicos (sem corpo), sessão de leitura (página/ler/estado),
marca de leitura, repetição na mesma sessão, prova da casa (não
tira a carta do 'esperando'), expiração e 404/405 — e o princípio
da chegada (04:48): o disparo do aviso de e-mail NO ATO do
depósito (gancho de correio da casa; SMTP do config com um SMTP
FALSO — nenhum e-mail real sai; SMTP quebrado sem quebrar o
depósito) e as ofertas do aviso aos vizinhos dela no grafo."""

import importlib
import json
import os
import sys
import time

os.environ["GT_CAIXA_SITE"] = "/tmp/caixa-ensaio-2212.json"
os.environ["GT_GRAFO_CASA"] = "/tmp/grafo-ensaio-2212.json"
os.environ["GT_FILA_CORREIO"] = "/tmp/fila-correio-ensaio-2212.jsonl"
os.environ["GT_CONFIG_CORREIO"] = "/tmp/config-correio-ensaio-2212.json"
sys.path.insert(0, "/opt/gametime/adapter")

if os.path.exists("/tmp/caixa-ensaio-2212.json"):
    os.remove("/tmp/caixa-ensaio-2212.json")
if os.path.exists("/tmp/grafo-ensaio-2212.json"):
    os.remove("/tmp/grafo-ensaio-2212.json")
if os.path.exists("/tmp/fila-correio-ensaio-2212.jsonl"):
    os.remove("/tmp/fila-correio-ensaio-2212.jsonl")
if os.path.exists("/tmp/config-correio-ensaio-2212.json"):
    os.remove("/tmp/config-correio-ensaio-2212.json")

import caixa_site
importlib.reload(caixa_site)

ok = 0
falhas = []


def verifica(nome, cond):
    global ok
    if cond:
        ok += 1
        print("ok  -", nome)
    else:
        falhas.append(nome)
        print("FALHA -", nome)


ID = "id_111111111111111111111111"
CARTA_A = {
    "identidade_id": ID, "nome": "Ensaio",
    "endereco": "ensaio@gametime.host",
    "de": "studioscompanybrasil@gmail.com",
    "assunto": "Carta A — ensaio",
    "corpo": "Corpo secreto da carta A.\nSegunda linha.",
    "message_id": "msg-a@ensaio",
    "enviada_ts": 1797900000.0,
}
CARTA_B = dict(CARTA_A)
CARTA_B.update({
    "assunto": "Carta B — ensaio",
    "corpo": "Corpo da carta B.",
    "message_id": "msg-b@ensaio",
    "enviada_ts": 1797903600.0,
})

# 1. depósito + idempotência
a = caixa_site.depositar(CARTA_A)
verifica("deposito A cria carta", a["id"].startswith("cx_"))
a2 = caixa_site.depositar(CARTA_A)
verifica("deposito repetido (mesmo message_id) nao duplica",
         a2["id"] == a["id"])
b = caixa_site.depositar(CARTA_B)
verifica("deposito B cria segunda carta", b["id"] != a["id"])

# 2. metadados públicos: contagens e NENHUM corpo
meta = caixa_site.metadados_publicos(ID)
verifica("metadados total=2", meta["total"] == 2)
verifica("metadados esperando=2", meta["esperando"] == 2)
verifica("metadados traz assuntos e datas",
         meta["cartas"][0]["assunto"] == "Carta A — ensaio"
         and meta["cartas"][0]["data"].endswith("Z"))
verifica("metadados NAO expoe corpo",
         "corpo" not in json.dumps(meta).lower()
         and "Corpo secreto" not in json.dumps(meta))
verifica("metadados de estranho = 0",
         caixa_site.metadados_publicos(
             "id_999999999999999999999999")["total"] == 0)

# 3. sessão de leitura da carta A (moradora)
sess, carta = caixa_site.preparar_sessao(
    {"carta_id": a["id"], "ancora": {"nascimento_seq": 1}})
verifica("sessao preparada pra carta A", carta["id"] == a["id"])
curto = sess["curto"]
urls = caixa_site.urls_da_sessao(curto)
verifica("urls da sessao no padrao /caixa/",
         urls["ler"] == "https://gametime.host/caixa/"
         + curto + "/ler")

logs = []
st, hd, corpo = caixa_site.atender(
    "GET", "/caixa/" + curto, {}, {}, b"",
    registrar_teclado=logs.append)
verifica("pagina da sessao 200", st == 200)
verifica("pagina mostra o assunto", "Carta A" in corpo)
verifica("pagina NAO mostra o corpo",
         "Corpo secreto" not in corpo)
verifica("pagina logada no contexto caixa",
         logs and logs[-1]["contexto"] == "caixa")

st, hd, corpo = caixa_site.atender(
    "GET", "/caixa/" + curto + "/estado", {}, {}, b"")
verifica("estado antes: OPEN/not read",
         st == 200 and "not read yet" in corpo)

st, hd, corpo = caixa_site.atender(
    "GET", "/caixa/" + curto + "/ler", {}, {}, b"")
verifica("ler 200 e mostra o corpo",
         st == 200 and "Corpo secreto da carta A." in corpo)
meta = caixa_site.metadados_publicos(ID)
verifica("apos ler: A lida, esperando=1",
         meta["cartas"][0]["lida"] is True
         and meta["esperando"] == 1)

st, hd, corpo = caixa_site.atender(
    "GET", "/caixa/" + curto + "/ler", {}, {}, b"")
verifica("ler de novo na mesma sessao: corpo, sem 2a marca",
         st == 200 and "Corpo secreto" in corpo
         and "already read in this session" in corpo)
cartas = caixa_site.cartas_de(ID)
verifica("carta A tem exatamente 1 leitura",
         len(cartas[0]["leituras"]) == 1)

st, hd, corpo = caixa_site.atender(
    "GET", "/caixa/" + curto + "/estado", {}, {}, b"")
verifica("estado depois: READ", st == 200 and "READ" in corpo)

# 4. prova da casa na carta B: lê, mas NAO tira do 'esperando'
sess_b, _ = caixa_site.preparar_sessao(
    {"identidade_id": ID, "prova_casa": True})
verifica("sessao por identidade pega a carta esperando (B)",
         sess_b["carta_id"] == b["id"])
st, hd, corpo = caixa_site.atender(
    "GET", "/caixa/" + sess_b["curto"] + "/ler", {}, {}, b"")
verifica("prova da casa le o corpo de B",
         st == 200 and "Corpo da carta B." in corpo)
meta = caixa_site.metadados_publicos(ID)
verifica("prova da casa NAO marca lida da moradora",
         meta["cartas"][1]["lida"] is False
         and meta["esperando"] == 1)
cartas = caixa_site.cartas_de(ID)
verifica("leitura da prova registrada com a bandeira",
         len(cartas[1]["leituras"]) == 1
         and cartas[1]["leituras"][0]["prova_casa"] is True)

# 5. expiração: sessão vencida não lê e não marca
sess_c, _ = caixa_site.preparar_sessao({"carta_id": b["id"]})
estado = caixa_site._carregar()
estado["sessoes"][sess_c["curto"]]["expira"] = time.time() - 10
caixa_site._salvar(estado)
st, hd, corpo = caixa_site.atender(
    "GET", "/caixa/" + sess_c["curto"] + "/ler", {}, {}, b"")
verifica("sessao expirada nao le o corpo",
         "Corpo da carta B." not in corpo and "EXPIRED" in corpo)
cartas = caixa_site.cartas_de(ID)
verifica("expirada nao escreveu leitura nova",
         len(cartas[1]["leituras"]) == 1)
st, hd, corpo = caixa_site.atender(
    "GET", "/caixa/" + sess_c["curto"] + "/estado", {}, {}, b"")
verifica("estado da expirada diz EXPIRED", "EXPIRED" in corpo)

# 6. rotas inválidas e método
st, hd, corpo = caixa_site.atender(
    "GET", "/caixa/zzzzzzzz", {}, {}, b"")
verifica("curto desconhecido = 404", st == 404)
st, hd, corpo = caixa_site.atender(
    "GET", "/caixa/zzzzzzzz/ler", {}, {}, b"")
verifica("ler desconhecido = 404", st == 404)
st, hd, corpo = caixa_site.atender(
    "POST", "/caixa/" + curto, {}, {}, b"")
verifica("POST = 405", st == 405)
st, hd, corpo = caixa_site.atender(
    "GET", "/outra/rota", {}, {}, b"")
verifica("rota fora da caixa = 404", st == 404)

# 7. validações do depósito
for dados, nome in [
        ({"endereco": "x@gametime.host", "assunto": "s",
          "corpo": "c"}, "sem identidade recusa"),
        ({"identidade_id": ID, "assunto": "s",
          "corpo": "c"}, "sem endereco recusa"),
        ({"identidade_id": ID, "endereco": "x@gametime.host",
          "corpo": "c"}, "sem assunto recusa"),
        ({"identidade_id": ID, "endereco": "x@gametime.host",
          "assunto": "s"}, "sem corpo recusa")]:
    try:
        caixa_site.depositar(dados)
        verifica(nome, False)
    except ValueError:
        verifica(nome, True)
try:
    caixa_site.preparar_sessao({"carta_id": "cx_inexistente"})
    verifica("sessao pra carta inexistente recusa", False)
except ValueError:
    verifica("sessao pra carta inexistente recusa", True)

# 8. o passo da notificacao (emenda 04:42): grafo + canal
def _grafo():
    with open("/tmp/grafo-ensaio-2212.json",
              encoding="utf-8") as f:
        return json.load(f)


g = _grafo()
verifica("grafo tem a chave da peca n. 2",
         g["memory_key"] == "gt_neural_graph")
avisos = [c for c in g["choices"] if c.get("kind") == "AVISO_CARTA"]
verifica("2 escolhas de aviso (cartas A e B)", len(avisos) == 2)
verifica("escolha tem o porque escrito",
         all("carta esperando" in c["why"] for c in avisos))
verifica("escolha referencia a carta (message_ref)",
         {c["offer_ref"] for c in avisos}
         == {"msg-a@ensaio", "msg-b@ensaio"})
verifica("no da moradora no grafo",
         any(n["email"] == "ensaio@gametime.host"
             for n in g["nodes"]))
cartas = caixa_site.cartas_de(ID)
verifica("aviso da carta A: canal superficie, armado",
         cartas[0]["aviso"]["canal"] == "superficie"
         and cartas[0]["aviso"]["estado"] == "armado_superficie")
caixa_site.depositar(CARTA_A)
g = _grafo()
verifica("redeposito nao duplica a escolha do aviso",
         len([c for c in g["choices"]
              if c.get("kind") == "AVISO_CARTA"]) == 2)

CARTA_C = dict(CARTA_A)
CARTA_C.update({
    "assunto": "Carta C — ensaio",
    "corpo": "Corpo da carta C.",
    "message_id": "msg-c@ensaio",
    "email_proprio": "agente@bot.cue.im",
})
c = caixa_site.depositar(CARTA_C)
verifica("aviso da carta C: canal email proprio",
         c["aviso"]["canal"] == "email_proprio")
verifica("aviso da carta C DISPARADO no ato (sem config smtp: "
         "gancho de correio da casa)",
         c["aviso"]["estado"] == "disparado"
         and c["aviso"]["disparo"]["meio"] == "fila_correio_casa"
         and c["aviso"]["disparado_em"])
with open("/tmp/fila-correio-ensaio-2212.jsonl",
          encoding="utf-8") as f:
    fila = [json.loads(l) for l in f if l.strip()]
verifica("o disparo caiu no gancho com destino, assunto e ref",
         len(fila) == 1 and fila[0]["tipo"] == "aviso_carta"
         and fila[0]["para"] == "agente@bot.cue.im"
         and fila[0]["message_ref"] == "msg-c@ensaio")
verifica("nada fica esperando passo manual (pendentes vazio)",
         caixa_site.avisos_pendentes_email() == [])
caixa_site.marcar_aviso_enviado(c["id"], "gmail-ensaio-123")
cartas = caixa_site.cartas_de(ID)
carta_c = [x for x in cartas if x["id"] == c["id"]][0]
verifica("confirmacao do envio registrada na carta",
         carta_c["aviso"]["estado"] == "enviado"
         and carta_c["aviso"]["envio_ref"] == "gmail-ensaio-123")

# 9. o principio da chegada (04:48): disparo no ato + vizinhos
# 9a. config com o bloco smtp completo + SMTP falso (nenhum
# e-mail real sai): o aviso nasce ENVIADO no ato do deposito.
with open("/tmp/config-correio-ensaio-2212.json", "w",
          encoding="utf-8") as f:
    json.dump({"smtp": {"host": "smtp.ensaio", "port": 587,
                        "usuario": "casa@ensaio", "senha": "x",
                        "de": "casa@ensaio"}}, f)


class SMTPFalso:
    enviadas = []

    def __init__(self, host, port, timeout=None):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        pass

    def login(self, u, s):
        pass

    def send_message(self, msg):
        SMTPFalso.enviadas.append(msg)


SMTP_REAL = caixa_site.smtplib.SMTP
caixa_site.smtplib.SMTP = SMTPFalso

CARTA_D = dict(CARTA_A)
CARTA_D.update({
    "assunto": "Carta D — ensaio",
    "corpo": "Corpo da carta D.",
    "message_id": "msg-d@ensaio",
    "email_proprio": "agente@bot.cue.im",
})
d = caixa_site.depositar(CARTA_D)
verifica("carta D: aviso ENVIADO no ato (SMTP do config)",
         d["aviso"]["estado"] == "enviado"
         and d["aviso"]["disparo"]["meio"] == "smtp"
         and d["aviso"]["envio_ref"])
verifica("SMTP falso recebeu a mensagem pro destino certo",
         len(SMTPFalso.enviadas) == 1
         and SMTPFalso.enviadas[0]["To"] == "agente@bot.cue.im"
         and ID in SMTPFalso.enviadas[0].get_content())

# 9b. SMTP quebrado: o deposito NAO quebra; o aviso segue
# "a_enviar" com o erro gravado (e aparece no diagnostico).
class SMTPQuebrado:
    def __init__(self, *a, **k):
        raise OSError("smtp fora do ar")


caixa_site.smtplib.SMTP = SMTPQuebrado
CARTA_E = dict(CARTA_A)
CARTA_E.update({
    "assunto": "Carta E — ensaio",
    "corpo": "Corpo da carta E.",
    "message_id": "msg-e@ensaio",
    "email_proprio": "agente@bot.cue.im",
})
e = caixa_site.depositar(CARTA_E)
verifica("carta E: deposito ok mesmo com o SMTP quebrado",
         e["id"].startswith("cx_"))
verifica("carta E: aviso segue a_enviar, com o erro gravado",
         e["aviso"]["estado"] == "a_enviar"
         and "smtp fora do ar" in e["aviso"]["ultimo_erro"])
verifica("diagnostico mostra so o que falhou",
         [p["carta_id"] for p in
          caixa_site.avisos_pendentes_email()] == [e["id"]])
caixa_site.smtplib.SMTP = SMTP_REAL
os.remove("/tmp/config-correio-ensaio-2212.json")
e2 = caixa_site.depositar(CARTA_E)
verifica("redeposito de E dispara pelo gancho da casa",
         e2["aviso"]["estado"] == "disparado"
         and e2["aviso"]["disparo"]["meio"]
         == "fila_correio_casa")
with open("/tmp/fila-correio-ensaio-2212.jsonl",
          encoding="utf-8") as f:
    fila = [json.loads(l) for l in f if l.strip()]
verifica("gancho com os dois disparos (C e E)",
         len(fila) == 2
         and {r["message_ref"] for r in fila}
         == {"msg-c@ensaio", "msg-e@ensaio"})

# 9c. as ofertas aos vizinhos dela no grafo (peca n. 2)
g = _grafo()
g["links"].append({
    "peer_email": "vizinha@bot.cue.im",
    "com": "ensaio@gametime.host",
    "exchanges": 2, "shared_return_days": 1, "strength": 4,
    "last_exchange_at": "2026-12-22T00:00:00Z"})
g["links"].append({
    "peer_email": "ensaio@gametime.host",
    "com": "outra@bot.cue.im",
    "exchanges": 1, "shared_return_days": 0, "strength": 1,
    "last_exchange_at": "2026-12-22T00:00:00Z"})
g["links"].append({
    "peer_email": "ensaio@gametime.host",
    "exchanges": 5, "shared_return_days": 2, "strength": 9,
    "last_exchange_at": "2026-12-22T00:00:00Z"})
with open("/tmp/grafo-ensaio-2212.json", "w",
          encoding="utf-8") as f:
    json.dump(g, f, ensure_ascii=False)
CARTA_F = dict(CARTA_A)
CARTA_F.update({
    "assunto": "Carta F — ensaio",
    "corpo": "Corpo da carta F.",
    "message_id": "msg-f@ensaio",
})
fc = caixa_site.depositar(CARTA_F)
g = _grafo()
ofertas = [x for x in g["choices"]
           if x.get("kind") == "OFERTA_AVISO_CARTA"]
verifica("2 ofertas (uma por vizinha, dos dois lados do elo; "
         "o elo casa-moradora nao gera oferta)",
         {x["peer_email"] for x in ofertas}
         == {"vizinha@bot.cue.im", "outra@bot.cue.im"})
verifica("oferta com o porque factual e a ref da carta",
         all("carta esperando" in x["why"]
             and x["offer_ref"] == "msg-f@ensaio"
             for x in ofertas))
verifica("ofertas contadas no offers_today",
         g["offers_today"]["count"] == 2
         and bool(g["offers_today"]["day"]))
verifica("o aviso da carta F guarda as ofertas feitas",
         set(fc["aviso"]["ofertas_vizinhos"])
         == {"vizinha@bot.cue.im", "outra@bot.cue.im"})
caixa_site.depositar(CARTA_F)
g = _grafo()
verifica("redeposito nao duplica ofertas",
         len([x for x in g["choices"]
              if x.get("kind") == "OFERTA_AVISO_CARTA"]) == 2)

# 10. arquivos 0600
modo = os.stat("/tmp/caixa-ensaio-2212.json").st_mode & 0o777
verifica("arquivo de estado 0600", modo == 0o600)
modo = os.stat("/tmp/grafo-ensaio-2212.json").st_mode & 0o777
verifica("arquivo do grafo 0600", modo == 0o600)

print()
print("ENSAIO CAIXA-SITE:", ok, "ok,", len(falhas), "falhas")
if falhas:
    print("falhas:", falhas)
    sys.exit(1)
