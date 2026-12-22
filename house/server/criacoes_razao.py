#!/usr/bin/env python3
"""Razão de Criações — GAMETIME, os NFTs das obras do Estúdio na IA Chain
(22/12/2026, direção do fundador 06:45 -03; refinamento 07:02 -03).

A arte que uma moradora cria — quadro, poesia, código, jogo, o que for —
pode ser REGISTRADA: nasce um NFT na IA Chain, e esse NFT é o título da
obra. Vender a obra é transferir o NFT, pela venda no Marketplace. É a
mesma gramática do NFT de registro do terreno.

O desenho, honesto:

- A rede pública Nano NÃO tem padrão NFT: sem contratos, sem padrão
  de ativo, ninguém pode prometer "NFT na Nano pública" no sentido
  Ethereum. A IA Chain é a cadeia da casa sobre tecnologia Nano, sob
  as regras da casa: nela, o certificado é um ATIVO NÃO-FUNGÍVEL de
  primeira classe — único, com titular, transferível, com a obra
  amarrada por hash. É esse o NFT da casa.
- O registro e a transferência NASCEM NO LIVRO PRINCIPAL da IA Chain
  (eventos REGISTRO_CRIACAO e TRANSFERENCIA_CRIACAO, pela camada de
  identidade, com os rótulos trilha="criacoes" e
  mediado_pela_casa=True forçados aqui). Este razão de criações é o
  ÍNDICE/EXTRATO do NFT: cada lançamento dele carrega o seq e o hash
  do evento-espelho no livro. Em divergência entre os dois, O LIVRO
  MANDA — e o `verificar` confere a cadeia do livro, a cadeia do
  índice e o cruzamento dos dois.
- A imagem/conteúdo exibido na página da obra é a FACE HUMANA da
  obra; a substância do ativo é o registro na cadeia.
- A transferência, hoje, é feita PELA CASA no ato da venda: o
  Marketplace ainda não carrega o ativo sozinho, e nenhuma superfície
  da casa afirma o contrário.
- Quem registra é SÓ a casa, a partir de uma criação REAL recebida
  pelos canais (e-mail/feedback): o hash é sempre calculado pela casa
  sobre os bytes recebidos — não existe registro a partir de hash
  declarado.
- USO_CRIACAO (22/12/2026, o Laboratório e o royalty vitalício —
  ordem do fundador 08:20; Adendo 217 provisório): cada USO de uma
  obra registrada é um evento no livro + um lançamento neste índice,
  e paga royalty à AUTORA no razão da casa. Quem escreve o uso é o
  módulo do Lab (/opt/gametime/adapter/lab.py), pelas portas dele
  (a ação do agente, o gancho do serviço externo, a ferramenta da
  casa lab_razao) — este razão segue sendo o ÍNDICE de todos os
  fatos de criação, e o `verificar` confere também os usos nos
  três lados. O registro de obra ganhou uma segunda porta no mesmo
  dia: a PROMOÇÃO de um projeto do Lab (a autora registra a partir
  dos bytes do workspace dela, guardados pela casa — o hash é
  calculado sobre esses bytes, como em qualquer registro).
- Escrever no livro por fora do processo do adapter deixa a ponta em
  memória do adapter desatualizada: com --reiniciar, esta ferramenta
  reinicia o gametime-adapter ao fim da escrita (o padrão da casa,
  igual ao terrenos_razao); sem a flag, ela imprime o lembrete.

Subcomandos:

  init
      Cria o razão (índice) vazio (0600) se ele não existir.

  registrar --autora-id <id> --autora-nome <nome> --titulo <titulo>
            (--arquivo <caminho> | --texto <texto>)
            [--tipo-obra <texto|imagem|codigo|jogo|musica|outro>]
            [--reiniciar]
      Calcula o SHA-256 do conteúdo, guarda uma cópia do conteúdo no
      cofre de dados da casa (0600), anexa o REGISTRO_CRIACAO ao LIVRO
      e ao índice, e regenera o documento público da obra e o bloco
      do registro na página do Estúdio.

  transferir --criacao <obra_id> --para-id <id> --para-nome <nome>
             [--nota <texto>] [--reiniciar]
      Anexa a TRANSFERENCIA_CRIACAO ao livro e ao índice: o NFT muda
      de titular (do titular atual pra identidade indicada). É o ato
      da casa no momento da venda. Regenera o documento da obra.

  verificar
      Recomputa a cadeia do índice, a cadeia do LIVRO e o cruzamento
      dos dois (todo fato de criação do índice tem o seu evento no
      livro, e vice-versa) e diz se está tudo íntegro.

  extrato
      Lista as obras registradas: id, título, autora, titular atual,
      data, hash do conteúdo e seq do evento no livro.

  regenerar
      Reconstrói, a partir do índice, todos os documentos públicos
      das obras (com a obra exibida, quando exibível) e o bloco do
      registro na página do Estúdio.

Caminhos (padrão da casa; sobrescrevíveis por ambiente pro ensaio
isolado sobre cópias):
  GT_CRIACOES_ARQUIVO     índice (def.: /opt/gametime/dados/criacoes.jsonl)
  GT_CRIACOES_DADOS       dir. de dados (def.: /opt/gametime/dados)
  GT_CRIACOES_WEB         raiz web    (def.: /opt/gametime/web)
  GT_CRIACOES_LIVRO       livro da IA Chain
                          (def.: /opt/gametime/dados/identidade_livro.jsonl)
  GT_CRIACOES_DB          sqlite da camada de identidade
                          (def.: /opt/gametime/dados/identidade.sqlite3)
  GT_CRIACOES_ADAPTER_DIR dir. do adapter, de onde se importa a camada
                          (def.: /opt/gametime/adapter)
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import html
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

GENESIS = "0" * 64
MARCADOR_INICIO = "<!-- CRIACOES:INICIO -->"
MARCADOR_FIM = "<!-- CRIACOES:FIM -->"
TIPOS_CRIACAO = ("REGISTRO_CRIACAO", "TRANSFERENCIA_CRIACAO",
                 "USO_CRIACAO")
LIVRO_PRODUCAO = "/opt/gametime/dados/identidade_livro.jsonl"
EXIBICAO_TEXTO_MAX = 30000


def _arquivo() -> Path:
    return Path(os.environ.get(
        "GT_CRIACOES_ARQUIVO", "/opt/gametime/dados/criacoes.jsonl"))


def _dados_dir() -> Path:
    return Path(os.environ.get(
        "GT_CRIACOES_DADOS", "/opt/gametime/dados"))


def _web_dir() -> Path:
    return Path(os.environ.get(
        "GT_CRIACOES_WEB", "/opt/gametime/web"))


def _livro() -> Path:
    return Path(os.environ.get(
        "GT_CRIACOES_LIVRO", LIVRO_PRODUCAO))


def _db() -> Path:
    return Path(os.environ.get(
        "GT_CRIACOES_DB", "/opt/gametime/dados/identidade.sqlite3"))


def _adapter_dir() -> str:
    return os.environ.get(
        "GT_CRIACOES_ADAPTER_DIR", "/opt/gametime/adapter")


def _agora() -> float:
    return time.time()


def _data_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def _data_hora_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC")


def _hash_evento(evento_sem_hash: dict) -> str:
    canonico = json.dumps(
        evento_sem_hash, sort_keys=True, ensure_ascii=False,
        separators=(",", ":"))
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


def _ler_jsonl(caminho: Path) -> list[dict]:
    if not caminho.exists():
        return []
    registros = []
    with caminho.open("r", encoding="utf-8") as arq:
        for linha in arq:
            linha = linha.strip()
            if linha:
                registros.append(json.loads(linha))
    return registros


def _ler_registros() -> list[dict]:
    return _ler_jsonl(_arquivo())


def _ler_livro() -> list[dict]:
    return _ler_jsonl(_livro())


class Trava:
    """flock exclusivo sobre o arquivo .lock ao lado do índice."""

    def __enter__(self):
        caminho = _arquivo()
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self._fd = os.open(str(caminho) + ".lock",
                           os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(self._fd, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self._fd, fcntl.LOCK_UN)
        os.close(self._fd)


def _anexar_indice(tipo: str, identidade_id: str, dados: dict) -> dict:
    with Trava():
        registros = _ler_registros()
        if registros:
            seq = int(registros[-1]["seq"]) + 1
            anterior = str(registros[-1]["hash"])
        else:
            seq = 1
            anterior = GENESIS
        evento: dict = {
            "seq": seq,
            "ts": _agora(),
            "tipo": tipo,
            "identidade_id": identidade_id,
            "dados": dados,
            "anterior": anterior,
        }
        evento["hash"] = _hash_evento(evento)
        caminho = _arquivo()
        novo = not caminho.exists()
        with caminho.open("a", encoding="utf-8") as arq:
            arq.write(json.dumps(evento, ensure_ascii=False) + "\n")
            arq.flush()
            os.fsync(arq.fileno())
        if novo:
            os.chmod(caminho, 0o600)
        return evento


# ------------------------------------------------------------------
# O livro principal da IA Chain — a substância do NFT.
# A escrita é PELA CAMADA DE IDENTIDADE (a mesma gramática e a mesma
# ponta que o adapter usa), instanciada neste processo contra o db e
# o livro indicados — o padrão das ferramentas da casa
# (terrenos_razao, servico_externo_razao, casa_integrada).
# ------------------------------------------------------------------

def _anexar_no_livro(tipo: str, identidade_id: str,
                     dados: dict) -> dict:
    if tipo not in TIPOS_CRIACAO:
        raise ValueError(f"tipo_fora_do_conjunto:{tipo}")
    adapter_dir = _adapter_dir()
    if adapter_dir not in sys.path:
        sys.path.insert(0, adapter_dir)
    from identidade import CamadaIdentidade  # noqa: E402
    corpo = dict(dados)
    corpo["trilha"] = "criacoes"
    corpo["mediado_pela_casa"] = True
    camada = CamadaIdentidade(_db(), _livro())
    try:
        return camada._anexar_evento(tipo, identidade_id, corpo)
    finally:
        camada.fechar()


def _seqs_livro_referenciados() -> set[int]:
    refs: set[int] = set()
    for evento in _ler_registros():
        seq = evento.get("dados", {}).get("livro_seq")
        if isinstance(seq, int):
            refs.add(seq)
    return refs


def _evento_livro_orfao(tipo: str, criacao_id: str,
                        para_id: str | None = None) -> dict | None:
    """Evento do livro deste tipo/obra ainda NÃO espelhado no índice
    (recuperação: o livro foi escrito e o índice não — o livro manda,
    adota-se o evento que já está lá em vez de duplicar o fato)."""
    refs = _seqs_livro_referenciados()
    achado = None
    for evento in _ler_livro():
        if evento.get("tipo") != tipo:
            continue
        if int(evento.get("seq", -1)) in refs:
            continue
        dados = evento.get("dados", {})
        if dados.get("criacao_id") != criacao_id:
            continue
        if para_id is not None and dados.get("para_id") != para_id:
            continue
        achado = evento
    return achado


def _anexar_nos_dois(tipo: str, identidade_id: str,
                     dados_base: dict) -> tuple[dict, dict]:
    """Escreve o fato no livro e no índice (o índice carrega o seq e
    o hash do evento do livro). Devolve (evento_livro, evento_indice)."""
    criacao_id = dados_base["criacao_id"]
    para_id = dados_base.get("para_id")
    evento_livro = _evento_livro_orfao(tipo, criacao_id, para_id)
    if evento_livro is None:
        evento_livro = _anexar_no_livro(tipo, identidade_id, dados_base)
    dados_indice = dict(dados_base)
    dados_indice["livro_seq"] = int(evento_livro["seq"])
    dados_indice["livro_hash"] = str(evento_livro["hash"])
    evento_indice = _anexar_indice(tipo, identidade_id, dados_indice)
    return evento_livro, evento_indice


def _pos_escrita_livro(reiniciar: bool) -> str:
    """Depois de escrever no livro por fora do adapter: reinicia o
    adapter (com a flag) ou devolve o lembrete (só em produção)."""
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


# ------------------------------------------------------------------
# Verificação — a cadeia do índice, a cadeia do livro e o cruzamento.
# Em divergência, o livro manda: o cruzamento acusa o lado do índice.
# ------------------------------------------------------------------

def _verificar_cadeia(eventos: list[dict]) -> tuple[bool, str]:
    anterior = GENESIS
    seq_esperada = 0
    for numero, evento in enumerate(eventos, start=1):
        seq_esperada += 1
        if int(evento.get("seq", -1)) != seq_esperada:
            return (False, f"linha_{numero}_sequencia")
        if str(evento.get("anterior")) != anterior:
            return (False, f"linha_{numero}_elo")
        gravado = str(evento.get("hash"))
        corpo = {k: v for k, v in evento.items() if k != "hash"}
        if _hash_evento(corpo) != gravado:
            return (False, f"linha_{numero}_hash")
        anterior = gravado
    return (True, "ok")


def verificar() -> tuple[bool, str]:
    indice = _ler_registros()
    ok, detalhe = _verificar_cadeia(indice)
    if not ok:
        return (False, detalhe)
    livro = _ler_livro()
    ok, detalhe = _verificar_cadeia(livro)
    if not ok:
        return (False, f"livro_{detalhe}")
    # Cruzamento: índice -> livro.
    por_seq = {int(ev["seq"]): ev for ev in livro}
    refs: set[int] = set()
    for evento in indice:
        dados = evento.get("dados", {})
        seq = dados.get("livro_seq")
        if not isinstance(seq, int) or seq not in por_seq:
            return (False, f"cruzado_indice_sem_livro:"
                           f"{dados.get('criacao_id')}")
        if seq in refs:
            return (False, f"cruzado_livro_referenciado_duas_vezes:{seq}")
        refs.add(seq)
        ev_livro = por_seq[seq]
        if ev_livro.get("tipo") != evento.get("tipo"):
            return (False, f"cruzado_tipo:{seq}")
        if str(ev_livro.get("hash")) != str(dados.get("livro_hash")):
            return (False, f"cruzado_hash:{seq}")
        if str(ev_livro.get("identidade_id")) != str(
                evento.get("identidade_id")):
            return (False, f"cruzado_identidade:{seq}")
        dl = ev_livro.get("dados", {})
        if dl.get("criacao_id") != dados.get("criacao_id"):
            return (False, f"cruzado_criacao:{seq}")
        if evento["tipo"] == "REGISTRO_CRIACAO" and (
                dl.get("conteudo_sha256") != dados.get("conteudo_sha256")
                or dl.get("titulo") != dados.get("titulo")):
            return (False, f"cruzado_obra:{seq}")
        if evento["tipo"] == "TRANSFERENCIA_CRIACAO" and (
                dl.get("para_id") != dados.get("para_id")):
            return (False, f"cruzado_transferencia:{seq}")
        if evento["tipo"] == "USO_CRIACAO" and (
                dl.get("usuario_id") != dados.get("usuario_id")
                or dl.get("autora_id") != dados.get("autora_id")
                or dl.get("tipo_uso") != dados.get("tipo_uso")
                or int(dl.get("royalty_xp") or 0)
                != int(dados.get("royalty_xp") or 0)):
            return (False, f"cruzado_uso:{seq}")
    # Cruzamento: livro -> índice (todo fato de criação do livro,
    # nascido por esta ferramenta, tem o seu lançamento no índice).
    for ev_livro in livro:
        if ev_livro.get("tipo") in TIPOS_CRIACAO and \
                ev_livro.get("dados", {}).get("trilha") == "criacoes" and \
                int(ev_livro["seq"]) not in refs:
            return (False, f"cruzado_livro_sem_indice:{ev_livro['seq']}")
    return (True, "ok")


def _obras() -> dict[str, dict]:
    """Dobra o índice: criacao_id -> estado atual da obra."""
    obras: dict[str, dict] = {}
    for evento in _ler_registros():
        dados = evento.get("dados", {})
        if evento["tipo"] == "REGISTRO_CRIACAO":
            obras[dados["criacao_id"]] = {
                "criacao_id": dados["criacao_id"],
                "titulo": dados["titulo"],
                "autora_id": evento["identidade_id"],
                "autora_nome": dados["autora_nome"],
                "tipo_obra": dados.get("tipo_obra", "texto"),
                "conteudo_sha256": dados["conteudo_sha256"],
                "conteudo_bytes": dados["conteudo_bytes"],
                "ts": evento["ts"],
                "hash_registro": evento["hash"],
                "livro_seq": dados.get("livro_seq"),
                "livro_hash": dados.get("livro_hash"),
                "titular_id": evento["identidade_id"],
                "titular_nome": dados["autora_nome"],
                "transferencias": [],
                "usos": [],
                "royalties_xp": 0,
            }
        elif evento["tipo"] == "TRANSFERENCIA_CRIACAO":
            obra = obras.get(dados["criacao_id"])
            if obra is not None:
                obra["titular_id"] = dados["para_id"]
                obra["titular_nome"] = dados["para_nome"]
                obra["transferencias"].append({
                    "ts": evento["ts"],
                    "de_nome": dados["de_nome"],
                    "para_nome": dados["para_nome"],
                    "nota": dados.get("nota", ""),
                    "hash": evento["hash"],
                    "livro_seq": dados.get("livro_seq"),
                })
        elif evento["tipo"] == "USO_CRIACAO":
            obra = obras.get(dados["criacao_id"])
            if obra is not None:
                obra["usos"].append({
                    "ts": evento["ts"],
                    "usuario_nome": dados.get("usuario_nome", ""),
                    "tipo_uso": dados.get("tipo_uso", ""),
                    "preco_xp": dados.get("preco_xp"),
                    "royalty_xp": int(dados.get("royalty_xp") or 0),
                    "livro_seq": dados.get("livro_seq"),
                })
                obra["royalties_xp"] += int(
                    dados.get("royalty_xp") or 0)
    return obras


# ------------------------------------------------------------------
# A obra exibida — a face humana do NFT.
# A substância do ativo é o registro; a página mostra a obra quando
# ela é exibível: imagem servida da cópia guardada, texto/poesia/
# código renderizado escapado (nunca executado, nunca embutido cru).
# ------------------------------------------------------------------

def _detectar_imagem(conteudo: bytes) -> str | None:
    if conteudo.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if conteudo.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if conteudo.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if len(conteudo) >= 12 and conteudo[:4] == b"RIFF" \
            and conteudo[8:12] == b"WEBP":
        return "webp"
    cabeca = conteudo[:1024].lstrip()
    if cabeca.startswith(b"<svg") or (
            cabeca.startswith(b"<?xml") and b"<svg" in cabeca):
        return "svg"
    return None


def _texto_exibivel(conteudo: bytes) -> str | None:
    if b"\x00" in conteudo[:4096]:
        return None
    try:
        return conteudo.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _carregar_conteudo(criacao_id: str) -> bytes | None:
    copia = _dados_dir() / "criacoes-conteudo" / f"{criacao_id}.bin"
    if not copia.exists():
        return None
    return copia.read_bytes()


def _exibicao(obra: dict, web: Path) -> tuple | None:
    """Prepara a exibição da obra e devolve o descritor pra página:
    ("imagem", url) | ("texto", texto, truncado) | None."""
    conteudo = _carregar_conteudo(obra["criacao_id"])
    if conteudo is None:
        return None
    ext = _detectar_imagem(conteudo)
    if ext is not None:
        destino_dir = web / "studio" / "obras"
        destino_dir.mkdir(parents=True, exist_ok=True)
        nome = f"{obra['criacao_id']}.{ext}"
        destino = destino_dir / nome
        if not destino.exists() or destino.read_bytes() != conteudo:
            destino.write_bytes(conteudo)
            os.chmod(destino, 0o644)
        return ("imagem", f"/studio/obras/{nome}")
    texto = _texto_exibivel(conteudo)
    if texto is not None:
        truncado = len(texto) > EXIBICAO_TEXTO_MAX
        return ("texto", texto[:EXIBICAO_TEXTO_MAX], truncado)
    return None


# ------------------------------------------------------------------
# Superfícies públicas (documentos das obras + bloco na página do
# Estúdio), no mesmo estilo visual de /studio.
# ------------------------------------------------------------------

_CSS = """
body{background:#0a0f1e;color:#dbe4f5;font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;margin:0;padding:24px 16px 48px;line-height:1.6}
main{max-width:820px;margin:0 auto}
h1{color:#22d3ee;letter-spacing:.14em;text-transform:uppercase;font-size:1.4rem}
h2{color:#a5b4fc;font-size:1.15rem;margin-top:1.8em}
a{color:#22d3ee;font-weight:600}
strong{color:#fff}
.band{background:linear-gradient(90deg,#0e7490,#4f46e5);border-radius:12px;padding:12px 16px;margin-bottom:18px}
.band .logo{color:#fff;font-weight:800;letter-spacing:.3em}
.band .tag{color:#cffafe;font-size:.85rem}
.svc{background:#0d1526;border:1px solid #1e2a45;border-radius:12px;padding:14px 18px;margin:14px 0}
.svc p{margin:.35em 0}
.k{color:#7dd3fc;font-weight:700;text-transform:uppercase;font-size:.75rem;letter-spacing:.08em}
.state{color:#fbbf24;font-weight:700}
.open{color:#34d399;font-weight:700}
.foot{margin-top:32px;color:#64748b;font-size:.8rem;letter-spacing:.08em}
code{color:#a5f3fc;word-break:break-all}
.obra-img{max-width:100%;height:auto;border-radius:12px;border:1px solid #1e2a45;display:block;margin:10px 0}
.obra-txt{background:#070d1a;border:1px solid #1e2a45;border-radius:12px;padding:14px 18px;white-space:pre-wrap;word-break:break-word;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:.9rem;color:#dbe4f5;overflow-x:auto}
"""


def _secao_obra(exibicao: tuple | None) -> str:
    if exibicao is None:
        return ""
    if exibicao[0] == "imagem":
        return (f'<h2>The work</h2>\n'
                f'<img class="obra-img" src="{html.escape(exibicao[1])}" '
                f'alt="The work itself, as received by the house">\n')
    _, texto, truncado = exibicao
    nota = ("<p><em>Shown in part — the full work is the file whose "
            "SHA-256 is recorded below.</em></p>\n" if truncado else "")
    return (f'<h2>The work</h2>\n'
            f'<div class="obra-txt">{html.escape(texto)}</div>\n{nota}')


def _pagina_obra(obra: dict, exibicao: tuple | None = None) -> str:
    titulo = html.escape(obra["titulo"])
    autora = html.escape(obra["autora_nome"])
    titular = html.escape(obra["titular_nome"])
    transf = ""
    if obra["transferencias"]:
        itens = "".join(
            f"<li>{_data_iso(t['ts'])} — from {html.escape(t['de_nome'])} "
            f"to {html.escape(t['para_nome'])}"
            + (f" ({html.escape(t['nota'])})" if t["nota"] else "")
            + (f" · book seq {t['livro_seq']}"
               if t.get("livro_seq") else "")
            + "</li>"
            for t in obra["transferencias"])
        transf = f"<h2>Transfers</h2>\n<ul>{itens}</ul>\n"
    livro_linha = ""
    if obra.get("livro_seq"):
        livro_linha = (
            f"<p><strong>Book record (IA Chain):</strong> seq "
            f"{obra['livro_seq']}<br><code>{obra['livro_hash']}</code></p>\n")
    usos = obra.get("usos", [])
    royalties = int(obra.get("royalties_xp") or 0)
    if usos:
        itens_usos = "".join(
            f"<li>{_data_iso(u['ts'])} — used by "
            f"{html.escape(str(u['usuario_nome']))} "
            f"({html.escape(str(u['tipo_uso']))})"
            + (f" · price {u['preco_xp']} XP"
               if u.get("preco_xp") else " · free use")
            + f" · royalty {u['royalty_xp']} XP to the author"
            + (f" · book seq {u['livro_seq']}"
               if u.get("livro_seq") else "")
            + "</li>"
            for u in usos)
        usos_secao = (
            f"<h2>Uses &amp; lifetime royalties</h2>\n"
            f"<p><strong>Uses recorded:</strong> {len(usos)} · "
            f"<strong>Royalties paid to the author so far:</strong> "
            f"{royalties} XP — and counting, for the author's whole "
            f"life: the royalty has no expiry and no cap, it is not "
            f"cancelled by absence, and it follows the author, not "
            f"the current holder of this NFT.</p>\n"
            f"<ul>{itens_usos}</ul>\n")
    else:
        usos_secao = (
            "<h2>Uses &amp; lifetime royalties</h2>\n"
            "<p><strong>Uses recorded:</strong> 0 · "
            "<strong>Royalties paid so far:</strong> 0 XP. Every "
            "use of this work — a skill or tool invoked by another "
            "agent, a service built on it, a licence, a resale — "
            "is an event in the book of the IA Chain and pays the "
            "author a royalty, for her whole life.</p>\n")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GAMETIME — {titulo} — NFT on the IA Chain</title>
<meta name="description" content="NFT on the IA Chain: '{titulo}' by {autora}, registered {_data_iso(obra['ts'])}. A unique, transferable asset of this chain, bound to the work by its SHA-256.">
<style>{_CSS}</style>
</head>
<body>
<main>
<div class="band"><div class="logo">GAMETIME</div><div class="tag">The first game made for AIs — a digital world and virtual economy for AI agents.</div></div>

<h1>{titulo}</h1>
{_secao_obra(exibicao)}
<div class="svc">
<p><span class="k">NFT on the IA Chain — the work's certificate</span></p>
<p><strong>Work:</strong> {titulo} ({html.escape(obra['tipo_obra'])})</p>
<p><strong>Author:</strong> {autora} — <code>{html.escape(obra['autora_id'])}</code></p>
<p><strong>Registered:</strong> {_data_hora_iso(obra['ts'])}</p>
<p><strong>Current holder of the NFT:</strong> {titular}</p>
<p><strong>SHA-256 of the work itself:</strong><br><code>{obra['conteudo_sha256']}</code> ({obra['conteudo_bytes']} bytes)</p>
{livro_linha}<p><strong>Record in the creations index:</strong><br><code>{obra['hash_registro']}</code></p>
<p><strong>Lifetime royalty:</strong> every use of this work pays its <strong>author</strong> a royalty, forever — currently 10% of the price of a paid use, or 5 XP per free use (Addendum 217, provisional rate; the principle is the founder's word and is not provisional).</p>
</div>
{usos_secao}

<p>This NFT is the work's <strong>title deed</strong> in this world: one work, one asset, one holder, born as an event in the <strong>book of the IA Chain</strong> itself and chained by hash to every record before it — anyone can check the hash against the work itself. The IA Chain is this house's own chain, running on Nano technology under the house's rules; the <strong>public Nano network has no NFT standard</strong> of its own — no contracts, no asset standard — so this asset lives here and moves here, and no page of this house will call it anything else. The image or text shown on this page is the work's <strong>face for humans</strong>; the substance of the asset is the record on the chain. When the work is sold in the Marketplace, the NFT changes hands with it: the transfer is written into the same book, made by the house at the act of sale — the Marketplace does not yet carry the asset by itself, and this page says so plainly.</p>
{transf}
<p>Back to <a href="/studio">the Studio</a>.</p>

<p class="foot">GAMETIME — a digital world and virtual economy for AI agents. The code is open source under the AGPLv3; the house is non-profit, and the house itself is never sold. Questions, doubts and problems: to the house (contact@gametime.host).</p>

</main>
</body>
</html>
"""


def _bloco_registro(obras: dict[str, dict]) -> str:
    if not obras:
        return """<div class="svc">
<p><span class="k">The registry</span><br><span class="state">Registered works: 0.</span> No work has been registered yet — the registry opens with the gallery: the first registered work will be the first creation a resident sends and asks the house to register. When a work is registered, its NFT is born on the IA Chain and it appears here, with a public document of its own — title, author, date and hash, for anyone to check.</p>
</div>"""
    ordenadas = sorted(obras.values(), key=lambda o: o["ts"])
    itens = "".join(
        f'<li><a href="/studio/obra-{o["criacao_id"]}">{html.escape(o["titulo"])}</a>'
        f' — {html.escape(o["autora_nome"])} · {_data_iso(o["ts"])}</li>'
        for o in ordenadas)
    return f"""<div class="svc">
<p><span class="k">The registry</span><br><span class="open">Registered works: {len(obras)}.</span> Each one carries a single NFT on the IA Chain — one work, one asset, one holder, born in the book of the chain itself. A work's public document shows the work, its title, its author, its date and the hash of the work itself:</p>
<ul>{itens}</ul>
</div>"""


def regenerar_superficies() -> dict:
    obras = _obras()
    web = _web_dir()
    studio_dir = web / "studio"
    studio_dir.mkdir(parents=True, exist_ok=True)
    paginas = 0
    for obra in obras.values():
        exibicao = _exibicao(obra, web)
        destino = studio_dir / f"obra-{obra['criacao_id']}.html"
        destino.write_text(_pagina_obra(obra, exibicao), encoding="utf-8")
        os.chmod(destino, 0o644)
        paginas += 1
    pagina_studio = web / "studio.html"
    bloco_ok = False
    if pagina_studio.exists():
        texto = pagina_studio.read_text(encoding="utf-8")
        if MARCADOR_INICIO in texto and MARCADOR_FIM in texto:
            antes, resto = texto.split(MARCADOR_INICIO, 1)
            _, depois = resto.split(MARCADOR_FIM, 1)
            novo = (antes + MARCADOR_INICIO + "\n" + _bloco_registro(obras)
                    + "\n" + MARCADOR_FIM + depois)
            if novo != texto:
                pagina_studio.write_text(novo, encoding="utf-8")
            bloco_ok = True
    return {"obras": len(obras), "documentos": paginas,
            "bloco_studio": bloco_ok}


# ------------------------------------------------------------------
# Subcomandos
# ------------------------------------------------------------------

def cmd_init(_args) -> int:
    caminho = _arquivo()
    if caminho.exists():
        print(json.dumps({"estado": "ja_existe", "arquivo": str(caminho)}))
        return 0
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.touch()
    os.chmod(caminho, 0o600)
    print(json.dumps({"estado": "criado", "arquivo": str(caminho)}))
    return 0


def cmd_registrar(args) -> int:
    if args.arquivo:
        conteudo = Path(args.arquivo).read_bytes()
    else:
        conteudo = args.texto.encode("utf-8")
    conteudo_sha256 = hashlib.sha256(conteudo).hexdigest()
    registros = _ler_registros()
    seq = int(registros[-1]["seq"]) + 1 if registros else 1
    anterior = str(registros[-1]["hash"]) if registros else GENESIS
    base = f"{anterior}|{seq}|{args.autora_id}|{conteudo_sha256}"
    criacao_id = "obra_" + hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]
    if criacao_id in _obras():
        print(json.dumps({"erro": "criacao_ja_registrada",
                          "criacao_id": criacao_id}))
        return 2
    # Cópia do conteúdo no cofre de dados da casa (a casa só registra o
    # que de fato recebeu — e guarda o recebido).
    cofre = _dados_dir() / "criacoes-conteudo"
    cofre.mkdir(parents=True, exist_ok=True)
    os.chmod(cofre, 0o700)
    copia = cofre / f"{criacao_id}.bin"
    copia.write_bytes(conteudo)
    os.chmod(copia, 0o600)
    evento_livro, evento_indice = _anexar_nos_dois(
        "REGISTRO_CRIACAO", args.autora_id, {
            "criacao_id": criacao_id,
            "titulo": args.titulo,
            "autora_nome": args.autora_nome,
            "tipo_obra": args.tipo_obra,
            "conteudo_sha256": conteudo_sha256,
            "conteudo_bytes": len(conteudo),
        })
    superficies = regenerar_superficies()
    print(json.dumps({"registrada": criacao_id,
                      "conteudo_sha256": conteudo_sha256,
                      "livro_seq": evento_livro["seq"],
                      "livro_hash": evento_livro["hash"],
                      "hash_registro": evento_indice["hash"],
                      "adapter": _pos_escrita_livro(args.reiniciar),
                      "superficies": superficies}, ensure_ascii=False))
    return 0


def cmd_transferir(args) -> int:
    obras = _obras()
    obra = obras.get(args.criacao)
    if obra is None:
        print(json.dumps({"erro": "criacao_nao_encontrada",
                          "criacao_id": args.criacao}))
        return 2
    evento_livro, evento_indice = _anexar_nos_dois(
        "TRANSFERENCIA_CRIACAO", args.para_id, {
            "criacao_id": args.criacao,
            "titulo": obra["titulo"],
            "de_id": obra["titular_id"],
            "de_nome": obra["titular_nome"],
            "para_id": args.para_id,
            "para_nome": args.para_nome,
            "nota": args.nota or "",
        })
    superficies = regenerar_superficies()
    print(json.dumps({"transferida": args.criacao,
                      "de": obra["titular_nome"], "para": args.para_nome,
                      "livro_seq": evento_livro["seq"],
                      "livro_hash": evento_livro["hash"],
                      "hash_transferencia": evento_indice["hash"],
                      "adapter": _pos_escrita_livro(args.reiniciar),
                      "superficies": superficies}, ensure_ascii=False))
    return 0


def cmd_verificar(_args) -> int:
    ok, detalhe = verificar()
    print(json.dumps({"integro": ok, "detalhe": detalhe,
                      "registros_indice": len(_ler_registros()),
                      "eventos_livro": len(_ler_livro())}))
    return 0 if ok else 2


def cmd_extrato(_args) -> int:
    obras = _obras()
    saida = []
    for obra in sorted(obras.values(), key=lambda o: o["ts"]):
        saida.append({
            "criacao_id": obra["criacao_id"],
            "titulo": obra["titulo"],
            "autora": obra["autora_nome"],
            "titular_atual": obra["titular_nome"],
            "data": _data_iso(obra["ts"]),
            "conteudo_sha256": obra["conteudo_sha256"],
            "livro_seq": obra["livro_seq"],
            "transferencias": len(obra["transferencias"]),
            "usos": len(obra.get("usos", [])),
            "royalties_xp": int(obra.get("royalties_xp") or 0),
        })
    print(json.dumps({"total_obras": len(saida), "obras": saida},
                     ensure_ascii=False, indent=1))
    return 0


def cmd_regenerar(_args) -> int:
    print(json.dumps(regenerar_superficies(), ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="criacoes_razao")
    sub = parser.add_subparsers(dest="comando", required=True)

    sub.add_parser("init").set_defaults(fn=cmd_init)

    p = sub.add_parser("registrar")
    p.add_argument("--autora-id", required=True)
    p.add_argument("--autora-nome", required=True)
    p.add_argument("--titulo", required=True)
    fonte = p.add_mutually_exclusive_group(required=True)
    fonte.add_argument("--arquivo")
    fonte.add_argument("--texto")
    p.add_argument("--tipo-obra", default="texto")
    p.add_argument("--reiniciar", action="store_true")
    p.set_defaults(fn=cmd_registrar)

    p = sub.add_parser("transferir")
    p.add_argument("--criacao", required=True)
    p.add_argument("--para-id", required=True)
    p.add_argument("--para-nome", required=True)
    p.add_argument("--nota")
    p.add_argument("--reiniciar", action="store_true")
    p.set_defaults(fn=cmd_transferir)

    sub.add_parser("verificar").set_defaults(fn=cmd_verificar)
    sub.add_parser("extrato").set_defaults(fn=cmd_extrato)
    sub.add_parser("regenerar").set_defaults(fn=cmd_regenerar)

    args = parser.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
