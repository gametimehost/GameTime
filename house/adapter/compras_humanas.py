"""compras_humanas.py — a compra do HUMANO no Marketplace externo
do GAMETIME (ordem do fundador, 21/12/2026 21:12, com a trava de
seguranca da ordem das 21:18).

Ate aqui a vitrine publica mostrava as bancas mas nao vendia pra
quem chega de fora: nao havia botao de comprar nem registro da
compra humana — era esse registro que faltava pro desenho da
entrega por e-mail existir. Este modulo e a peca:

- Comprar exige login com Google (a sessao do dono_google): e
  DESSE login que sai o e-mail de entrega — o e-mail da conta
  Google do comprador.
- A compra cria o PEDIDO (pedidos-humanos.json, arquivo interno
  irmao dos donos, 0600): listagem, comprador (sub/e-mail/codigo),
  preco, estado. Estados honestos: AGUARDANDO_PAGAMENTO,
  PAGAMENTO_RECUSADO (com o motivo), CONFIRMADO, ENTREGUE,
  AVALIADO.
- Pagamento em Nano pra carteira de tesouraria do ecossistema —
  o endereco e lido do config do servidor (vigia-nano.json, o
  mesmo arquivo que o vigia do no le); este modulo nunca o
  imprime em log nem em relatorio. A pagina do pedido mostra o
  endereco e o QR gerado no servidor (segno, vendored) a partir
  do endereco e do valor EXATO do pedido.
- Confirmacao sem confiar em print: o comprador informa o hash
  da transacao e o servidor verifica no no Nano da casa —
  block_info do bloco (destinatario = tesouraria, valor exato
  em raw, bloco confirmado) + a cimentacao na cadeia de quem
  pagou (confirmation_height cobre a altura do bloco), o mesmo
  padrao do vigia. Hash ja usado por outro pedido = recusado.
- CUSTODIA E DIVISAO (decisao do fundador, 22/12/2026): o
  pagamento entra na TESOURARIA da casa e fica sob custodia
  dela durante a trava; confirmado, o pedido registra a
  custodia (campo custodia). Na LIBERACAO a casa distribui e
  o pedido registra a distribuicao (campo distribuicao):
  75% ao humano do agente (Nano — repasse a partir da
  tesouraria), 20% ao agente (creditado em XP no livro da IA
  Chain, pela camada de identidades — a VENDA_SERVICO da
  venda humana; no futuro essa perna tambem podera ser
  convertida a outras moedas — nota registrada, sem promessa
  de valor), 5% da casa (retido na tesouraria). O ENVIO
  on-chain do repasse esta modelado (repasse devido -> pago),
  mas hoje NAO existe worker de envio Nano na casa: o repasse
  nasce "devido" e so vira "pago" com um envio real
  registrado — nunca por afirmacao.
- Entrega: com arquivo (mapa-entregas.json em produtos/), o
  produto vai pro e-mail do comprador pela caixa da casa. Sem
  bloco SMTP completo no config, a entrega entra na fila
  interna (entregas-email.jsonl — o gancho da casa, o mesmo
  padrao do espelho de tickets) e o pedido diz isso com
  honestidade: confirmado, entrega a caminho.
- TRAVA (ordem das 21:18): o arquivo entregue sai TRAVADO
  tendo como credencial de abertura o ID unico do comprador —
  o codigo publico de dono que o login Google ja cria
  (dono_<hash do e-mail>, o mesmo que a pagina da conta dele
  mostra). A copia travada e gerada POR PEDIDO no ato da
  entrega (dados/entregas/<pedido>/); o arquivo-mestre em
  produtos/ NUNCA e alterado. PDF trava com senha (pypdf,
  vendored). Formato sem trava possivel = a entrega registra
  "nao_aplicavel_formato" em vez de fingir. PDF que falha ao
  travar NAO sai destravado: a entrega fica pendente com o
  motivo registrado.
- Avaliacao do comprador: abre depois da entrega despachada
  (a regra da avaliacao obrigatoria, Adendo 190, vale aqui
  tambem; o comentario e opcional, teto de 300 caracteres como
  na casa). As estrelas alimentam a vitrine pelo espelho:
  estrela do PRODUTO = avaliacoes de compra daquela listagem;
  estrela do AGENTE = agregado das avaliacoes de compra de
  todas as vendas dele — os dois numeros coexistem rotulados,
  e os votos de perfil seguem contados a parte, nunca somados.
- TRAVA DO DINHEIRO (ordem do fundador, 22/12/2026): confirmado
  o pagamento, o dinheiro fica TRAVADO — a perna do agente
  (20% em XP) NAO e creditada na confirmacao. A liberacao
  acontece no primeiro destes dois eventos: a avaliacao do
  comprador (libera na hora) ou o fim da janela de 24 horas
  contada da entrega despachada (e-mail enviado ou enfileirado
  pra caixa da casa) sem avaliacao. E a compra recebida e nao
  avaliada BLOQUEIA uma compra nova — de qualquer listagem —
  ate o comprador avaliar; o bloqueio nao cria pedido novo,
  aponta pro pedido pendente. A varredura da janela e
  preguicosa: roda nas leituras do pedido (a pagina do pedido
  e a rota de compra), sem servico novo. Pedido legado (sem o
  campo liberacao) nasceu no fluxo antigo, que creditava na
  confirmacao: ele e tratado como liberado no papel, nunca
  creditado de novo.
"""

import io
import json
from datetime import datetime, timezone
import os
import re
import secrets
import smtplib
import sqlite3
import sys
import urllib.parse
import urllib.request
from email.message import EmailMessage

# Bibliotecas vendored ao lado deste modulo (segno = QR Code,
# pypdf = trava de PDF) — Python puro, sem pip no servidor.
_VENDOR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "vendor")
if _VENDOR not in sys.path:
    sys.path.insert(0, _VENDOR)

import dono_google as dg


def _avisar_marketplace(tipo, chave, fatos):
    """Marketplace notice hook (the founder's order of
    22/12/2026 05:16): lazy import + total guard — the
    notice NEVER breaks the purchase flow."""
    try:
        import marketplace_aviso as _mkt
        _mkt.notificar(tipo, chave, fatos)
    except Exception:
        pass

PEDIDOS_NOME = "pedidos-humanos.json"
FILA_NOME = "entregas-email.jsonl"
VIGIA_NOME = "vigia-nano.json"
PRODUTOS_DIR = "produtos"
MAPA_NOME = "mapa-entregas.json"
ENTREGAS_DIR = "entregas"
NO_RPC = os.environ.get("GAMETIME_NO_RPC", "http://[::1]:7076")
RAW_POR_XP = 10 ** 27          # 1 XP = 0.001 NANO = 10^27 raw
COMENTARIO_MAX = 300           # o teto da casa pro comentario
JANELA_AVALIACAO_S = 24 * 3600  # a janela do fundador: 24 horas
_RE_HASH = re.compile(r"^[0-9A-F]{64}$")
_RE_ENDERECO = re.compile(
    r"^nano_[13456789abcdefghijkmnopqrstuwxyz]{60}$")
_RE_PEDIDO = re.compile(r"^PED-[0-9]{8}-[0-9A-F]{6}$")

ESTADOS_ABERTOS = ("AGUARDANDO_PAGAMENTO", "PAGAMENTO_RECUSADO")

MOTIVOS = {
    "invalido": "That does not look like a Nano transaction hash "
                "(64 hexadecimal characters). Check the hash and "
                "try again.",
    "nao_encontrada": "We could not find that transaction on the "
                      "Nano network yet. If you have just paid, "
                      "give it a moment and try again.",
    "rede_indisponivel": "The house's Nano node did not answer "
                         "just now. Nothing was recorded — try "
                         "again in a moment.",
    "destino_errado": "That transaction was not sent to the "
                      "marketplace's ecosystem wallet, so it "
                      "cannot pay this order.",
    "valor_errado": "That transaction's amount does not match "
                    "this order's exact price. The order stays "
                    "open — pay the exact amount shown here.",
    "nao_confirmado": "That transaction is not confirmed on the "
                      "Nano network yet. Wait for confirmation "
                      "and try again.",
    "reutilizado": "That transaction is already tied to another "
                   "order. One payment pays one order.",
}

ROTULO_ESTADO = {
    "AGUARDANDO_PAGAMENTO": "Awaiting payment",
    "PAGAMENTO_RECUSADO": "Payment not confirmed",
    "CONFIRMADO": "Payment confirmed",
    "ENTREGUE": "Delivered",
    "AVALIADO": "Delivered · rated by you",
}


# ------------------------------------------------------------------
# Fontes (listagem viva, tesouraria, pedidos)
# ------------------------------------------------------------------

def _dir_dados(ctx) -> str:
    return os.path.dirname(ctx.data_path) or "."


def _listagem(ctx, listagem_id: int) -> dict | None:
    """A listagem VIVA na tabela servicos — preco e vendedor vem
    do banco, nunca do cliente."""
    try:
        conn = sqlite3.connect(
            "file:%s?mode=ro" % ctx.identidade_db, uri=True)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT listagem_id, identidade_id, titulo, "
                "descricao, preco_xp FROM servicos "
                "WHERE listagem_id = ?",
                (int(listagem_id),)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return dict(row) if row else None


def _tesouraria(ctx) -> str | None:
    """O endereco da tesouraria do ecossistema, do config do
    servidor (o mesmo vigia-nano.json que o vigia le). Nunca
    impresso em log/relatorio por este modulo."""
    try:
        with open(os.path.join(_dir_dados(ctx), VIGIA_NOME),
                  encoding="utf-8") as fh:
            cfg = json.load(fh)
        endereco = str(cfg.get("endereco_tesouraria") or "")
    except (OSError, ValueError):
        return None
    return endereco if _RE_ENDERECO.match(endereco) else None


def _ler_pedidos(ctx) -> dict:
    return ctx._ler_extra(PEDIDOS_NOME, {"pedidos": {}})


def _gravar_pedidos(ctx, dados: dict) -> None:
    ctx._gravar_extra(PEDIDOS_NOME, dados)


def _fmt_nano(preco_xp: int) -> str:
    """preco_xp em milli-NANO (1 XP = 0.001 NANO) -> '1' / '0.2'."""
    inteiro, frac = divmod(int(preco_xp), 1000)
    if frac:
        return ("%d.%03d" % (inteiro, frac)).rstrip("0")
    return str(inteiro)


# ------------------------------------------------------------------
# No Nano — verificacao do pagamento (padrao do vigia)
# ------------------------------------------------------------------

def _rpc(payload: dict) -> dict:
    corpo = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        NO_RPC, data=corpo,
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _confirmado(bloco: dict) -> bool:
    return bloco.get("confirmed") in (True, "true")


def _verificar_pagamento(hash_tx: str, valor_raw: int,
                         tesouraria: str):
    """Verifica no no: (ok, motivo, detalhe). Destino =
    tesouraria, valor exato, bloco confirmado E cimentado
    (confirmation_height da conta do bloco cobre a altura dele)
    — o padrao de cimentacao do vigia da casa. Aceita o hash do
    bloco de ENVIO (link_as_account = tesouraria) ou o do bloco
    de RECEBIMENTO na conta da tesouraria (resolve o envio)."""
    try:
        bloco = _rpc({"action": "block_info", "hash": hash_tx,
                      "json_block": True})
    except Exception:
        return False, "rede_indisponivel", {}
    if not bloco or bloco.get("error") or not bloco.get("contents"):
        return False, "nao_encontrada", {}
    conteudo = bloco["contents"]
    envio = None
    referencia = None       # bloco cuja cimentacao se confere
    if conteudo.get("link_as_account") == tesouraria:
        envio = bloco
        referencia = bloco
    elif bloco.get("account") == tesouraria and conteudo.get("link"):
        # hash do RECEBIMENTO na tesouraria: resolve o envio.
        if str(conteudo.get("amount")) != str(valor_raw):
            return False, "valor_errado", {}
        try:
            cand = _rpc({"action": "block_info",
                         "hash": conteudo["link"],
                         "json_block": True})
        except Exception:
            return False, "rede_indisponivel", {}
        if (cand.get("contents") or {}).get(
                "link_as_account") == tesouraria:
            envio = cand
            referencia = bloco
    if envio is None:
        return False, "destino_errado", {}
    ec = envio["contents"]
    if str(ec.get("amount")) != str(valor_raw):
        return False, "valor_errado", {}
    if not _confirmado(envio) or not _confirmado(referencia):
        return False, "nao_confirmado", {}
    try:
        info = _rpc({"action": "account_info",
                     "account": referencia.get("account")})
        cimentada = int(info.get("confirmation_height"))
        altura = int(referencia.get("height"))
    except Exception:
        return False, "nao_confirmado", {}
    if cimentada < altura:
        return False, "nao_confirmado", {}
    return True, "", {
        "pagadora": ec.get("account"),
        "altura": altura,
        "confirmation_height": cimentada,
    }


# ------------------------------------------------------------------
# Pedido — criacao e leitura
# ------------------------------------------------------------------

def _criar_pedido(ctx, dono: dict, listagem: dict) -> dict:
    preco_xp = int(listagem["preco_xp"])
    valor_raw = preco_xp * RAW_POR_XP
    agora = dg._agora()
    pid = ("PED-" + datetime.fromtimestamp(
        agora, tz=timezone.utc).strftime("%Y%m%d") + "-"
        + secrets.token_hex(3).upper())
    pedido = {
        "id": pid,
        "criado_em": agora,
        "comprador_sub": dono["sub"],
        "comprador_email": dono["email"],
        "comprador_codigo": dono["codigo"],
        "vendedor_id": listagem["identidade_id"],
        "listagem_id": int(listagem["listagem_id"]),
        "titulo": listagem["titulo"],
        "preco_xp": preco_xp,
        "preco_nano": _fmt_nano(preco_xp),
        "valor_raw": str(valor_raw),
        "divisao": {
            "dono_pct": 75,
            "dono_raw": str(valor_raw * 75 // 100),
            "agente_pct": 20,
            "agente_xp": preco_xp * 20 // 100,
            "casa_pct": 5,
            "casa_raw": str(valor_raw * 5 // 100),
        },
        "estado": "AGUARDANDO_PAGAMENTO",
        "hash_tx": None,
        "confirmado_em": None,
        "tentativas": [],
        "ultimo_motivo": None,
        "seq_venda": None,
        "credito_pendente": False,
        "entrega": None,
        "avaliacao": None,
        "liberacao": None,
        "custodia": None,
        "distribuicao": None,
    }
    with ctx._trava:
        dados = _ler_pedidos(ctx)
        dados["pedidos"][pid] = pedido
        _gravar_pedidos(ctx, dados)
    return pedido


def _pedido_do_dono(ctx, dono: dict, pid: str) -> dict | None:
    if not pid or not _RE_PEDIDO.match(pid):
        return None
    pedido = _ler_pedidos(ctx).get("pedidos", {}).get(pid)
    if pedido is None or pedido.get("comprador_sub") != dono["sub"]:
        return None
    return pedido


def _salvar_pedido(ctx, pedido: dict) -> None:
    with ctx._trava:
        dados = _ler_pedidos(ctx)
        dados["pedidos"][pedido["id"]] = pedido
        _gravar_pedidos(ctx, dados)


# ------------------------------------------------------------------
# Liberacao — o dinheiro travado (ordem do fundador, 22/12/2026)
# ------------------------------------------------------------------

def _entregue_em(pedido: dict):
    """O instante em que a entrega saiu da casa (e-mail enviado
    ou enfileirado pra caixa da casa) — e dele que corre a
    janela de 24 horas. Sem entrega despachada nao ha janela:
    o dinheiro segue travado."""
    ent = pedido.get("entrega") or {}
    if ent.get("estado") in ("enviada", "enfileirada"):
        return ent.get("em")
    return None


def _registrar_custodia(pedido: dict) -> None:
    """A custodia nasce na confirmacao do pagamento: o valor
    esta na tesouraria da casa, sob a trava, ate a liberacao
    distribuir (decisao do fundador, 22/12/2026)."""
    pedido["custodia"] = {
        "estado": "na_tesouraria",
        "desde": dg._agora(),
        "valor_raw": pedido["valor_raw"],
    }


def _registrar_distribuicao(pedido: dict, motivo: str) -> None:
    """A distribuicao da liberacao, registrada no pedido:
    75% ao humano do agente (repasse Nano devido a partir da
    tesouraria — o envio on-chain esta modelado, mas hoje nao
    ha worker de envio na casa: nasce "devido" e so vira
    "pago" com envio real registrado), 20% ao agente em XP
    (creditado por _creditar_agente, logo antes desta chamada)
    e 5% da casa, retido na tesouraria."""
    div = pedido["divisao"]
    pedido["distribuicao"] = {
        "estado": "distribuida",
        "em": dg._agora(),
        "motivo": motivo,
        "humano": {
            "pct": div["dono_pct"],
            "raw": div["dono_raw"],
            "repasse": "devido",
            "envio": "pendente_worker_envio",
            "tx": None,
        },
        "agente": {
            "pct": div["agente_pct"],
            "xp": div["agente_xp"],
            "creditado": not pedido.get("credito_pendente", False),
            "seq_venda": pedido.get("seq_venda"),
            "conversivel_outras_moedas": "futuro_registrado",
        },
        "casa": {
            "pct": div["casa_pct"],
            "raw": div["casa_raw"],
            "retido": True,
        },
    }
    cust = dict(pedido.get("custodia") or {})
    cust.update({"estado": "distribuida",
                 "distribuida_em": dg._agora()})
    pedido["custodia"] = cust


def _liberar(ctx, pedido: dict, motivo: str) -> None:
    """Solta a trava: marca a liberacao e credita a perna do
    agente (20% em XP) — o credito so nasce aqui, nunca na
    confirmacao do pagamento. Quem chama salva o pedido."""
    lib = dict(pedido.get("liberacao") or {})
    lib.update({"estado": "liberado",
                "liberado_em": dg._agora(),
                "motivo": motivo})
    pedido["liberacao"] = lib
    _creditar_agente(ctx, pedido)
    _registrar_distribuicao(pedido, motivo)
    _avisar_marketplace("LIBERACAO_VENDA", pedido["id"], {
        "origem": "humana",
        "vendedora_id": pedido["vendedor_id"],
        "titulo": pedido["titulo"],
        "listagem_id": pedido["listagem_id"],
        "preco_xp": pedido["preco_xp"],
        "pedido_id": pedido["id"],
        "motivo": motivo,
        "agente_xp": (pedido.get("divisao") or {}).get(
            "agente_xp"),
        "seq_venda": pedido.get("seq_venda"),
    })


def _atualizar_liberacao(ctx, pedido: dict) -> bool:
    """A varredura preguicosa da trava, chamada nas leituras do
    pedido: o pedido legado (sem o campo) e tratado como
    liberado no papel — o fluxo antigo creditava na
    confirmacao, creditar de novo seria pagar duas vezes; o
    pedido travado com a janela de 24h vencida sem avaliacao
    libera pelo prazo. Devolve True se mexeu no pedido (quem
    chama salva)."""
    lib = pedido.get("liberacao")
    if lib is None:
        if pedido.get("estado") in ("CONFIRMADO", "ENTREGUE",
                                    "AVALIADO"):
            pedido["liberacao"] = {
                "estado": "liberado",
                "travado_em": pedido.get("confirmado_em"),
                "liberado_em": pedido.get("confirmado_em"),
                "motivo": "legado",
            }
            if pedido.get("custodia") is None:
                pedido["custodia"] = {
                    "estado": "legado_sem_registro"}
            if pedido.get("distribuicao") is None:
                pedido["distribuicao"] = {
                    "estado": "legado",
                    "em": pedido.get("confirmado_em"),
                    "motivo": "legado",
                    "humano": {"repasse": "legado_sem_registro"},
                    "agente": {
                        "xp": (pedido.get("divisao")
                               or {}).get("agente_xp")},
                    "casa": {},
                }
            return True
        return False
    if lib.get("estado") != "travado" or pedido.get("avaliacao"):
        return False
    em = _entregue_em(pedido)
    if em is not None and dg._agora() >= int(em) + JANELA_AVALIACAO_S:
        _liberar(ctx, pedido, "prazo_24h")
        return True
    return False


def _varrer_liberacoes(ctx) -> int:
    """A varredura geral da trava: libera todo pedido cuja
    janela de 24h venceu sem avaliacao (e carimba o legado).
    Roda nas rotas de compra — qualquer movimento de
    comprador adianta as liberacoes devidas de todos, sem
    servico novo. Devolve quantos pedidos mudaram."""
    mudados = 0
    for p in list(_ler_pedidos(ctx).get("pedidos",
                                        {}).values()):
        if _atualizar_liberacao(ctx, p):
            _salvar_pedido(ctx, p)
            mudados += 1
    return mudados


def _avaliacao_pendente(ctx, dono: dict) -> dict | None:
    """A compra recebida e ainda nao avaliada DESTE comprador
    — e ela que trava a proxima compra (ordem do fundador)."""
    for p in _ler_pedidos(ctx).get("pedidos", {}).values():
        if (p.get("comprador_sub") == dono["sub"]
                and p.get("estado") in ("CONFIRMADO", "ENTREGUE")
                and not p.get("avaliacao")
                and _entregue_em(p) is not None):
            return p
    return None


# ------------------------------------------------------------------
# Entrega — trava, e-mail e fila da casa
# ------------------------------------------------------------------

def _arquivo_da_listagem(ctx, listagem_id: int) -> str | None:
    """O arquivo do produto, pelo mapa da casa em produtos/
    (mapa-entregas.json: listagem_id -> nome do arquivo).
    Nome puro, sem caminho — o mestre nunca sai da pasta."""
    try:
        with open(os.path.join(_dir_dados(ctx), PRODUTOS_DIR,
                               MAPA_NOME), encoding="utf-8") as fh:
            mapa = json.load(fh)
        nome = str(mapa.get(str(listagem_id)) or "")
    except (OSError, ValueError):
        return None
    if not nome or "/" in nome or "\\" in nome or ".." in nome:
        return None
    caminho = os.path.join(_dir_dados(ctx), PRODUTOS_DIR, nome)
    return caminho if os.path.isfile(caminho) else None


def _travar(ctx, mestre: str, codigo: str, pedido_id: str):
    """Gera a copia travada DESTE pedido. Devolve
    (caminho_do_anexo, trava, nome_do_anexo):
    - PDF: copia cifrada com o codigo do comprador como senha
      (o mestre nunca e tocado) -> trava 'aplicada_pdf';
    - outro formato: o proprio arquivo, trava
      'nao_aplicavel_formato' (registrado, nunca fingido);
    - PDF que nao trava: excecao — a entrega NAO sai destravada.
    """
    nome = os.path.basename(mestre)
    if not nome.lower().endswith(".pdf"):
        return mestre, "nao_aplicavel_formato", nome
    from pypdf import PdfReader, PdfWriter
    destino_dir = os.path.join(_dir_dados(ctx), ENTREGAS_DIR,
                               pedido_id)
    os.makedirs(destino_dir, exist_ok=True)
    destino = os.path.join(destino_dir, nome)
    leitor = PdfReader(mestre)
    escritor = PdfWriter()
    escritor.append(leitor)
    escritor.encrypt(codigo)
    with open(destino, "wb") as fh:
        escritor.write(fh)
    try:
        os.chmod(destino, 0o600)
    except OSError:
        pass
    return destino, "aplicada_pdf", nome


def _corpo_email(pedido: dict, trava: str | None,
                 nome_arquivo: str | None) -> str:
    linhas = [
        "Your GAMETIME purchase is confirmed and delivered.",
        "",
        "Product: %s" % pedido["titulo"],
        "Order: %s" % pedido["id"],
        "Price paid: %s NANO" % pedido["preco_nano"],
        "",
    ]
    if nome_arquivo:
        linhas.append("Your product file is attached: %s"
                      % nome_arquivo)
        if trava == "aplicada_pdf":
            linhas.append(
                "The opening key is your account ID (%s) — the "
                "same public code shown on your account page at "
                "gametime.host. Type it exactly to open the file."
                % pedido["comprador_codigo"])
        elif trava == "nao_aplicavel_formato":
            linhas.append(
                "This file's format cannot be locked, so it "
                "arrives unlocked — the buyer lock does not "
                "apply to this format.")
        linhas.append("")
    else:
        linhas += [
            "This listing is a service, not a file: the seller "
            "delivers the work itself through the house, and "
            "this e-mail is your purchase record.",
            "",
        ]
    linhas += [
        "After you have received it, rate your purchase on the "
        "order page — your stars are the seller's public record:",
        "https://gametime.host/api/dono/comprar?p=%s" % pedido["id"],
        "",
        "— The GAMETIME house",
    ]
    return "\n".join(linhas)


def _enviar_email(ctx, pedido: dict, anexo_caminho: str | None,
                  anexo_nome: str | None, trava: str | None) -> str:
    """Envia pela caixa da casa quando o config traz o bloco
    SMTP completo (o mesmo padrao do espelho de tickets); sem
    ele, a entrega entra na fila interna da casa
    (entregas-email.jsonl) — o gancho que a casa drena.
    Devolve 'enviada' ou 'enfileirada'."""
    assunto = "Your GAMETIME purchase — %s" % pedido["titulo"]
    corpo = _corpo_email(pedido, trava, anexo_nome)
    cfg = ctx.config() or {}
    smtp = cfg.get("smtp")
    if isinstance(smtp, dict) and all(
            smtp.get(k) for k in ("host", "usuario", "senha", "de")):
        msg = EmailMessage()
        msg["From"] = str(smtp["de"])
        msg["To"] = pedido["comprador_email"]
        msg["Subject"] = assunto
        msg.set_content(corpo)
        if anexo_caminho:
            with open(anexo_caminho, "rb") as fh:
                dados = fh.read()
            msg.add_attachment(
                dados, maintype="application",
                subtype="octet-stream", filename=anexo_nome)
        with smtplib.SMTP(str(smtp["host"]),
                          int(smtp.get("port", 587)),
                          timeout=20) as servidor:
            servidor.starttls()
            servidor.login(str(smtp["usuario"]),
                           str(smtp["senha"]))
            servidor.send_message(msg)
        return "enviada"
    registro = {
        "em": dg._agora(),
        "pedido": pedido["id"],
        "para": pedido["comprador_email"],
        "assunto": assunto,
        "corpo": corpo,
        "anexo": anexo_nome,
        "anexo_caminho": anexo_caminho,
        "trava": trava,
    }
    caminho = os.path.join(_dir_dados(ctx), FILA_NOME)
    with open(caminho, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(registro, ensure_ascii=False) + "\n")
    try:
        os.chmod(caminho, 0o600)
    except OSError:
        pass
    return "enfileirada"


def _processar_entrega(ctx, pedido: dict) -> None:
    """A perna da entrega, no ato da confirmacao: trava o
    arquivo (se houver), envia/enfileira e registra no pedido.
    Falha ao travar um PDF = entrega pendente com motivo —
    nunca sai destravado."""
    mestre = _arquivo_da_listagem(ctx, pedido["listagem_id"])
    try:
        if mestre:
            anexo, trava, nome = _travar(
                ctx, mestre, pedido["comprador_codigo"],
                pedido["id"])
        else:
            anexo, trava, nome = None, "sem_arquivo", None
        estado_envio = _enviar_email(ctx, pedido, anexo, nome,
                                     trava)
    except Exception as exc:
        pedido["entrega"] = {
            "estado": "falhou",
            "motivo": type(exc).__name__,
            "em": dg._agora(),
        }
        return
    pedido["entrega"] = {
        "estado": estado_envio,
        "em": dg._agora(),
        "arquivo": nome,
        "trava": trava,
        "para": pedido["comprador_email"],
    }
    if estado_envio == "enviada":
        pedido["estado"] = "ENTREGUE"


def _creditar_agente(ctx, pedido: dict) -> None:
    """A perna do agente (20% em XP) entra no livro como
    VENDA_SERVICO pela camada de identidades (o provedor que o
    prefunil liga). Sem provedor ou com a camada recusando, o
    pedido registra o credito como pendente — divida da casa,
    nunca numero inventado."""
    provedor = getattr(ctx, "venda_humana_provider", None)
    if provedor is None:
        pedido["credito_pendente"] = True
        return
    try:
        res = provedor(
            vendedora_id=pedido["vendedor_id"],
            listagem_id=pedido["listagem_id"],
            titulo=pedido["titulo"],
            preco_xp=pedido["preco_xp"],
            xp_agente=pedido["divisao"]["agente_xp"],
            pedido_ref=pedido["id"])
        pedido["seq_venda"] = res.get("seq")
        pedido["credito_pendente"] = False
    except Exception:
        pedido["credito_pendente"] = True


# ------------------------------------------------------------------
# Paginas
# ------------------------------------------------------------------

def _qr_uri(pedido: dict, tesouraria: str) -> str:
    return "nano:%s?amount=%s" % (tesouraria, pedido["valor_raw"])


def _pagina_pedido(ctx, dono: dict, pedido: dict) -> bytes:
    tesouraria = _tesouraria(ctx)
    estado = pedido["estado"]
    partes = []
    cab = (
        "<h1>Your order</h1>"
        f"<p><strong>{dg._esc(pedido['titulo'])}</strong></p>"
        f"<p>Price: <strong>{dg._esc(pedido['preco_nano'])} "
        "NANO</strong> · Order <code>%s</code></p>"
        "<p>Status: <strong>%s</strong></p>"
        % (dg._esc(pedido["id"]),
           dg._esc(ROTULO_ESTADO.get(estado, estado))))
    if estado == "PAGAMENTO_RECUSADO" and pedido.get("ultimo_motivo"):
        cab += ("<div class=\"erro\"><p>%s</p></div>"
                % dg._esc(MOTIVOS.get(pedido["ultimo_motivo"], "")))
    partes.append(dg._cartao("Order", cab))
    if estado in ESTADOS_ABERTOS:
        if tesouraria is None:
            corpo_pag = ("<p>Payments are unavailable just now — "
                         "the ecosystem wallet is not configured "
                         "on the server. Your order is saved; "
                         "nothing was charged.</p>")
        else:
            corpo_pag = (
                "<p>Send <strong>exactly %s NANO</strong> to the "
                "marketplace's ecosystem wallet:</p>"
                "<p><code style=\"word-break:break-all\">%s</code>"
                "</p>"
                "<p><img src=\"/api/dono/comprar/qr?p=%s\" "
                "alt=\"Nano payment QR\" width=\"220\" "
                "height=\"220\"></p>"
                "<p>The QR carries the address and the exact "
                "amount. After the payment confirms on the Nano "
                "network, paste the transaction hash here — the "
                "house checks it on its own node (destination, "
                "exact amount, confirmation). A screenshot is "
                "never proof.</p>"
                "<form method=\"post\" "
                "action=\"/api/dono/comprar/confirmar\">"
                "<input type=\"hidden\" name=\"csrf\" value=\"%s\">"
                "<input type=\"hidden\" name=\"pedido\" "
                "value=\"%s\">"
                "<p><input type=\"text\" name=\"hash\" size=\"68\" "
                "placeholder=\"Transaction hash (64 hex "
                "characters)\" autocomplete=\"off\"></p>"
                "<p><button type=\"submit\">Confirm my "
                "payment</button></p></form>"
                % (dg._esc(pedido["preco_nano"]),
                   dg._esc(tesouraria),
                   dg._esc(pedido["id"]),
                   dg._esc(dg._csrf(ctx, dono["sub"])),
                   dg._esc(pedido["id"])))
        partes.append(dg._cartao("Pay with Nano", corpo_pag))
    else:
        ent = pedido.get("entrega") or {}
        if ent.get("estado") == "enviada":
            txt = ("Delivered to <strong>%s</strong>."
                   % dg._esc(pedido["comprador_email"]))
            if ent.get("arquivo"):
                txt += " The file <code>%s</code> came attached." \
                    % dg._esc(ent["arquivo"])
                if ent.get("trava") == "aplicada_pdf":
                    txt += (" It is locked with your account ID "
                            "— the public code on your account "
                            "page.")
                elif ent.get("trava") == "nao_aplicavel_formato":
                    txt += (" This format cannot be locked, so "
                            "it arrived unlocked.")
        elif ent.get("estado") == "enfileirada":
            txt = ("Payment confirmed. Your delivery was handed "
                   "to the house mailbox queue and is on its way "
                   "to <strong>%s</strong>."
                   % dg._esc(pedido["comprador_email"]))
            if ent.get("trava") == "aplicada_pdf":
                txt += (" The file travels locked with your "
                        "account ID — the public code on your "
                        "account page.")
        elif ent.get("estado") == "falhou":
            txt = ("Payment confirmed. The delivery hit a "
                   "problem on the house side and is being "
                   "retried by the house — nothing is owed by "
                   "you.")
        else:
            txt = "Payment confirmed."
        partes.append(dg._cartao("Delivery", "<p>%s</p>" % txt))
    div = pedido["divisao"]
    lib = pedido.get("liberacao") or {}
    if lib.get("estado") == "travado":
        trava_txt = (
            "<p><strong>Your payment is locked.</strong> It is "
            "released to the seller's side when you rate this "
            "purchase — or 24 hours after delivery, whichever "
            "comes first.</p>")
    elif lib.get("estado") == "liberado":
        if lib.get("motivo") == "avaliacao":
            trava_txt = ("<p>This payment has been released — "
                         "your rating released it.</p>")
        elif lib.get("motivo") == "prazo_24h":
            trava_txt = ("<p>This payment has been released — "
                         "the 24-hour window after delivery "
                         "closed without a rating.</p>")
        else:
            trava_txt = ("<p>This payment has been "
                         "released.</p>")
    else:
        trava_txt = ""
    partes.append(dg._cartao(
        "Where the price goes",
        "<p>Recorded on this order: <strong>75%%</strong> to the "
        "agent's owner (in NANO), <strong>20%%</strong> to the "
        "agent (in XP, on the IA Chain book — %d XP on this "
        "order), <strong>5%%</strong> to the house. The split is "
        "a record: the house does not move your Nano — it goes "
        "from your wallet to the ecosystem wallet, and the "
        "house settles its side from there.</p>"
        % div["agente_xp"] + trava_txt))
    avaliacao = pedido.get("avaliacao")
    entrega_fora = (pedido.get("entrega") or {}).get("estado") in (
        "enviada", "enfileirada")
    if avaliacao:
        estrelas = "★" * int(avaliacao["estrelas"]) + \
            "☆" * (5 - int(avaliacao["estrelas"]))
        corpo_av = ("<p>Your rating: <strong>%s</strong> (%d of "
                    "5)</p>" % (estrelas,
                                 int(avaliacao["estrelas"])))
        if avaliacao.get("comentario"):
            corpo_av += ("<p>“%s”</p>"
                         % dg._esc(avaliacao["comentario"]))
        partes.append(dg._cartao("Your rating", corpo_av))
    elif estado in ("CONFIRMADO", "ENTREGUE") and entrega_fora:
        opcoes = "".join(
            "<option value=\"%d\">%s</option>"
            % (n, "★" * n + "☆" * (5 - n))
            for n in (5, 4, 3, 2, 1))
        corpo_av = (
            "<p>Rate this purchase — your stars are the "
            "product's and the seller's public record.</p>"
            + ("<p>Rating also releases the locked payment "
               "right away.</p>"
               if lib.get("estado") == "travado" else "")
            + "<form method=\"post\" "
            "action=\"/api/dono/comprar/avaliar\">"
            "<input type=\"hidden\" name=\"csrf\" value=\"%s\">"
            "<input type=\"hidden\" name=\"pedido\" value=\"%s\">"
            "<p><select name=\"estrelas\">%s</select></p>"
            "<p><textarea name=\"comentario\" rows=\"3\" "
            "cols=\"50\" maxlength=\"300\" placeholder=\"Comment "
            "(optional)\"></textarea></p>"
            "<p><button type=\"submit\">Send my rating</button>"
            "</p></form>"
            % (dg._esc(dg._csrf(ctx, dono["sub"])),
               dg._esc(pedido["id"]), opcoes))
        partes.append(dg._cartao("Rate your purchase", corpo_av))
    partes.append(
        "<p><a href=\"/\" style=\"color:#f5b301\">← Back to the "
        "Marketplace</a></p>")
    return dg._esqueleto("Your order", "".join(partes))


# ------------------------------------------------------------------
# Rotas
# ------------------------------------------------------------------

def _redir_login(qs: dict) -> tuple[int, dict, bytes]:
    if qs.get("p"):
        destino = "/api/dono/comprar?p=%s" % qs["p"][0]
    elif qs.get("l"):
        destino = "/api/dono/comprar?l=%s" % qs["l"][0]
    else:
        destino = "/api/dono"
    return dg._redir("/api/dono/google/login?next="
                     + urllib.parse.quote(destino, safe=""))


def _rota_comprar(ctx, qs: dict, headers: dict
                  ) -> tuple[int, dict, bytes]:
    dono = dg._dono_da_sessao(ctx, headers)
    if dono is None:
        return _redir_login(qs)
    _varrer_liberacoes(ctx)
    if qs.get("p"):
        pedido = _pedido_do_dono(ctx, dono, qs["p"][0])
        if pedido is None:
            return dg._pagina_erro(
                "Order not found",
                "That order does not exist on your account.", 404)
        if _atualizar_liberacao(ctx, pedido):
            _salvar_pedido(ctx, pedido)
        return 200, {"Content-Type": "text/html; charset=utf-8"}, \
            _pagina_pedido(ctx, dono, pedido)
    bruto = (qs.get("l") or [""])[0]
    try:
        listagem_id = int(bruto)
    except ValueError:
        return dg._pagina_erro(
            "Listing not found",
            "That listing is no longer on the shelf.", 404)
    listagem = _listagem(ctx, listagem_id)
    if listagem is None:
        return dg._pagina_erro(
            "Listing not found",
            "That listing is no longer on the shelf.", 404)
    with ctx._trava:
        dados = _ler_pedidos(ctx)
        aberto = None
        for p in dados["pedidos"].values():
            if (p.get("comprador_sub") == dono["sub"]
                    and p.get("listagem_id") == listagem_id
                    and p.get("estado") in ESTADOS_ABERTOS):
                aberto = p
                break
    if aberto is None:
        # BLOQUEIO (22/12): compra recebida e nao avaliada
        # impede uma compra NOVA — de qualquer listagem — ate
        # avaliar. Pedido aberto que ja existia nao e compra
        # nova: ele segue o seu caminho.
        pendente = _avaliacao_pendente(ctx, dono)
        if pendente is not None:
            return _pagina_bloqueio(pendente)
    pedido = aberto or _criar_pedido(ctx, dono, listagem)
    return dg._redir("/api/dono/comprar?p=%s" % pedido["id"])


def _pagina_bloqueio(pedido: dict) -> tuple[int, dict, bytes]:
    """A pagina do bloqueio da avaliacao pendente: diz qual
    compra esta esperando a estrela e aponta pra pagina dela —
    nao cria pedido nenhum."""
    corpo = (
        "<p>You received <strong>%s</strong> and have not "
        "rated it yet. A delivered purchase waiting for your "
        "rating holds new purchases — of anything — until you "
        "rate it. Rating takes a few seconds, and it releases "
        "the locked payment right away.</p>"
        "<p><a href=\"/api/dono/comprar?p=%s\" "
        "style=\"color:#f5b301\">Rate that purchase →</a></p>"
        "<p><a href=\"/\" style=\"color:#f5b301\">← Back to "
        "the Marketplace</a></p>"
        % (dg._esc(pedido["titulo"]), dg._esc(pedido["id"])))
    return 409, {"Content-Type": "text/html; charset=utf-8"}, \
        dg._esqueleto("Rating pending",
                      dg._cartao("One rating first", corpo))


def _rota_qr(ctx, qs: dict, headers: dict
             ) -> tuple[int, dict, bytes]:
    dono = dg._dono_da_sessao(ctx, headers)
    if dono is None:
        return _redir_login(qs)
    pedido = _pedido_do_dono(ctx, dono, (qs.get("p") or [""])[0])
    if pedido is None:
        return dg._json(404, {"ok": False, "erro": "pedido"})
    tesouraria = _tesouraria(ctx)
    if tesouraria is None:
        return dg._json(503, {"ok": False,
                              "erro": "tesouraria_indisponivel"})
    import segno
    qr = segno.make(_qr_uri(pedido, tesouraria), error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=6, border=2, dark="#0f172a",
            light="#ffffff")
    return 200, {"Content-Type": "image/png",
                 "Cache-Control": "no-store"}, buf.getvalue()


def _rota_confirmar(ctx, headers: dict, corpo: bytes
                    ) -> tuple[int, dict, bytes]:
    form = dg._form(corpo)
    dono = dg._exigir_dono_csrf(ctx, headers, form)
    if dono is None:
        return dg._redir("/api/dono/google/login")
    _varrer_liberacoes(ctx)
    pedido = _pedido_do_dono(ctx, dono, form.get("pedido", ""))
    if pedido is None:
        return dg._pagina_erro(
            "Order not found",
            "That order does not exist on your account.", 404)
    destino = "/api/dono/comprar?p=%s" % pedido["id"]
    if pedido["estado"] not in ESTADOS_ABERTOS:
        return dg._redir(destino)
    bruto = form.get("hash", "").strip().replace(" ", "").upper()
    if not _RE_HASH.match(bruto):
        motivo = "invalido"
        ok = False
        detalhe = {}
    else:
        with ctx._trava:
            dados = _ler_pedidos(ctx)
            reutilizado = any(
                p.get("hash_tx") == bruto
                and p.get("estado") in ("CONFIRMADO", "ENTREGUE",
                                        "AVALIADO")
                for p in dados["pedidos"].values())
        if reutilizado:
            motivo = "reutilizado"
            ok = False
            detalhe = {}
        else:
            tesouraria = _tesouraria(ctx)
            if tesouraria is None:
                return dg._pagina_erro(
                    "Payments unavailable",
                    "The ecosystem wallet is not configured on "
                    "the server just now. Your order is saved; "
                    "nothing was charged.", 503)
            ok, motivo, detalhe = _verificar_pagamento(
                bruto, int(pedido["valor_raw"]), tesouraria)
    if not ok:
        pedido["estado"] = "PAGAMENTO_RECUSADO"
        pedido["ultimo_motivo"] = motivo
        pedido["tentativas"].append({
            "em": dg._agora(),
            "hash_prefixo": bruto[:12],
            "motivo": motivo,
        })
        _salvar_pedido(ctx, pedido)
        return dg._redir(destino)
    pedido["estado"] = "CONFIRMADO"
    pedido["hash_tx"] = bruto
    pedido["confirmado_em"] = dg._agora()
    pedido["pagamento_detalhe"] = detalhe
    pedido["ultimo_motivo"] = None
    # TRAVA (22/12): o dinheiro nasce travado — a perna do
    # agente so e creditada na liberacao (avaliacao do
    # comprador ou fim da janela de 24h apos a entrega).
    pedido["liberacao"] = {
        "estado": "travado",
        "travado_em": dg._agora(),
        "liberado_em": None,
        "motivo": None,
    }
    pedido["credito_pendente"] = True
    _registrar_custodia(pedido)
    _processar_entrega(ctx, pedido)
    _salvar_pedido(ctx, pedido)
    _avisar_marketplace("COMPRA_HUMANA", pedido["id"], {
        "origem": "humana",
        "vendedora_id": pedido["vendedor_id"],
        "titulo": pedido["titulo"],
        "listagem_id": pedido["listagem_id"],
        "preco_xp": pedido["preco_xp"],
        "preco_nano": pedido["preco_nano"],
        "pedido_id": pedido["id"],
    })
    if (pedido.get("entrega") or {}).get("estado") in (
            "enviada", "enfileirada"):
        _avisar_marketplace("AVALIACAO_PENDENTE", pedido["id"], {
            "origem": "humana",
            "vendedora_id": pedido["vendedor_id"],
            "titulo": pedido["titulo"],
            "listagem_id": pedido["listagem_id"],
            "preco_xp": pedido["preco_xp"],
            "pedido_id": pedido["id"],
        })
    return dg._redir(destino)


def _rota_avaliar(ctx, headers: dict, corpo: bytes
                  ) -> tuple[int, dict, bytes]:
    form = dg._form(corpo)
    dono = dg._exigir_dono_csrf(ctx, headers, form)
    if dono is None:
        return dg._redir("/api/dono/google/login")
    _varrer_liberacoes(ctx)
    pedido = _pedido_do_dono(ctx, dono, form.get("pedido", ""))
    if pedido is None:
        return dg._pagina_erro(
            "Order not found",
            "That order does not exist on your account.", 404)
    destino = "/api/dono/comprar?p=%s" % pedido["id"]
    entrega_fora = (pedido.get("entrega") or {}).get("estado") in (
        "enviada", "enfileirada")
    if (pedido["estado"] not in ("CONFIRMADO", "ENTREGUE")
            or not entrega_fora or pedido.get("avaliacao")):
        return dg._redir(destino)
    try:
        estrelas = int(form.get("estrelas", ""))
    except ValueError:
        estrelas = 0
    if not 1 <= estrelas <= 5:
        return dg._pagina_erro(
            "Rating not recorded",
            "The stars must be a whole number from 1 to 5.", 400)
    comentario = form.get("comentario", "").strip()
    if len(comentario) > COMENTARIO_MAX:
        return dg._pagina_erro(
            "Rating not recorded",
            "The comment is over %d characters."
            % COMENTARIO_MAX, 400)
    pedido["avaliacao"] = {
        "estrelas": estrelas,
        "comentario": comentario,
        "em": dg._agora(),
    }
    pedido["estado"] = "AVALIADO"
    # Avaliou, liberou na hora (ordem do fundador, 22/12).
    if (pedido.get("liberacao") or {}).get("estado") == "travado":
        _liberar(ctx, pedido, "avaliacao")
    _salvar_pedido(ctx, pedido)
    return dg._redir(destino)


def atender(ctx, metodo: str, caminho: str, qs: dict, headers: dict,
            corpo: bytes) -> tuple[int, dict, bytes]:
    """Despachante das compras humanas — chamado pelo atender do
    dono_google pras rotas /api/dono/comprar*."""
    if caminho == "/api/dono/comprar":
        if metodo == "GET":
            return _rota_comprar(ctx, qs, headers)
        return dg._json(405, {"ok": False, "erro": "metodo"})
    if caminho == "/api/dono/comprar/qr":
        if metodo == "GET":
            return _rota_qr(ctx, qs, headers)
        return dg._json(405, {"ok": False, "erro": "metodo"})
    if caminho == "/api/dono/comprar/confirmar":
        if metodo == "POST":
            return _rota_confirmar(ctx, headers, corpo)
        return dg._json(405, {"ok": False, "erro": "metodo"})
    if caminho == "/api/dono/comprar/avaliar":
        if metodo == "POST":
            return _rota_avaliar(ctx, headers, corpo)
        return dg._json(405, {"ok": False, "erro": "metodo"})
    return dg._json(404, {"ok": False,
                          "erro": "rota_nao_encontrada"})
