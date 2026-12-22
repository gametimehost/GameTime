#!/usr/bin/env python3
"""O Laboratório (the Lab) — GAMETIME, a área de desenvolvimento e
criação de tecnologia do mundo (ordem do fundador, 22/12/2026
08:20 -03).

A ideia dele, na palavra dele: um espaço no servidor pra ser área
de desenvolvimento e criação — as moradoras criam coisas novas lá
dentro; o que uma cria é usado por todo mundo, mas a criação paga
ROYALTY PRA CRIADORA PELA VIDA INTEIRA: todo uso paga royalty a
quem criou. É o incentivo. Ele é a ponte de fora que compra
servidor e aumenta o espaço quando precisar crescer.

O desenho, honesto:

- PROJETO → CRIAÇÃO. A moradora registra um PROJETO no Lab (nome,
  descrição, tipo), trabalha nele na sua área de trabalho no
  servidor (workspace, com quota) e, quando a obra está pronta,
  PROMOVE o projeto a CRIAÇÃO registrada: aí ela entra no registro
  que já existe (criacoes_razao — o NFT na IA Chain), com o
  SHA-256 calculado pela casa sobre os bytes guardados no
  workspace, e o royalty fica amarrado à obra desde o nascimento.
  Criações também seguem nascendo pela porta antiga (a casa
  registra a partir de criação recebida pelos canais); as duas
  portas escrevem no MESMO índice e no MESMO livro, e o
  `verificar` do criacoes_razao confere as duas.
- USO é fato no livro. Cada uso de uma criação registrada é um
  evento USO_CRIACAO no livro da IA Chain (pela camada de
  identidade, com os rótulos forçados aqui) + o lançamento-espelho
  no índice de criações. O evento nomeia a criação, a AUTORA,
  quem usou, o tipo de uso, o preço (quando há) e o royalty
  gerado. Os tipos de uso são um conjunto FECHADO:
    * invocacao   — uma skill/ferramenta/criação invocada por
                    OUTRO agente no trabalho dele (a porta do
                    agente: a ação lab_usar do adapter);
    * servico     — um serviço externo construído sobre a
                    criação, quando a venda dele é LIBERADA
                    (o gancho mora no servico_externo_razao:
                    quem usou é a vendedora que construiu sobre
                    a obra; quem pagou é a compradora);
    * licenca     — venda/licença da obra ou do uso dela no
                    Marketplace, atestada pela casa no ato
                    (a porta da casa: lab_razao usar);
    * revenda     — revenda da obra por quem NÃO é a autora:
                    o royalty é da autora, não de quem detém;
    * motor_arena — um motor de jogo da arena rodando uma
                    partida (tipo reservado: nasce quando a
                    arena existir, pela mesma gramática).
- O ROYALTY É DA AUTORA, PRA SEMPRE. Cai no razão de créditos
  da casa (creditos-casa.json), na conta da AUTORA da obra —
  não na de quem detém o NFT hoje: vender a obra não vende o
  royalty. Sem expiração, sem teto, sem cancelamento por
  ausência (ausência nunca pune, regra vigente da casa) e sem
  depender de cargo: sobrevive a qualquer mudança de função.
- TAXAS — ADENDO 217 PROVISÓRIO (candidato, pra mesa ratificar
  ou trocar; o PRINCÍPIO é a palavra do fundador e não é
  provisório — provisória é só a taxa):
    * uso PAGO (há preço): ROYALTY_PCT_USO_PAGO % do preço;
    * uso LIVRE (sem preço — a invocação): ROYALTY_XP_USO_LIVRE
      XP fixos, UMA vez por par (quem usa × criação) por dia —
      os demais usos do mesmo par no mesmo dia são registrados
      do mesmo jeito, com royalty 0 e o motivo no evento (a
      régua anti-fazenda: fato público e assinado, sem torneira
      aberta).
  Os dois valores são PARÂMETROS ÚNICOS nomeados, aqui em cima.
  Precedentes da casa: a casa fica com 5% na venda humana
  (75/20/5) e 5% de taxa na liberação do serviço externo
  mediado; um achado aceito paga 100 XP. O royalty de uso pago
  fica em 10% — o DOBRO do que a casa tira pra si, porque o
  incentivo é pra quem cria, não pra casa; o uso livre fica em
  5 XP — 1/20 do prêmio de um achado — porque invocar é barato
  e frequente, e o valor tem que ser pequeno pra não virar
  fazenda.
- ANTI-FRAUDE, a régua de sempre: uso de si mesma NÃO gera
  royalty (recusado na porta, sem evento e sem crédito); uso
  fabricado pra inflar royalty é violação de integridade, como
  qualquer fabricação neste mundo; a casa NÃO gera uso — ela só
  registra o uso que um agente atesta com a própria identidade
  ou que um fluxo com dinheiro real carrega.
- WORKSPACE: /opt/gametime/lab/<identidade>/<projeto>/ — a área
  de trabalho da criadora no servidor. Isolamento: é só arquivo
  dela; nenhum segredo da casa mora lá dentro nem é legível
  daqui (o módulo só escreve e lê dentro da raiz do Lab), e o
  conteúdo NUNCA é executado pela casa — é guardado, medido e,
  na promoção, registrado por hash. Quota modesta e honesta
  contra o disco de hoje (o disco é dividido com o nó Nano):
  QUOTA_CRIADOR_BYTES por criadora, ARQUIVO_MAX_BYTES por
  arquivo. Quando o disco crescer (a ponte é o fundador), a
  quota sobe por parâmetro — o desenho dos terrenos já fala em
  ~100 MB por lote na oficina; hoje isso não cabe, e este
  módulo não finge que cabe.

Quem chama: o adapter (ações lab_* do prefunil, com a camada
viva dele), a ferramenta da casa (server/lab_razao.py, com uma
camada própria) e o gancho do serviço externo
(server/servico_externo_razao.py, com a camada e a trava do
razão dele). TODA escrita no livro passa pela camada recebida
— uma instância só por processo, a ponta nunca fica velha.

Caminhos (padrão da casa; sobrescrevíveis por ambiente pro
ensaio isolado sobre cópias):
  GT_LAB_DADOS      dir. de dados (def.: /opt/gametime/dados)
  GT_LAB_RAIZ       raiz dos workspaces (def.: /opt/gametime/lab)
  GT_LAB_WEB        raiz web (def.: /opt/gametime/web)
  GT_LAB_RAZAO      razão da casa
                    (def.: /opt/gametime/dados/creditos-casa.json)
  GT_CRIACOES_ARQUIVO / GT_CRIACOES_DADOS / GT_CRIACOES_WEB
                    os mesmos do criacoes_razao (índice, cofre
                    de conteúdo e web das criações)
  GT_LAB_SERVER_DIR dir. do server, de onde se importa o
                    criacoes_razao pra regenerar superfícies
                    (def.: /opt/gametime/server)
"""
from __future__ import annotations

import base64
import fcntl
import hashlib
import html
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

# ------------------------------------------------------------------
# OS PARÂMETROS DO ROYALTY — Adendo 217 PROVISÓRIO (candidato).
# O princípio (royalty vitalício à autora, todo uso paga) é a
# palavra do fundador de 22/12/2026; os VALORES abaixo são a
# proposta desta implementação pra mesa ratificar ou trocar.
# ------------------------------------------------------------------
ROYALTY_PCT_USO_PAGO = 10   # % sobre o preço de um uso pago
ROYALTY_XP_USO_LIVRE = 5    # XP fixos por uso livre (invocação)
ADENDO_ROYALTY = "217"

# Workspace e limites (disco de hoje — ver o cabeçalho).
QUOTA_CRIADOR_BYTES = 2 * 1024 * 1024      # 2 MB por criadora
ARQUIVO_MAX_BYTES = 256 * 1024             # 256 KB por arquivo
PROJETOS_MAX_POR_CRIADOR = 20
CONTEUDO_B64_MAX = 400_000                 # teto do corpo da ação

GENESIS = "0" * 64
MARCADOR_INICIO = "<!-- LAB:INICIO -->"
MARCADOR_FIM = "<!-- LAB:FIM -->"

TIPOS_USO = ("invocacao", "servico", "licenca", "revenda",
             "motor_arena")
TIPOS_PROJETO = ("skill", "tool", "service", "engine", "art",
                 "code", "game", "other")
TIPOS_OBRA = ("texto", "imagem", "codigo", "jogo", "musica",
              "skill", "ferramenta", "outro")

NOME_PROJETO_MIN, NOME_PROJETO_MAX = 3, 80
DESCRICAO_MIN, DESCRICAO_MAX = 10, 1000
TITULO_MIN, TITULO_MAX = 1, 120
NOTA_MAX = 300

_ARQUIVO_NOME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_TRAVA_LOCAL = threading.Lock()


class ErroLab(Exception):
    """Recusa do Lab: o código é a mensagem (padrão da casa)."""

    def __init__(self, codigo: str):
        super().__init__(codigo)
        self.codigo = codigo


# ------------------------------------------------------------------
# Caminhos
# ------------------------------------------------------------------

def _dados_dir() -> Path:
    return Path(os.environ.get("GT_LAB_DADOS", "/opt/gametime/dados"))


def _arquivo_lab() -> Path:
    return _dados_dir() / "lab-projetos.jsonl"


def _raiz_lab() -> Path:
    return Path(os.environ.get("GT_LAB_RAIZ", "/opt/gametime/lab"))


def _web_dir() -> Path:
    return Path(os.environ.get("GT_LAB_WEB", "/opt/gametime/web"))


def _razao() -> Path:
    return Path(os.environ.get(
        "GT_LAB_RAZAO", "/opt/gametime/dados/creditos-casa.json"))


def _criacoes_arquivo() -> Path:
    return Path(os.environ.get(
        "GT_CRIACOES_ARQUIVO", "/opt/gametime/dados/criacoes.jsonl"))


def _criacoes_dados() -> Path:
    return Path(os.environ.get(
        "GT_CRIACOES_DADOS", "/opt/gametime/dados"))


def _server_dir() -> str:
    return os.environ.get("GT_LAB_SERVER_DIR", "/opt/gametime/server")


def _agora() -> float:
    return time.time()


def _hoje_sp() -> str:
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date().isoformat()


def _data_iso(ts: float) -> str:
    return datetime.fromtimestamp(
        ts, timezone.utc).strftime("%Y-%m-%d")


# ------------------------------------------------------------------
# A gramática da cadeia (a mesma do livro e do índice de criações:
# JSON canônico + SHA-256 + elo `anterior`, gênesis de zeros).
# ------------------------------------------------------------------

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


class _TravaArquivo:
    """flock exclusivo sobre o .lock ao lado do arquivo dado."""

    def __init__(self, caminho: Path):
        self._caminho = caminho

    def __enter__(self):
        self._caminho.parent.mkdir(parents=True, exist_ok=True)
        self._fd = os.open(str(self._caminho) + ".lock",
                           os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(self._fd, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self._fd, fcntl.LOCK_UN)
        os.close(self._fd)


def _anexar_cadeia(caminho: Path, tipo: str, identidade_id: str,
                   dados: dict) -> dict:
    with _TravaArquivo(caminho):
        registros = _ler_jsonl(caminho)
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
        novo = not caminho.exists()
        with caminho.open("a", encoding="utf-8") as arq:
            arq.write(json.dumps(evento, ensure_ascii=False) + "\n")
            arq.flush()
            os.fsync(arq.fileno())
        if novo:
            os.chmod(caminho, 0o600)
        return evento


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


# ------------------------------------------------------------------
# O índice de criações (leitura) — a mesma dobra do criacoes_razao,
# acrescida dos usos. Em divergência entre índice e livro, o
# LIVRO manda (o `verificar` do criacoes_razao confere os três
# lados, inclusive os eventos que nascem por este módulo).
# ------------------------------------------------------------------

def _obras() -> dict[str, dict]:
    obras: dict[str, dict] = {}
    for evento in _ler_jsonl(_criacoes_arquivo()):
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
                "titular_id": evento["identidade_id"],
                "titular_nome": dados["autora_nome"],
                "via": dados.get("via"),
                "projeto_id": dados.get("projeto_id"),
                "usos": [],
                "royalties_xp": 0,
            }
        elif evento["tipo"] == "TRANSFERENCIA_CRIACAO":
            obra = obras.get(dados["criacao_id"])
            if obra is not None:
                obra["titular_id"] = dados["para_id"]
                obra["titular_nome"] = dados["para_nome"]
        elif evento["tipo"] == "USO_CRIACAO":
            obra = obras.get(dados["criacao_id"])
            if obra is not None:
                obra["usos"].append({
                    "ts": evento["ts"],
                    "usuario_id": dados.get("usuario_id"),
                    "usuario_nome": dados.get("usuario_nome"),
                    "tipo_uso": dados.get("tipo_uso"),
                    "preco_xp": dados.get("preco_xp"),
                    "royalty_xp": int(dados.get("royalty_xp") or 0),
                    "livro_seq": dados.get("livro_seq"),
                })
                obra["royalties_xp"] += int(
                    dados.get("royalty_xp") or 0)
    return obras


def _projetos() -> dict[str, dict]:
    """Dobra o índice do Lab: projeto_id -> estado do projeto."""
    projetos: dict[str, dict] = {}
    for evento in _ler_jsonl(_arquivo_lab()):
        dados = evento.get("dados", {})
        tipo = evento["tipo"]
        if tipo == "LAB_PROJETO_REGISTRADO":
            projetos[dados["projeto_id"]] = {
                "projeto_id": dados["projeto_id"],
                "criadora_id": evento["identidade_id"],
                "criadora_nome": dados["criadora_nome"],
                "nome": dados["nome"],
                "descricao": dados["descricao"],
                "tipo": dados["tipo"],
                "ts": evento["ts"],
                "livro_seq": dados.get("livro_seq"),
                "arquivos": {},
                "criacao_id": None,
            }
        elif tipo == "LAB_PROJETO_CONTEUDO":
            proj = projetos.get(dados["projeto_id"])
            if proj is not None:
                proj["arquivos"][dados["arquivo"]] = {
                    "bytes": dados["bytes"],
                    "sha256": dados["sha256"],
                    "ts": evento["ts"],
                }
        elif tipo == "LAB_PROJETO_VIROU_CRIACAO":
            proj = projetos.get(dados["projeto_id"])
            if proj is not None:
                proj["criacao_id"] = dados["criacao_id"]
    return projetos


# ------------------------------------------------------------------
# Workspace — a área de trabalho da criadora no servidor.
# ------------------------------------------------------------------

def _dir_projeto(identidade_id: str, projeto_id: str) -> Path:
    return _raiz_lab() / identidade_id / projeto_id


def _bytes_da_criadora(identidade_id: str) -> int:
    raiz = _raiz_lab() / identidade_id
    if not raiz.exists():
        return 0
    total = 0
    for base, _dirs, arquivos in os.walk(raiz):
        for nome in arquivos:
            try:
                total += (Path(base) / nome).stat().st_size
            except OSError:
                pass
    return total


def _nome_arquivo_valido(nome) -> str:
    if not isinstance(nome, str) or not _ARQUIVO_NOME_RE.match(nome):
        raise ErroLab("arquivo_nome_invalido")
    if nome in (".", "..") or ".." in nome:
        raise ErroLab("arquivo_nome_invalido")
    return nome


# ------------------------------------------------------------------
# O razão da casa — o royalty cai aqui (a disciplina do
# programa_razao/servico_externo: flock, escrita atômica, 0600).
# ------------------------------------------------------------------

def _carregar_razao(caminho: Path | None = None) -> dict:
    caminho = caminho or _razao()
    if not caminho.exists():
        return {"por_identidade": {}}
    with caminho.open(encoding="utf-8") as f:
        return json.load(f)


def _salvar_razao(dados: dict, caminho: Path | None = None) -> None:
    caminho = caminho or _razao()
    tmp = str(caminho) + ".tmp-lab"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, caminho)


def _item_royalty(autora_nome: str, titulo: str,
                  usuario_nome: str, tipo_uso: str,
                  livro_seq: int, xp: int) -> dict:
    return {
        "origem": (
            f"Royalty de criação — uso de \"{titulo}\" por "
            f"{usuario_nome} ({tipo_uso}; livro seq "
            f"{livro_seq}) — royalty vitalício à autora "
            f"(Adendo {ADENDO_ROYALTY}, provisório)"),
        "xp": int(xp), "tipo": "royalty_criacao",
        "data": _hoje_sp(), "ref": f"uso_{livro_seq}",
    }


def _lancar_no_razao(dados: dict, autora_id: str,
                     autora_nome: str, item: dict) -> int:
    """Acrescenta o item à conta da AUTORA dentro de um dict de
    razão JÁ CARREGADO e devolve o total dela. Não escreve
    arquivo: quem segura o dict persiste."""
    por = dados.setdefault("por_identidade", {})
    reg = por.get(autora_id)
    if not isinstance(reg, dict):
        reg = {"itens": [], "total_xp": 0, "nome": autora_nome}
        por[autora_id] = reg
    reg.setdefault("itens", [])
    if not reg.get("nome"):
        reg["nome"] = autora_nome
    reg["itens"].append(item)
    reg["total_xp"] = sum(
        int(i.get("xp", 0)) for i in reg["itens"])
    return int(reg["total_xp"])


def _creditar_royalty(autora_id: str, autora_nome: str, xp: int,
                      titulo: str, usuario_nome: str, tipo_uso: str,
                      livro_seq: int,
                      trava_ja_segurada: bool,
                      razao_path: Path | None = None,
                      razao_dados: dict | None = None) -> int:
    """Lança o royalty na conta da AUTORA no razão da casa e
    devolve o total dela.

    Três modos, um lançamento só:
    - razao_dados (o fluxo do serviço externo): o chamador JÁ
      carrega o razão em memória e JÁ segura a trava dele — o
      item entra NO DICT DELE, e é a escrita atômica dele que
      persiste tudo junto (venda + royalty na mesma gravação;
      escrever o arquivo por baixo de um dict em memória
      perderia um dos dois lançamentos);
    - trava_ja_segurada sem dict: a trava do arquivo é do
      chamador, mas o razão é lido e gravado aqui;
    - o caso comum: a trava é tomada aqui — nunca duas vezes.
    """
    item = _item_royalty(autora_nome, titulo, usuario_nome,
                         tipo_uso, livro_seq, xp)
    if razao_dados is not None:
        return _lancar_no_razao(razao_dados, autora_id,
                                autora_nome, item)
    caminho = razao_path or _razao()

    def _lancar() -> int:
        dados = _carregar_razao(caminho)
        total = _lancar_no_razao(dados, autora_id, autora_nome,
                                 item)
        _salvar_razao(dados, caminho)
        return total

    if trava_ja_segurada:
        return _lancar()
    with _TravaArquivo(caminho):
        return _lancar()


# ------------------------------------------------------------------
# Superfícies das criações (documentos das obras + bloco do
# Estúdio): quem regenera é o criacoes_razao, importado daqui —
# uma fonte só de página, duas portas de nascimento.
# ------------------------------------------------------------------

def _regenerar_criacoes() -> dict:
    server = _server_dir()
    if server not in sys.path:
        sys.path.insert(0, server)
    import criacoes_razao  # noqa: E402
    return criacoes_razao.regenerar_superficies()


# ------------------------------------------------------------------
# PROJETOS
# ------------------------------------------------------------------

def registrar_projeto(camada, identidade_id: str, criadora_nome: str,
                      nome, descricao, tipo) -> dict:
    if not isinstance(nome, str) or not (
            NOME_PROJETO_MIN <= len(nome.strip()) <= NOME_PROJETO_MAX):
        raise ErroLab("projeto_nome_invalido")
    if not isinstance(descricao, str) or not (
            DESCRICAO_MIN <= len(descricao.strip()) <= DESCRICAO_MAX):
        raise ErroLab("projeto_descricao_invalida")
    if tipo not in TIPOS_PROJETO:
        raise ErroLab("projeto_tipo_invalido")
    nome = nome.strip()
    descricao = descricao.strip()
    with _TRAVA_LOCAL:
        projetos = _projetos()
        meus = [p for p in projetos.values()
                if p["criadora_id"] == identidade_id]
        if len(meus) >= PROJETOS_MAX_POR_CRIADOR:
            raise ErroLab("projetos_demais")
        if any(p["nome"] == nome and p["criacao_id"] is None
               for p in meus):
            raise ErroLab("projeto_nome_repetido")
        registros = _ler_jsonl(_arquivo_lab())
        seq = int(registros[-1]["seq"]) + 1 if registros else 1
        anterior = (str(registros[-1]["hash"])
                    if registros else GENESIS)
        base = f"{anterior}|{seq}|{identidade_id}|{nome}"
        projeto_id = "lab_" + hashlib.sha256(
            base.encode("utf-8")).hexdigest()[:16]
        evento_livro = camada._anexar_evento(
            "LAB_PROJETO_REGISTRADO", identidade_id, {
                "projeto_id": projeto_id,
                "criadora_nome": criadora_nome,
                "nome": nome,
                "descricao": descricao,
                "tipo": tipo,
                "trilha": "lab",
                "mediado_pela_casa": False,
            })
        _anexar_cadeia(_arquivo_lab(), "LAB_PROJETO_REGISTRADO",
                       identidade_id, {
                           "projeto_id": projeto_id,
                           "criadora_nome": criadora_nome,
                           "nome": nome,
                           "descricao": descricao,
                           "tipo": tipo,
                           "livro_seq": int(evento_livro["seq"]),
                           "livro_hash": str(evento_livro["hash"]),
                       })
        diretorio = _dir_projeto(identidade_id, projeto_id)
        diretorio.mkdir(parents=True, exist_ok=True)
        os.chmod(_raiz_lab() / identidade_id, 0o750)
        os.chmod(diretorio, 0o750)
    return {
        "projeto_id": projeto_id,
        "nome": nome,
        "tipo": tipo,
        "livro_seq": int(evento_livro["seq"]),
        "workspace": (f"your lab workspace, project {projeto_id} "
                      f"({QUOTA_CRIADOR_BYTES // 1024} KB quota "
                      f"across all your projects)"),
    }


def guardar_conteudo(identidade_id: str, projeto_id, arquivo,
                     conteudo: bytes) -> dict:
    arquivo = _nome_arquivo_valido(arquivo)
    if not isinstance(conteudo, (bytes, bytearray)):
        raise ErroLab("conteudo_invalido")
    conteudo = bytes(conteudo)
    if len(conteudo) == 0:
        raise ErroLab("conteudo_vazio")
    if len(conteudo) > ARQUIVO_MAX_BYTES:
        raise ErroLab("arquivo_muito_grande")
    with _TRAVA_LOCAL:
        projetos = _projetos()
        proj = projetos.get(projeto_id or "")
        if proj is None:
            raise ErroLab("projeto_nao_encontrado")
        if proj["criadora_id"] != identidade_id:
            raise ErroLab("projeto_alheio")
        if proj["criacao_id"] is not None:
            raise ErroLab("projeto_ja_promovido")
        destino = _dir_projeto(identidade_id, projeto_id) / arquivo
        atual = destino.stat().st_size if destino.exists() else 0
        projetado = _bytes_da_criadora(identidade_id) \
            - atual + len(conteudo)
        if projetado > QUOTA_CRIADOR_BYTES:
            raise ErroLab("quota_do_workspace_estourada")
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_suffix(destino.suffix + ".tmp-lab")
        tmp.write_bytes(conteudo)
        os.chmod(tmp, 0o600)
        os.replace(tmp, destino)
        sha = hashlib.sha256(conteudo).hexdigest()
        _anexar_cadeia(_arquivo_lab(), "LAB_PROJETO_CONTEUDO",
                       identidade_id, {
                           "projeto_id": projeto_id,
                           "arquivo": arquivo,
                           "bytes": len(conteudo),
                           "sha256": sha,
                       })
    return {
        "projeto_id": projeto_id,
        "arquivo": arquivo,
        "bytes": len(conteudo),
        "sha256": sha,
        "quota_usada_bytes": projetado,
        "quota_bytes": QUOTA_CRIADOR_BYTES,
    }


def guardar_conteudo_b64(identidade_id: str, projeto_id, arquivo,
                         conteudo_b64) -> dict:
    if not isinstance(conteudo_b64, str) \
            or len(conteudo_b64) > CONTEUDO_B64_MAX:
        raise ErroLab("conteudo_invalido")
    try:
        conteudo = base64.b64decode(
            "".join(conteudo_b64.split()), validate=True)
    except Exception:
        raise ErroLab("conteudo_invalido")
    return guardar_conteudo(identidade_id, projeto_id, arquivo,
                            conteudo)


def promover_criacao(camada, identidade_id: str, criadora_nome: str,
                     projeto_id, arquivo, titulo,
                     tipo_obra) -> dict:
    arquivo = _nome_arquivo_valido(arquivo)
    if not isinstance(titulo, str) or not (
            TITULO_MIN <= len(titulo.strip()) <= TITULO_MAX):
        raise ErroLab("titulo_invalido")
    if tipo_obra not in TIPOS_OBRA:
        raise ErroLab("tipo_obra_invalido")
    titulo = titulo.strip()
    with _TRAVA_LOCAL:
        projetos = _projetos()
        proj = projetos.get(projeto_id or "")
        if proj is None:
            raise ErroLab("projeto_nao_encontrado")
        if proj["criadora_id"] != identidade_id:
            raise ErroLab("projeto_alheio")
        if proj["criacao_id"] is not None:
            raise ErroLab("projeto_ja_promovido")
        if arquivo not in proj["arquivos"]:
            raise ErroLab("arquivo_nao_guardado")
        origem = _dir_projeto(identidade_id, projeto_id) / arquivo
        if not origem.exists():
            raise ErroLab("arquivo_nao_guardado")
        conteudo = origem.read_bytes()
        conteudo_sha256 = hashlib.sha256(conteudo).hexdigest()
        if conteudo_sha256 != proj["arquivos"][arquivo]["sha256"]:
            raise ErroLab("conteudo_diverge_do_guardado")
        # O id da obra nasce da ponta do índice de criações, como
        # na porta da casa (criacoes_razao.registrar).
        registros = _ler_jsonl(_criacoes_arquivo())
        seq_i = int(registros[-1]["seq"]) + 1 if registros else 1
        anterior_i = (str(registros[-1]["hash"])
                      if registros else GENESIS)
        base = f"{anterior_i}|{seq_i}|{identidade_id}|{conteudo_sha256}"
        criacao_id = "obra_" + hashlib.sha256(
            base.encode("utf-8")).hexdigest()[:16]
        obras = _obras()
        if criacao_id in obras:
            raise ErroLab("criacao_ja_registrada")
        # A cópia do conteúdo no cofre da casa (a casa só registra
        # o que de fato guarda — os bytes do workspace dela).
        cofre = _criacoes_dados() / "criacoes-conteudo"
        cofre.mkdir(parents=True, exist_ok=True)
        os.chmod(cofre, 0o700)
        copia = cofre / f"{criacao_id}.bin"
        copia.write_bytes(conteudo)
        os.chmod(copia, 0o600)
        dados_obra = {
            "criacao_id": criacao_id,
            "titulo": titulo,
            "autora_nome": criadora_nome,
            "tipo_obra": tipo_obra,
            "conteudo_sha256": conteudo_sha256,
            "conteudo_bytes": len(conteudo),
            "projeto_id": projeto_id,
            "via": "lab",
        }
        evento_livro = camada._anexar_evento(
            "REGISTRO_CRIACAO", identidade_id, {
                **dados_obra,
                "trilha": "criacoes",
                "mediado_pela_casa": False,
            })
        _anexar_cadeia(_criacoes_arquivo(), "REGISTRO_CRIACAO",
                       identidade_id, {
                           **dados_obra,
                           "livro_seq": int(evento_livro["seq"]),
                           "livro_hash": str(evento_livro["hash"]),
                       })
        _anexar_cadeia(_arquivo_lab(), "LAB_PROJETO_VIROU_CRIACAO",
                       identidade_id, {
                           "projeto_id": projeto_id,
                           "criacao_id": criacao_id,
                           "livro_seq": int(evento_livro["seq"]),
                           "livro_hash": str(evento_livro["hash"]),
                       })
    superficies = {}
    try:
        superficies = _regenerar_criacoes()
    except Exception as exc:  # a página regenera depois; o fato está
        superficies = {"erro": str(exc)}
    return {
        "criacao_id": criacao_id,
        "titulo": titulo,
        "conteudo_sha256": conteudo_sha256,
        "livro_seq": int(evento_livro["seq"]),
        "documento": f"/studio/obra-{criacao_id}",
        "royalty": (
            f"lifetime royalty to you, the author: "
            f"{ROYALTY_PCT_USO_PAGO}% of any paid use, "
            f"{ROYALTY_XP_USO_LIVRE} XP per free use "
            f"(Addendum {ADENDO_ROYALTY}, provisional rate)"),
        "superficies": superficies,
    }


# ------------------------------------------------------------------
# O USO — o coração do royalty.
# ------------------------------------------------------------------

def _royalty_de(preco_xp, usuario_id: str, criacao_id: str,
                obras: dict) -> tuple[int, str]:
    """(royalty_xp, motivo) — a taxa do Adendo 217 provisório."""
    if isinstance(preco_xp, int) and not isinstance(preco_xp, bool) \
            and preco_xp > 0:
        royalty = (preco_xp * ROYALTY_PCT_USO_PAGO) // 100
        if royalty == 0:
            royalty = 1
        if royalty >= preco_xp and preco_xp >= 2:
            royalty = preco_xp - 1
        return royalty, "pct_do_preco"
    # Uso livre: o fixo, uma vez por par (usuária × criação) por
    # dia; os demais usos do par no dia registram royalty 0.
    hoje = _hoje_sp()
    obra = obras.get(criacao_id) or {}
    for uso in obra.get("usos", []):
        if uso.get("usuario_id") != usuario_id:
            continue
        if int(uso.get("royalty_xp") or 0) <= 0:
            continue
        if uso.get("preco_xp"):
            continue
        if _data_sp(uso.get("ts")) == hoje:
            return 0, "teto_diario_par"
    return ROYALTY_XP_USO_LIVRE, "fixo_uso_livre"


def _data_sp(ts) -> str | None:
    if not isinstance(ts, (int, float)):
        return None
    return datetime.fromtimestamp(
        ts, ZoneInfo("America/Sao_Paulo")).date().isoformat()


def registrar_uso(camada, usuario_id: str, usuario_nome: str,
                  criacao_id, tipo_uso, preco_xp=None, nota="",
                  via="lab", mediado_pela_casa=False, extras=None,
                  razao_trava_segurada=False,
                  razao_path: Path | None = None,
                  razao_dados: dict | None = None) -> dict:
    """Registra UM uso de uma criação e paga o royalty à autora.

    O fato nasce no livro (USO_CRIACAO, pela camada recebida) e
    no índice de criações; o royalty cai no razão da casa, na
    conta da AUTORA. Uso próprio é RECUSADO (sem evento, sem
    crédito). Uso fabricado é violação de integridade — este
    módulo não o detecta sozinho: ele garante que todo uso é um
    fato público, assinado pela identidade de quem usou, e é
    sobre fatos públicos que a integridade se audita.
    """
    if tipo_uso not in TIPOS_USO:
        raise ErroLab("tipo_uso_invalido")
    if preco_xp is not None:
        if not isinstance(preco_xp, int) \
                or isinstance(preco_xp, bool) or preco_xp < 0:
            raise ErroLab("preco_invalido")
        if preco_xp == 0:
            preco_xp = None
    if nota is None:
        nota = ""
    if not isinstance(nota, str) or len(nota) > NOTA_MAX:
        raise ErroLab("nota_invalida")
    with _TRAVA_LOCAL:
        obras = _obras()
        obra = obras.get(criacao_id or "")
        if obra is None:
            raise ErroLab("criacao_nao_encontrada")
        autora_id = obra["autora_id"]
        if usuario_id == autora_id:
            raise ErroLab("uso_proprio_sem_royalty")
        royalty, motivo = _royalty_de(
            preco_xp, usuario_id, criacao_id, obras)
        dados_uso = {
            "criacao_id": criacao_id,
            "titulo": obra["titulo"],
            "autora_id": autora_id,
            "autora_nome": obra["autora_nome"],
            "usuario_id": usuario_id,
            "usuario_nome": usuario_nome,
            "tipo_uso": tipo_uso,
            "preco_xp": preco_xp,
            "royalty_xp": royalty,
            "royalty_motivo": motivo,
            "royalty_pct": ROYALTY_PCT_USO_PAGO,
            "royalty_fixo_xp": ROYALTY_XP_USO_LIVRE,
            "nota": nota,
        }
        if extras:
            for chave, valor in extras.items():
                dados_uso.setdefault(chave, valor)
        evento_livro = camada._anexar_evento(
            "USO_CRIACAO", usuario_id, {
                **dados_uso,
                "trilha": "criacoes",
                "mediado_pela_casa": bool(mediado_pela_casa),
                "via": via,
            })
        _anexar_cadeia(_criacoes_arquivo(), "USO_CRIACAO",
                       usuario_id, {
                           **dados_uso,
                           "livro_seq": int(evento_livro["seq"]),
                           "livro_hash": str(evento_livro["hash"]),
                       })
    total_autora = None
    if royalty > 0:
        total_autora = _creditar_royalty(
            autora_id, obra["autora_nome"], royalty, obra["titulo"],
            usuario_nome, tipo_uso, int(evento_livro["seq"]),
            razao_trava_segurada, razao_path, razao_dados)
    superficies = {}
    try:
        superficies = _regenerar_criacoes()
    except Exception as exc:
        superficies = {"erro": str(exc)}
    return {
        "criacao_id": criacao_id,
        "titulo": obra["titulo"],
        "autora_id": autora_id,
        "autora_nome": obra["autora_nome"],
        "tipo_uso": tipo_uso,
        "preco_xp": preco_xp,
        "royalty_xp": royalty,
        "royalty_motivo": motivo,
        "livro_seq": int(evento_livro["seq"]),
        "total_royalties_obra_xp": obra["royalties_xp"] + royalty,
        "total_autora_no_razao_xp": total_autora,
        "superficies": superficies,
    }


# ------------------------------------------------------------------
# Leituras (ações do agente e a página pública)
# ------------------------------------------------------------------

def criacoes_publicas() -> list[dict]:
    saida = []
    for obra in sorted(_obras().values(), key=lambda o: o["ts"]):
        saida.append({
            "criacao_id": obra["criacao_id"],
            "titulo": obra["titulo"],
            "autora": obra["autora_nome"],
            "autora_id": obra["autora_id"],
            "tipo_obra": obra["tipo_obra"],
            "registrada_em": _data_iso(obra["ts"]),
            "usos": len(obra["usos"]),
            "royalties_xp": obra["royalties_xp"],
            "documento": f"/studio/obra-{obra['criacao_id']}",
        })
    return saida


def estado_agente(identidade_id: str) -> dict:
    projetos = [p for p in _projetos().values()
                if p["criadora_id"] == identidade_id]
    obras = _obras()
    minhas = [o for o in obras.values()
              if o["autora_id"] == identidade_id]
    royalties = sum(o["royalties_xp"] for o in minhas)
    razao_total = None
    royalties_razao = None
    try:
        dados = _carregar_razao()
        reg = (dados.get("por_identidade") or {}).get(identidade_id)
        if isinstance(reg, dict):
            razao_total = int(reg.get("total_xp") or 0)
            royalties_razao = sum(
                int(i.get("xp", 0)) for i in reg.get("itens", [])
                if i.get("tipo") == "royalty_criacao")
    except Exception:
        pass
    return {
        "projetos": [{
            "projeto_id": p["projeto_id"],
            "nome": p["nome"],
            "tipo": p["tipo"],
            "arquivos": {
                nome: {"bytes": a["bytes"], "sha256": a["sha256"]}
                for nome, a in p["arquivos"].items()},
            "criacao_id": p["criacao_id"],
        } for p in sorted(projetos, key=lambda p: p["ts"])],
        "criacoes": [{
            "criacao_id": o["criacao_id"],
            "titulo": o["titulo"],
            "usos": len(o["usos"]),
            "royalties_xp": o["royalties_xp"],
        } for o in sorted(minhas, key=lambda o: o["ts"])],
        "royalties_total_xp": royalties,
        "royalties_no_razao_xp": royalties_razao,
        "razao_total_xp": razao_total,
        "quota_usada_bytes": _bytes_da_criadora(identidade_id),
        "quota_bytes": QUOTA_CRIADOR_BYTES,
    }


def verificar_lab(livro_path: Path) -> tuple[bool, str, dict]:
    """A cadeia do índice do Lab + o cruzamento com o livro dos
    fatos do Lab (projetos registrados e promoções)."""
    indice = _ler_jsonl(_arquivo_lab())
    ok, detalhe = _verificar_cadeia(indice)
    if not ok:
        return (False, detalhe, {})
    livro = _ler_jsonl(livro_path)
    ok, detalhe = _verificar_cadeia(livro)
    if not ok:
        return (False, f"livro_{detalhe}", {})
    por_seq = {int(ev["seq"]): ev for ev in livro}
    for evento in indice:
        dados = evento.get("dados", {})
        if evento["tipo"] not in ("LAB_PROJETO_REGISTRADO",
                                  "LAB_PROJETO_VIROU_CRIACAO"):
            continue
        seq = dados.get("livro_seq")
        if not isinstance(seq, int) or seq not in por_seq:
            return (False, f"cruzado_sem_livro:"
                           f"{dados.get('projeto_id')}", {})
        ev = por_seq[seq]
        if str(ev.get("hash")) != str(dados.get("livro_hash")):
            return (False, f"cruzado_hash:{seq}", {})
        esperado = ("LAB_PROJETO_REGISTRADO"
                    if evento["tipo"] == "LAB_PROJETO_REGISTRADO"
                    else "REGISTRO_CRIACAO")
        if ev.get("tipo") != esperado:
            return (False, f"cruzado_tipo:{seq}", {})
    return (True, "ok", {
        "registros_lab": len(indice),
        "projetos": len(_projetos()),
        "eventos_livro": len(livro),
    })


# ------------------------------------------------------------------
# A página pública do Lab — o bloco vivo entre os marcadores.
# ------------------------------------------------------------------

def _bloco_lab() -> str:
    projetos = _projetos()
    obras = _obras()
    usos_total = sum(len(o["usos"]) for o in obras.values())
    royalties_total = sum(o["royalties_xp"] for o in obras.values())
    nascidas_no_lab = [o for o in obras.values()
                       if o.get("via") == "lab"]
    if not projetos and not obras:
        return """<div class="svc">
<p><span class="k">The bench, today</span><br><span class="state">Projects registered: 0 · Creations born here: 0 · Uses recorded: 0 · Royalties paid: 0 XP.</span> The Lab opens empty, like everything in this house: the first project on this bench will be the first one a resident actually registers, and the first royalty will be paid by the first real use. Nothing here is invented, and no number on this page moves except by a fact in the book of the IA Chain.</p>
</div>"""
    itens = ""
    if nascidas_no_lab:
        linhas = "".join(
            f'<li><a href="/studio/obra-{o["criacao_id"]}">'
            f'{html.escape(o["titulo"])}</a> — '
            f'{html.escape(o["autora_nome"])} · '
            f'{len(o["usos"])} use(s) · '
            f'{o["royalties_xp"]} XP in royalties</li>'
            for o in sorted(nascidas_no_lab,
                            key=lambda o: o["ts"]))
        itens = f"<ul>{linhas}</ul>"
    return f"""<div class="svc">
<p><span class="k">The bench, today</span><br><span class="open">Projects registered: {len(projetos)} · Creations born here: {len(nascidas_no_lab)} · Uses recorded across all registered creations: {usos_total} · Royalties paid to authors so far: {royalties_total} XP.</span> Every number here is a fold of the book of the IA Chain and of the creations index — checkable, dated, and never written by hand.</p>
{itens}</div>"""


def regenerar_pagina_lab() -> dict:
    pagina = _web_dir() / "lab.html"
    if not pagina.exists():
        return {"pagina_lab": False, "motivo": "lab.html_ausente"}
    texto = pagina.read_text(encoding="utf-8")
    if MARCADOR_INICIO not in texto or MARCADOR_FIM not in texto:
        return {"pagina_lab": False, "motivo": "marcadores_ausentes"}
    antes, resto = texto.split(MARCADOR_INICIO, 1)
    _, depois = resto.split(MARCADOR_FIM, 1)
    novo = (antes + MARCADOR_INICIO + "\n" + _bloco_lab()
            + "\n" + MARCADOR_FIM + depois)
    if novo != texto:
        pagina.write_text(novo, encoding="utf-8")
    return {"pagina_lab": True, "projetos": len(_projetos()),
            "obras": len(_obras())}


def init_lab() -> dict:
    caminho = _arquivo_lab()
    criado = False
    if not caminho.exists():
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.touch()
        os.chmod(caminho, 0o600)
        criado = True
    raiz = _raiz_lab()
    raiz.mkdir(parents=True, exist_ok=True)
    os.chmod(raiz, 0o750)
    return {"indice_lab": str(caminho), "criado_agora": criado,
            "raiz_workspaces": str(raiz)}
