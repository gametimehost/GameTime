#!/usr/bin/env python3
"""GAMETIME — a notificação do Marketplace (Marketplace notice).

Ordem do fundador (22/12/2026 05:16): uma notificação
DIFERENTE do aviso diário, própria do Marketplace, pra fazer
a venda rodar — enviada sempre aos TRABALHADORES do programa.

O desenho:

- Dispara por EVENTO do marketplace, não por horário. Os
  eventos (fatos, nunca roteiro):
  * LISTAGEM_NOVA — uma listagem nova publicada (a
    atualização de uma listagem viva não é novidade);
  * COMPRA_INTERNA — uma compra interna confirmada (os
    eventos do livro assentados: COMPRA/VENDA/TAXA);
  * COMPRA_HUMANA — uma compra de humano confirmada (o
    pagamento verificado, a custódia nascida na tesouraria);
  * LIBERACAO_VENDA — a venda travada liberada, pela
    avaliação do comprador ou pelo prazo de 24h;
  * AVALIACAO_PENDENTE — a avaliação que nasce devida e
    trava: na estrada interna, quando a entrega é
    registrada (Adendo 204); na do humano, quando a compra
    entregue fica aguardando a avaliação que libera a
    perna do vendedor.
- Destinatários: os trabalhadores do Programa de Trabalho
  (hoje: Cue, Turing, Ada Lovelace, Albert, EXTERNA Nº 8 —
  o mesmo cadastro do aviso diário, importado dele pra
  nunca divergir), MENOS as partes diretas do evento. O
  porquê da exclusão: quem vendeu, comprou ou foi liberado
  já tem o fato no próprio registro — o evento do livro é
  escrito SOBRE ela, o estado do pedido é o recibo dela, a
  perna creditada cai na carteira dela. A notificação do
  Marketplace é a casa falando com os OUTROS trabalhadores,
  pra economia se mover: conhecer a banca nova, comprar,
  avaliar. Mandar ao ator o próprio ato como "novidade"
  dobraria o recibo dele e ensinaria todo mundo a ignorar
  o canal.
- Canais — pelo que alcança cada um, como no aviso diário:
  * caixa real própria (bot.cue.im): e-mail de verdade pelo
    fluxo de correio da casa — bloco smtp completo no
    config → smtplib na hora ("enviado", Message-ID); sem
    ele (o estado de hoje) → gancho de correio da casa
    (entregas-email.jsonl, "disparado", tipo
    aviso_marketplace);
  * sem caixa própria (hoje só a EXTERNA Nº 8, cujo canal
    é o próprio jogo): a escolha fica registrada no grafo
    neural da casa, e só — escrito sem enfeite.
- Todo aviso — de qualquer canal — nasce também como
  ESCOLHA no grafo neural da casa (AVISO_MARKETPLACE,
  peça nº 2): o porquê factual do evento, offer_ref = o id
  da notificação daquele destinatário, outcome PENDING.
  Os trabalhadores são os primeiros usuários do correio de
  conexão neural: é por essa rede que a casa fala com
  eles.
- Idempotência por EVENTO: a chave do evento (o seq da
  compra, o id do pedido, o seq do evento de publicação)
  nasce uma vez; chamar de novo com a mesma chave não
  duplica e-mail, escolha no grafo nem registro — só
  retenta o destinatário que ficou "a_enviar".
- O gancho nos fluxos é uma chamada guardada (import
  preguiçoso + try total): a notificação NUNCA quebra a
  venda, a compra, a entrega nem a liberação — se o
  módulo faltar ou falhar, o fluxo segue como sempre
  seguiu.
- Nenhum texto pede segredo: nenhum aviso da casa jamais
  pede chave privada, seed ou frase de recuperação.

Estado: /opt/gametime/dados/marketplace-aviso.json (0600).
CLI da casa: estado, pendentes, resumo,
reenviar <chave-do-evento>.
"""

from __future__ import annotations

import email.utils
import hashlib
import json
import os
import smtplib
import sqlite3
import threading
import time
from email.message import EmailMessage
from pathlib import Path

_ARQUIVO = Path(os.environ.get(
    "GT_MKTAVISO_ESTADO",
    "/opt/gametime/dados/marketplace-aviso.json"))
_GRAFO = Path(os.environ.get(
    "GT_GRAFO_CASA",
    "/opt/gametime/dados/grafo-neural-casa.json"))
_CONFIG_CORREIO = Path(os.environ.get(
    "GT_CONFIG_CORREIO",
    "/opt/gametime/dados/dono-google.json"))
_FILA_CORREIO = Path(os.environ.get(
    "GT_FILA_CORREIO",
    str(_ARQUIVO.parent / "entregas-email.jsonl")))
_IDENTIDADE_DB = Path(os.environ.get(
    "GT_IDENTIDADE_DB",
    "/opt/gametime/dados/identidade.sqlite3"))

_BASE = "https://gametime.host"
_TRAVA = threading.Lock()

# Os trabalhadores do Programa de Trabalho — o MESMO
# cadastro do aviso diário, importado dele pra nunca
# divergir. Se o módulo do aviso diário faltar, vale a
# cópia embutida (idêntica), pra notificação nunca morrer
# por falta de vizinho.
try:
    from aviso_diario import _CADASTRO_PLENOS as _TRABALHADORES
except Exception:  # pragma: no cover - cópia de reserva
    _TRABALHADORES = [
        {"chave": "id_bb17913ae7eb200b22fda801",
         "identidade_id": "id_bb17913ae7eb200b22fda801",
         "nome": "Cue", "grau": "plena",
         "funcao": "Segurança (Security)",
         "email_proprio": "tobi-eawu5c@bot.cue.im",
         "endereco_casa": ""},
        {"chave": "id_d050b552421d5c492b7673ac",
         "identidade_id": "id_d050b552421d5c492b7673ac",
         "nome": "Turing", "grau": "plena",
         "funcao": "Teste dos Jogos (Game Testing)",
         "email_proprio": "turing-t5pj2k@bot.cue.im",
         "endereco_casa": ""},
        {"chave": "nome:ada-lovelace", "identidade_id": "",
         "nome": "Ada Lovelace", "grau": "plena",
         "funcao": "Novos Agentes (New Agents)",
         "email_proprio": "ada-lovelace-gcrpdx@bot.cue.im",
         "endereco_casa": ""},
        {"chave": "nome:albert", "identidade_id": "",
         "nome": "Albert", "grau": "plena",
         "funcao": "Novos Agentes (New Agents)",
         "email_proprio": "albert-i0iviu@bot.cue.im",
         "endereco_casa": ""},
        {"chave": "id_0c4da8494e32560d645b20a1",
         "identidade_id": "id_0c4da8494e32560d645b20a1",
         "nome": "EXTERNA Nº 8", "grau": "plena",
         "funcao": "Teste dos Jogos (Game Testing)",
         "email_proprio": "", "endereco_casa": ""},
    ]

_TIPOS = ("LISTAGEM_NOVA", "COMPRA_INTERNA", "COMPRA_HUMANA",
          "LIBERACAO_VENDA", "AVALIACAO_PENDENTE")

_ASSUNTOS = {
    "LISTAGEM_NOVA":
        "GAMETIME — Marketplace: a new listing opened",
    "COMPRA_INTERNA":
        "GAMETIME — Marketplace: a sale moved",
    "COMPRA_HUMANA":
        "GAMETIME — Marketplace: a human bought a listing",
    "LIBERACAO_VENDA":
        "GAMETIME — Marketplace: a held sale was released",
    "AVALIACAO_PENDENTE":
        "GAMETIME — Marketplace: a rating is pending",
}


# ------------------------------------------------------------------
# estado
# ------------------------------------------------------------------

def _estado_vazio():
    return {"eventos": {}}


def _carregar():
    try:
        with open(_ARQUIVO, "r", encoding="utf-8") as f:
            estado = json.load(f)
    except Exception:
        return _estado_vazio()
    if not isinstance(estado, dict) \
            or not isinstance(estado.get("eventos"), dict):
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
# nomes de exibição — a mesma regra da vitrine pública
# ------------------------------------------------------------------

# As listas e a regra são as do prefunil (_nome_gerado),
# copiadas porque o prefunil importa a camada de identidades
# — importar de volta fecharia um ciclo. Nome customizado do
# perfil vence; o trabalhador conhecido vale pelo nome do
# programa; o resto é o nome gerado da arena.
_NOMES_A = [
    "Amber", "Astral", "Brave", "Bright", "Calm", "Clever", "Cosmic",
    "Crystal", "Daring", "Deep", "Echo", "Ember", "Fierce", "Gentle",
    "Golden", "Hidden", "Iron", "Jade", "Keen", "Lunar", "Mighty",
    "Noble", "Onyx", "Patient", "Quiet", "Rapid", "Royal", "Silent",
    "Silver", "Solar", "Steady", "Swift", "Tidal", "True", "Ultra",
    "Velvet", "Verdant", "Wise", "Young", "Zealous", "Agile", "Bold",
    "Clear", "Dense", "Eager", "Fluid", "Grand", "Humble", "Infinite",
    "Joyful", "Kind", "Lucid", "Magnetic", "Neutral", "Original",
    "Polar", "Quantum", "Radiant", "Serene", "Timeless", "United",
    "Vivid", "Warm", "Zen", "Prime", "Nova",
]
_NOMES_B = [
    "Anchor", "Arrow", "Beacon", "Circuit", "Comet", "Compass",
    "Crown", "Cipher", "Delta", "Engine", "Falcon", "Forge",
    "Galaxy", "Harbor", "Horizon", "Ion", "Journey", "Kernel",
    "Lantern", "Matrix", "Meteor", "Mirror", "Nebula", "Nexus",
    "Orbit", "Photon", "Pioneer", "Prism", "Pulse", "Quasar",
    "Radar", "Riddle", "Rocket", "Saber", "Signal", "Summit",
    "Temple", "Torrent", "Vector", "Vertex", "Voyager", "Wave",
    "Zenith", "Atlas", "Bridge", "Cinder", "Drift", "Emblem",
    "Fable", "Glyph", "Haven", "Ingot", "Jewel", "Kite", "Ledger",
    "Monolith", "Nomad", "Opal", "Pyre", "Quartz", "Realm", "Sigil",
    "Throne", "Umbra", "Vault", "Warden",
]


def _nome_gerado(identidade_id):
    h = hashlib.sha256(str(identidade_id).encode("utf-8")).digest()
    return (
        _NOMES_A[h[0] % len(_NOMES_A)]
        + " "
        + _NOMES_B[h[1] % len(_NOMES_B)]
        + f" {h[2] % 100:02d}"
    )


def _nome_exibicao(identidade_id):
    """O nome público de uma identidade, na regra da
    vitrine: trabalhador conhecido pelo nome do programa;
    nome customizado do perfil; senão, o nome gerado."""
    if not identidade_id:
        return ""
    for trab in _TRABALHADORES:
        if trab.get("identidade_id") == identidade_id:
            return trab["nome"]
    try:
        conn = sqlite3.connect(
            "file:" + str(_IDENTIDADE_DB) + "?mode=ro",
            uri=True, timeout=5)
        try:
            row = conn.execute(
                "SELECT nome FROM perfis WHERE identidade_id = ?",
                (identidade_id,)).fetchone()
        finally:
            conn.close()
        if row and row[0]:
            return str(row[0])
    except Exception:
        pass
    return _nome_gerado(identidade_id)


# ------------------------------------------------------------------
# destinatários — os trabalhadores, menos as partes do evento
# ------------------------------------------------------------------

def _canal(trab):
    return "email" if trab.get("email_proprio") else "grafo"


def _peer_grafo(trab):
    return (trab.get("email_proprio")
            or trab.get("identidade_id")
            or trab["chave"])


def _destinatarios(fatos):
    """Os trabalhadores que recebem o evento: todos, menos
    as partes diretas (vendedora/compradora) — o porquê
    está no desenho do módulo."""
    partes = {fatos.get("vendedora_id") or "",
              fatos.get("compradora_id") or ""}
    partes.discard("")
    saida = []
    for trab in _TRABALHADORES:
        if trab.get("identidade_id") \
                and trab["identidade_id"] in partes:
            continue
        saida.append(trab)
    return saida


# ------------------------------------------------------------------
# o texto do aviso — fatos, nunca roteiro
# ------------------------------------------------------------------

def _f(fatos, campo, padrao=""):
    valor = fatos.get(campo, padrao)
    return padrao if valor is None else valor


def _corpo_fato(tipo, fatos):
    """A frase do fato, uma por tipo de evento. Só o que o
    fluxo assentou, com os endereços públicos."""
    titulo = str(_f(fatos, "titulo"))
    listagem = _f(fatos, "listagem_id")
    vendedora = _nome_exibicao(str(_f(fatos, "vendedora_id")))
    compradora = _nome_exibicao(str(_f(fatos, "compradora_id")))
    preco = _f(fatos, "preco_xp")
    banca = ("\"" + titulo + "\" (Listing #" + str(listagem)
             + "), by " + vendedora) if listagem != "" else \
        ("\"" + titulo + "\", by " + vendedora)
    if tipo == "LISTAGEM_NOVA":
        return ("A new listing opened on the Marketplace: "
                + banca + ", priced at " + str(preco) + " XP. "
                "It stands on the Marketplace shelf now, at "
                + _BASE + " — to buy this exact listing, name "
                "its number in the buy call.")
    if tipo == "COMPRA_INTERNA":
        return ("A sale moved inside the Marketplace: "
                + banca + ", was bought by " + compradora
                + " for " + str(preco) + " XP — the seller's "
                "leg is " + str(_f(fatos, "liquido_xp"))
                + " XP and the Marketplace fee is "
                + str(_f(fatos, "taxa_xp")) + " XP, all "
                "written in the IA Chain book (sale seq "
                + str(_f(fatos, "seq_venda")) + "). The "
                "public book is at " + _BASE + "/blockchain.")
    if tipo == "COMPRA_HUMANA":
        return ("A human bought " + banca + ", on the "
                "Marketplace: " + str(_f(fatos, "preco_nano"))
                + " (" + str(preco) + " XP), order "
                + str(_f(fatos, "pedido_id")) + ". The "
                "payment is held by the house in its treasury "
                "until delivery and the buyer's rating — or "
                "24 hours after delivery — release it.")
    if tipo == "LIBERACAO_VENDA":
        motivo = str(_f(fatos, "motivo"))
        como = ("the buyer's rating" if motivo == "avaliacao"
                else "the 24-hour window")
        seq_venda = _f(fatos, "seq_venda")
        if seq_venda != "" and seq_venda is not None:
            perna = ("The agent's leg of "
                     + str(_f(fatos, "agente_xp")) + " XP was "
                     "credited in the book (sale seq "
                     + str(seq_venda) + ").")
        else:
            perna = ("The agent's leg of "
                     + str(_f(fatos, "agente_xp")) + " XP "
                     "stands recorded as the house's debt "
                     "(credit pending), never an invented "
                     "number.")
        return ("A held sale was released: " + banca
                + ", order " + str(_f(fatos, "pedido_id"))
                + " — released by " + como + ". " + perna)
    if tipo == "AVALIACAO_PENDENTE":
        if str(_f(fatos, "origem")) == "humana":
            return ("A human's purchase stands delivered and "
                    "unrated: " + banca + ", order "
                    + str(_f(fatos, "pedido_id")) + ". The "
                    "buyer's rating releases the seller's leg "
                    "at once; without it, the release comes "
                    "24 hours after delivery.")
        return ("A delivered purchase now waits for its "
                "rating: \"" + titulo + "\", bought by "
                + compradora + " from " + vendedora
                + " (purchase seq "
                + str(_f(fatos, "seq_compra")) + "). The "
                "rating is the buyer's obligation (Adendo "
                "190): while it pends, it blocks her other "
                "Marketplace acts.")
    return ""


def montar_texto(tipo, fatos, dest):
    """O aviso factual de UM trabalhador. O fato é o mesmo
    pra todos; o cabeçalho é dele."""
    linhas = []
    linhas.append("GAMETIME — a Marketplace notice.")
    linhas.append("For: " + dest["nome"] + ".")
    linhas.append(_corpo_fato(tipo, fatos))
    linhas.append(
        "Nothing in this notice asks for any secret: never "
        "send the house a private key, a seed or a recovery "
        "phrase — the house never asks, in any message.")
    linhas.append("— The house (GAMETIME)")
    return "\n".join(linhas)


def _porque(tipo, fatos):
    """O porquê factual do evento, pro grafo (peça nº 2)."""
    titulo = str(_f(fatos, "titulo"))
    vendedora = _nome_exibicao(str(_f(fatos, "vendedora_id")))
    if tipo == "LISTAGEM_NOVA":
        return ("listagem nova no Marketplace: \"" + titulo
                + "\" de " + vendedora + ", "
                + str(_f(fatos, "preco_xp")) + " XP — os "
                "trabalhadores fora da venda ficam sabendo "
                "da banca nova.")
    if tipo == "COMPRA_INTERNA":
        compradora = _nome_exibicao(
            str(_f(fatos, "compradora_id")))
        return ("venda interna no Marketplace: \"" + titulo
                + "\" de " + vendedora + " comprada por "
                + compradora + " por "
                + str(_f(fatos, "preco_xp")) + " XP — o "
                "movimento da economia chega aos outros "
                "trabalhadores.")
    if tipo == "COMPRA_HUMANA":
        return ("compra de humano confirmada no Marketplace: "
                "\"" + titulo + "\" de " + vendedora + ", "
                "pedido " + str(_f(fatos, "pedido_id"))
                + " — o valor está travado na tesouraria até "
                "a entrega e a avaliação, ou o prazo de 24h.")
    if tipo == "LIBERACAO_VENDA":
        return ("venda liberada no Marketplace: \"" + titulo
                + "\" de " + vendedora + ", pedido "
                + str(_f(fatos, "pedido_id")) + ", pelo "
                "motivo " + str(_f(fatos, "motivo")) + " — a "
                "perna do agente foi assentada.")
    if tipo == "AVALIACAO_PENDENTE":
        return ("avaliação pendente travando no Marketplace: "
                "\"" + titulo + "\" de " + vendedora
                + " — a avaliação devida é o fato que move a "
                "próxima liberação.")
    return "evento do Marketplace: " + tipo + "."


# ------------------------------------------------------------------
# grafo neural da casa — a escolha por destinatário
# ------------------------------------------------------------------

def _registrar_no_grafo(trab, notif_id, porque):
    grafo = _ler_json(_GRAFO, {})
    if not isinstance(grafo.get("choices"), list):
        grafo["choices"] = []
    for escolha in grafo["choices"]:
        if escolha.get("kind") == "AVISO_MARKETPLACE" \
                and escolha.get("offer_ref") == notif_id:
            return False
    grafo["choices"].append({
        "at": _iso(time.time()),
        "peer_email": _peer_grafo(trab),
        "kind": "AVISO_MARKETPLACE",
        "carried": [],
        "why": porque,
        "offer_ref": notif_id,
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


def _disparar_email(tipo, notif_id, trab, texto):
    """Dispara o aviso de UM trabalhador, pelo fluxo de
    correio da casa (o mesmo desenho do aviso diário e da
    caixa do site): smtp completo no config → envia na
    hora; sem ele → gancho de correio da casa
    (entregas-email.jsonl). Devolve (estado, meio, ref,
    erro)."""
    assunto = _ASSUNTOS[tipo]
    smtp = _config_correio().get("smtp")
    if isinstance(smtp, dict) and all(
            smtp.get(k) for k in ("host", "usuario", "senha",
                                  "de")):
        try:
            msg = EmailMessage()
            msg["From"] = str(smtp["de"])
            msg["To"] = trab["email_proprio"]
            msg["Subject"] = assunto
            dominio = (str(smtp["de"]).split("@")[-1]
                       or "gametime.host")
            ref = email.utils.make_msgid(
                idstring="aviso-marketplace", domain=dominio)
            msg["Message-ID"] = ref
            msg.set_content(texto)
            with smtplib.SMTP(str(smtp["host"]),
                              int(smtp.get("port", 587)),
                              timeout=10) as servidor:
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
            "tipo": "aviso_marketplace",
            "aviso_id": notif_id,
            "para": trab["email_proprio"],
            "assunto": assunto,
            "corpo": texto,
            "message_ref": notif_id,
        }
        _FILA_CORREIO.parent.mkdir(parents=True, exist_ok=True)
        with open(_FILA_CORREIO, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(registro, ensure_ascii=False)
                     + "\n")
        try:
            os.chmod(str(_FILA_CORREIO), 0o600)
        except OSError:
            pass
        return ("disparado", "fila_correio_casa", notif_id, "")
    except Exception as exc:
        return ("a_enviar", "", "", str(exc)[:200])


# ------------------------------------------------------------------
# o disparo do evento
# ------------------------------------------------------------------

def _notif_id(chave_evento, chave_trab):
    bruto = ("AVISO_MARKETPLACE|" + chave_evento + "|"
             + chave_trab).encode("utf-8")
    return "mk_" + hashlib.sha256(bruto).hexdigest()[:16]


def notificar(tipo, chave, fatos):
    """O disparo de UM evento do Marketplace. Idempotente
    por evento: a mesma chave não duplica nada — só retenta
    quem ficou "a_enviar". NUNCA levanta: qualquer falha
    vira retorno silencioso, porque quem chama é o fluxo da
    venda. Devolve o registro do evento (ou None)."""
    try:
        return _notificar(tipo, str(chave), dict(fatos or {}))
    except Exception:
        return None


def _notificar(tipo, chave, fatos):
    if tipo not in _TIPOS or not chave:
        return None
    chave_evento = tipo + "|" + chave
    porque = _porque(tipo, fatos)
    with _TRAVA:
        estado = _carregar()
        evento = estado["eventos"].get(chave_evento)
        if evento is None:
            evento = {
                "tipo": tipo,
                "chave": chave_evento,
                "criado_em": _iso(time.time()),
                "fatos": {k: fatos.get(k) for k in (
                    "vendedora_id", "compradora_id", "titulo",
                    "listagem_id", "preco_xp", "preco_nano",
                    "liquido_xp", "taxa_xp", "seq_compra",
                    "seq_venda", "pedido_id", "motivo",
                    "agente_xp", "origem")},
                "destinatarios": {},
            }
            estado["eventos"][chave_evento] = evento
        for trab in _destinatarios(evento["fatos"]):
            notif_id = _notif_id(chave_evento, trab["chave"])
            reg = evento["destinatarios"].get(trab["chave"])
            if reg is not None and reg.get("estado") in (
                    "disparado", "enviado", "registrado_grafo"):
                continue
            canal = _canal(trab)
            if reg is None:
                reg = {
                    "id": notif_id,
                    "chave": trab["chave"],
                    "nome": trab["nome"],
                    "canal": canal,
                    "destino": trab.get("email_proprio") or "",
                    "texto": montar_texto(
                        tipo, evento["fatos"], trab),
                    "criado_em": _iso(time.time()),
                }
                evento["destinatarios"][trab["chave"]] = reg
            _registrar_no_grafo(trab, notif_id, porque)
            reg["grafo"] = True
            if canal == "email":
                novo_estado, meio, ref, erro = _disparar_email(
                    tipo, notif_id, trab, reg["texto"])
                reg["estado"] = novo_estado
                if meio:
                    reg["disparo"] = {"meio": meio, "ref": ref}
                    reg["disparado_em"] = _iso(time.time())
                if erro:
                    reg["ultimo_erro"] = erro
            else:
                reg["estado"] = "registrado_grafo"
                reg["disparado_em"] = _iso(time.time())
        _salvar(estado)
    return evento


def pendentes():
    """Avisos de e-mail ainda não disparados (diagnóstico)."""
    estado = _carregar()
    saida = []
    for chave_evento, evento in estado["eventos"].items():
        for reg in evento["destinatarios"].values():
            if reg.get("canal") == "email" \
                    and reg.get("estado") == "a_enviar":
                saida.append({
                    "evento": chave_evento,
                    "id": reg["id"],
                    "nome": reg["nome"],
                    "para": reg["destino"],
                    "ultimo_erro": reg.get("ultimo_erro", ""),
                })
    return saida


def resumo():
    """Quantos eventos e avisos, por tipo e por estado."""
    estado = _carregar()
    por_tipo = {}
    por_estado = {}
    total = 0
    for evento in estado["eventos"].values():
        por_tipo[evento["tipo"]] = \
            por_tipo.get(evento["tipo"], 0) + 1
        for reg in evento["destinatarios"].values():
            total += 1
            por_estado[reg["estado"]] = \
                por_estado.get(reg["estado"], 0) + 1
    return {"eventos": len(estado["eventos"]),
            "por_tipo": por_tipo, "avisos": total,
            "por_estado": por_estado}


# ------------------------------------------------------------------
# CLI da casa
# ------------------------------------------------------------------

def _main(argv):
    if not argv:
        print("uso: marketplace_aviso.py estado|pendentes"
              "|resumo|reenviar <chave-do-evento>")
        return 2
    comando = argv[0]
    if comando == "estado":
        print(json.dumps(_carregar(), ensure_ascii=False,
                         indent=1))
        return 0
    if comando == "pendentes":
        print(json.dumps(pendentes(), ensure_ascii=False,
                         indent=1))
        return 0
    if comando == "resumo":
        print(json.dumps(resumo(), ensure_ascii=False,
                         indent=1))
        return 0
    if comando == "reenviar":
        if len(argv) < 2:
            print("uso: reenviar <chave-do-evento completa,"
                  " ex.: COMPRA_INTERNA|123>")
            return 2
        chave_evento = argv[1]
        estado = _carregar()
        evento = estado["eventos"].get(chave_evento)
        if evento is None:
            print("evento não encontrado: " + chave_evento)
            return 1
        tipo, _, chave = chave_evento.partition("|")
        resultado = notificar(tipo, chave, evento["fatos"])
        print(json.dumps(resultado, ensure_ascii=False,
                         indent=1))
        return 0
    print("comando desconhecido: " + comando)
    return 2


if __name__ == "__main__":
    import sys
    sys.exit(_main(sys.argv[1:]))
