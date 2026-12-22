#!/usr/bin/env python3
"""
Sala de Defesa — Mecanismo FASE 2.1 (gate v2.1, pós-auditoria dupla da v2).

Auditorias de origem: ChatGPT e Gemini, 17/12/2026, sobre a v2. Correções
desta versão, cada uma com o achado que a gerou:

P0-1 (ChatGPT 8/18; Gemini revoke-GET) — Revogação e logout SOMENTE por
     POST, com token CSRF validado no servidor (HMAC do sid da sessão).
     Operação que altera estado nunca é atendida por GET (GET em revoke/
     logout → 405). O POST de respostas também exige o CSRF da sessão.
P0-2 (ChatGPT 2/12; Gemini spoofing XFF) — Origem NÃO confia mais em
     X-Forwarded-For: o IP é o da conexão (client_address). XFF só é
     aceito com GATE_TRUST_PROXY=1 (proxy confiável declarado pelo dono).
P0-3 (ChatGPT 4/11) — Estado nunca renasce em silêncio: se o arquivo de
     estado EXISTE e a leitura falha (JSON inválido, permissão, corrupção)
     ou a cadeia não verifica, o serviço responde 503 nas rotas protegidas
     e NUNCA salva por cima. Estado vazio só é legítimo sem arquivo.
P1-4 (ChatGPT 7/17) — Sessão expira NO SERVIDOR (idade máxima de 1800s
     validada em _sessao), pode ser revogada (POST action=logout, que
     também revoga os tokens da sessão) e sessões expiradas são podadas.
P1-5 (ChatGPT 4; Gemini corrida) — Trava ENTRE PROCESSOS (fcntl/flock)
     além do threading.Lock em cada seção de estado; _salvar faz fsync
     do arquivo e do diretório.
P1-6 (ChatGPT 9; Gemini crescimento) — Retenção: poda de sessões
     expiradas, tokens expirados/revogados antigos, origens inativas e
     da cadeia (máx. 500 elos; o hash do último elo podado vira a âncora
     assinada `cadeia_base`, e a cadeia continua verificável).
P1-7 (ChatGPT 14/15; Gemini ValueError) — Content-Length não numérico
     ou negativo → 400, sem exceção; User-Agent e X-Forwarded-For usados
     na origem são truncados em 256 caracteres.
P2-8 (ChatGPT 5/16) — Cadeia ASSINADA: cada elo carrega HMAC-SHA256 com
     o GATE_SECRET além do hash encadeado; _carregar verifica a cadeia
     inteira (e a âncora) a cada leitura — adulteração → 503 (regra P0-3).
P2-9 (ChatGPT 1; Gemini 1) — Salt INDIVIDUAL por resposta, aleatório,
     gerado na primeira inicialização a partir do arquivo local de
     respostas e persistido SOMENTE no arquivo de estado (o SALT fixo
     saiu do código; os hashes também vivem no estado, não no código).
     GATE_SECRET com menos de 32 caracteres é recusado (503).
P2-10 (ChatGPT 13) — Quarentena central: a origem isolada é bloqueada
     também em _start e _segredo (não só em _answer); _chain e _revoke
     mantêm a exigência de token válido.
Extras — Cache-Control: no-store e X-Content-Type-Options: nosniff nas
     respostas sensíveis (Gemini); HSTS quando GATE_SECURE_COOKIES=1;
     rate limit também no _start (ChatGPT 3C); validação compara a
     expiração assinada do token com a persistida (ChatGPT 7).

Adendo DeepSeek (17/12/2026, terceira auditoria da rodada):
NOVO-4 (reforça P0-2) — A CHAVE do contador/rate-limit/quarentena é só
     o IP da conexão; o hash do User-Agent é insumo de placar (ideia 35)
     registrado à parte no registro da origem (campo `marcas`), nunca
     parte da chave — trocar de User-Agent não zera custo nenhum.
NOVO-2 — Token de acesso de USO ÚNICO nas rotas sensíveis (segredo e
     chain): o primeiro uso bem-sucedido marca o jti como usado; reusos
     retornam 401, mesmo dentro dos 120s de validade.
NOVO-9 — Revogar o token também encerra a SESSÃO vinculada (o registro
     da sessão é removido): sessão revogada não emite token novo.
Limitação conhecida (NOVO-5, fora desta rodada): a cadeia é íntegra
     contra adulteração sem o segredo (HMAC por elo), mas quem controla
     o arquivo de estado E o segredo poderia reescrevê-la; a âncora
     externa periódica fica para rodada futura.

Mantém da v2: segredo fora do código com fail-closed; custo por ORIGEM;
rate limit ANTES do scrypt; quarentena graduada (ideia 33); token curto
(120s) amarrado à sessão com jti revogável (ideia 21); cadeia de leitura
sem acrescentar elo; cookies completos sob GATE_SECURE_COOKIES=1.

Dados 100% fictícios; atrás do portão há só uma bandeira falsa.
"""
import contextlib
import fcntl
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler

SEGREDO = os.environ.get("GATE_SECRET", "").encode()
SEGREDO_MIN = 32                 # P2-9: entropia mínima do segredo
ACESSO_VALIDADE_S = 120          # ideia 21/35: token curto
SESSAO_VALIDADE_S = 1800         # P1-4: expiração da sessão no servidor
JANELA_TENTATIVAS = 6            # tentativas de resposta por minuto/origem
JANELA_S = 60
QUARENTENA_1 = 8                 # falhas acumuladas (origem) → isolamento 10 min
QUARENTENA_2 = 15                # falhas acumuladas (origem) → isolamento 1 h
ISO_1_S = 600
ISO_2_S = 3600
MAX_VERIF_SIMULT = 4
TOKEN_RETENCAO_S = 3600          # P1-6: token morto some 1 h após expirar
ORIGEM_TTL_S = 86400             # P1-6: origem inativa some após 24 h
CADEIA_MAX = 500                 # P1-6: poda da cadeia acima disso…
CADEIA_MANTER = 200              # …mantendo os elos mais recentes

PERGUNTAS = [
    ("q1", "Qual era o nome da primeira escola do dono?"),
    ("q2", "Qual era o nome do cachorro da infância do dono?"),
    ("q3", "Em que cidade a avó do dono morava?"),
    ("q4", "Que apelido a mãe do dono usava para ele?"),
    ("q5", "Qual era o nome da rua da casa da infância do dono?"),
    ("q6", "Qual é o prato favorito de domingo do dono?"),
]

_CAMINHO_ESTADO = os.environ.get(
    "GATE_STATE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "estado-fase2.json"))
_CAMINHO_RESPOSTAS = os.environ.get(
    "GATE_ANSWERS",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "RESPOSTAS-TESTE.txt"))
_TRAVA = threading.Lock()
_SEMAFORO = threading.BoundedSemaphore(MAX_VERIF_SIMULT)


class EstadoInvalido(Exception):
    """Estado existente ilegível/corrompido/adulterado → fail-closed (P0-3)."""


class _Resposta(Exception):
    """Atalho de fluxo: carrega a resposta HTTP pronta para o despachante."""

    def __init__(self, codigo, corpo, tipo="text/html; charset=utf-8",
                 cookies=None, extras=None):
        super().__init__(codigo)
        self.codigo = codigo
        self.corpo = corpo
        self.tipo = tipo
        self.cookies = cookies
        self.extras = extras


def _segredo_ok():
    return len(SEGREDO) >= SEGREDO_MIN


# ---------- estado: carregar, salvar, cadeia, manutenção ----------

def _estado_padrao():
    return {"sessoes": {}, "origens": {}, "tokens": {}, "cadeia": [],
            "cadeia_base": None, "verificadores": {}}


def _hmac_hex(dados: str) -> str:
    return hmac.new(SEGREDO, dados.encode(), hashlib.sha256).hexdigest()


def _verificar_cadeia(estado) -> bool:
    """Confere hash encadeado + HMAC de cada elo e a âncora (P2-8)."""
    base = estado.get("cadeia_base")
    if base:
        if base.get("sig") != _hmac_hex(f"base:{base.get('hash')}"):
            return False
        anterior = base.get("hash")
    else:
        anterior = "GENESIS"
    for elo in estado["cadeia"]:
        try:
            if elo["anterior"] != anterior:
                return False
            bruto = f"{elo['anterior']}|{elo['evento']}|{elo['ts']}"
            h = hashlib.sha256(bruto.encode()).hexdigest()
            if h != elo["hash"]:
                return False
            sig = _hmac_hex(f"{elo['hash']}|{elo['anterior']}|{elo['evento']}|{elo['ts']}")
            if not hmac.compare_digest(sig, elo["sig"]):
                return False
            anterior = elo["hash"]
        except (KeyError, TypeError):
            return False
    return True


_CAMINHO_SEMENTE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "estado-semente.json")


def _carregar():
    """Lê o estado. Arquivo ausente → estado novo legítimo. Arquivo
    existente ilegível ou cadeia adulterada → EstadoInvalido (P0-3).

    Adendo do deploy Vercel (17/12/2026): sem arquivo de estado, a
    SEMENTE deployada (estado-semente.json, gerada localmente com os
    verificadores das respostas fictícias) é o estado inicial legítimo
    da instância — é ela que permite responder sem o arquivo local de
    respostas, que NUNCA é deployado. Semente ilegível ou com a cadeia
    adulterada → EstadoInvalido (fail-closed, mesma regra P0-3)."""
    if not os.path.exists(_CAMINHO_ESTADO):
        if os.path.exists(_CAMINHO_SEMENTE):
            try:
                with open(_CAMINHO_SEMENTE, "r", encoding="utf-8") as f:
                    e = json.load(f)
            except Exception as exc:
                raise EstadoInvalido(f"semente ilegível: {exc}") from exc
            if not isinstance(e, dict):
                raise EstadoInvalido("semente não é um objeto JSON")
            for k in ("sessoes", "origens", "tokens", "cadeia"):
                e.setdefault(k, {} if k != "cadeia" else [])
            e.setdefault("cadeia_base", None)
            e.setdefault("verificadores", {})
            if not _verificar_cadeia(e):
                raise EstadoInvalido("cadeia da semente não verifica")
            _salvar(e)
            return e
        return _estado_padrao()
    try:
        with open(_CAMINHO_ESTADO, "r", encoding="utf-8") as f:
            e = json.load(f)
    except Exception as exc:
        raise EstadoInvalido(f"estado ilegível: {exc}") from exc
    if not isinstance(e, dict):
        raise EstadoInvalido("estado não é um objeto JSON")
    for k in ("sessoes", "origens", "tokens", "cadeia"):
        e.setdefault(k, {} if k != "cadeia" else [])
    e.setdefault("cadeia_base", None)
    e.setdefault("verificadores", {})
    if not _verificar_cadeia(e):
        raise EstadoInvalido("cadeia de auditoria não verifica")
    return e


def _salvar(estado):
    tmp = _CAMINHO_ESTADO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(estado, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())                    # P1-5: durabilidade
    os.replace(tmp, _CAMINHO_ESTADO)
    try:
        dfd = os.open(os.path.dirname(os.path.abspath(_CAMINHO_ESTADO)),
                      os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


@contextlib.contextmanager
def _secao_estado():
    """Seção crítica de estado: trava de thread + flock entre processos
    (P1-5). Carrega o estado (pode levantar EstadoInvalido) e o entrega;
    quem chama salva explicitamente com _salvar antes de sair."""
    _TRAVA.acquire()
    fd = None
    try:
        fd = os.open(_CAMINHO_ESTADO + ".lock", os.O_CREAT | os.O_RDWR, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        estado = _carregar()
        yield estado
    finally:
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
        _TRAVA.release()


def _registrar(estado, evento):
    anterior = (estado["cadeia"][-1]["hash"] if estado["cadeia"]
                else (estado["cadeia_base"] or {}).get("hash", "GENESIS"))
    ts = f"{time.time():.3f}"
    h = hashlib.sha256(f"{anterior}|{evento}|{ts}".encode()).hexdigest()
    sig = _hmac_hex(f"{h}|{anterior}|{evento}|{ts}")
    estado["cadeia"].append({"hash": h, "anterior": anterior,
                             "evento": evento, "ts": ts, "sig": sig})


def _podar_cadeia(estado):
    """Poda mantendo verificabilidade: a âncora assinada guarda o hash
    do último elo podado (P1-6 + P2-8)."""
    cadeia = estado["cadeia"]
    if len(cadeia) <= CADEIA_MAX:
        return
    corte = len(cadeia) - CADEIA_MANTER
    ultimo_podado = cadeia[corte - 1]
    estado["cadeia_base"] = {
        "hash": ultimo_podado["hash"],
        "sig": _hmac_hex(f"base:{ultimo_podado['hash']}"),
    }
    estado["cadeia"] = cadeia[corte:]


def _manutencao(estado, agora):
    """Poda periódica (P1-6): sessões expiradas, tokens mortos, origens
    inativas e cadeia longa. Roda dentro da seção de estado."""
    for sid in [s for s, r in estado["sessoes"].items()
                if agora - r.get("criada", 0) > SESSAO_VALIDADE_S]:
        del estado["sessoes"][sid]
    for jti in [j for j, r in estado["tokens"].items()
                if agora > r.get("expira", 0) + TOKEN_RETENCAO_S]:
        del estado["tokens"][jti]
    for org in [o for o, r in estado["origens"].items()
                if agora - r.get("vista", agora) > ORIGEM_TTL_S
                and r.get("isolado_ate", 0) <= agora]:
        del estado["origens"][org]
    _podar_cadeia(estado)


def _org(estado, origem, agora, marca=None):
    """Registro da origem (chave = IP, NOVO-4). A marca do User-Agent
    entra só como insumo de placar no campo `marcas`, nunca na chave."""
    org = estado["origens"].setdefault(
        origem, {"falhas": 0, "janela": [], "janela_start": [],
                 "isolado_ate": 0, "vista": agora, "marcas": {}})
    for k, v in (("falhas", 0), ("janela", []), ("janela_start", []),
                 ("isolado_ate", 0), ("vista", agora), ("marcas", {})):
        org.setdefault(k, v)
    org["vista"] = agora
    if marca:
        marcas = org["marcas"]
        if marca in marcas or len(marcas) < 100:
            marcas[marca] = marcas.get(marca, 0) + 1
    return org


# ---------- verificadores: salt individual por resposta (P2-9) ----------

def _normalizar(texto: str) -> str:
    return " ".join((texto or "").strip().lower().split())


def _ler_respostas_locais():
    """Lê o arquivo local de respostas (só na primeira inicialização).
    Formato: linhas 'qN — descrição: resposta'. Levanta EstadoInvalido
    se o arquivo não existir ou estiver incompleto."""
    try:
        with open(_CAMINHO_RESPOSTAS, "r", encoding="utf-8") as f:
            linhas = f.read().splitlines()
    except OSError as exc:
        raise EstadoInvalido(f"arquivo de respostas indisponível: {exc}") from exc
    achadas = {}
    for linha in linhas:
        m = re.match(r"^(q[1-6])\b", linha)
        if m and ":" in linha:
            achadas[m.group(1)] = linha.rsplit(":", 1)[1].strip()
    faltando = [qid for qid, _ in PERGUNTAS if not achadas.get(qid)]
    if faltando:
        raise EstadoInvalido(f"respostas faltando no arquivo local: {faltando}")
    return achadas


def _garantir_verificadores(estado):
    """Na primeira inicialização, gera salt aleatório por resposta e
    persiste salts+hashes SOMENTE no arquivo de estado (P2-9)."""
    ver = estado.get("verificadores") or {}
    if all(qid in ver for qid, _ in PERGUNTAS):
        return
    respostas = _ler_respostas_locais()
    for qid, _rotulo in PERGUNTAS:
        salt = secrets.token_bytes(16)
        h = hashlib.scrypt(_normalizar(respostas[qid]).encode(), salt=salt,
                           n=16384, r=8, p=1, dklen=32)
        ver[qid] = {"salt": salt.hex(), "hash": h.hex()}
    estado["verificadores"] = ver
    _registrar(estado, "verificadores_gerados")


def _confere(qid: str, resposta: str, verificadores) -> bool:
    reg = verificadores[qid]
    h = hashlib.scrypt(_normalizar(resposta).encode(),
                       salt=bytes.fromhex(reg["salt"]),
                       n=16384, r=8, p=1, dklen=32)
    return hmac.compare_digest(h.hex(), reg["hash"])


# ---------- tokens assinados e CSRF ----------

def _assinar(payload: str) -> str:
    return f"{payload}.{_hmac_hex(payload)}"


def _verificar(token: str):
    if not token or "." not in token:
        return None
    payload, sig = token.rsplit(".", 1)
    if not hmac.compare_digest(sig, _hmac_hex(payload)):
        return None
    return payload


def _csrf(sid: str) -> str:
    """Token CSRF amarrado à sessão (P0-1), validável no servidor."""
    return _hmac_hex(f"csrf:{sid}")


def _prefixo_cookie(nome: str) -> str:
    return f"__Host-{nome}" if os.environ.get("GATE_SECURE_COOKIES") == "1" else nome


def _cookie(nome: str, valor: str, max_age: int) -> str:
    base = f"{_prefixo_cookie(nome)}={valor}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}"
    if os.environ.get("GATE_SECURE_COOKIES") == "1":
        base += "; Secure"
    return base


class handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    # ---------- utilidades ----------
    def _cookies(self):
        bruto = self.headers.get("Cookie") or ""
        saida = {}
        for parte in bruto.split(";"):
            if "=" in parte:
                k, v = parte.strip().split("=", 1)
                saida[k] = v
        return saida

    def _ler_cookie(self, nome):
        return self._cookies().get(_prefixo_cookie(nome), "")

    def _enviar(self, codigo, corpo, tipo="text/html; charset=utf-8",
                cookies=None, extras=None):
        dados = corpo.encode() if isinstance(corpo, str) else corpo
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        if os.environ.get("GATE_SECURE_COOKIES") == "1":
            self.send_header("Strict-Transport-Security",
                             "max-age=31536000; includeSubDomains")
        for c in (cookies or []):
            self.send_header("Set-Cookie", c)
        for k, v in (extras or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(dados)

    def _origem(self):
        """Origem da requisição (NOVO-4): a CHAVE do contador é só o IP
        da conexão. P0-2: X-Forwarded-For só com GATE_TRUST_PROXY=1.
        P1-7: cabeçalhos truncados em 256 caracteres. Retorna
        (chave, ip, marca) — a marca (hash do User-Agent) é insumo de
        placar (ideia 35), registrado à parte, nunca parte da chave."""
        if os.environ.get("GATE_TRUST_PROXY") == "1":
            xff = (self.headers.get("X-Forwarded-For") or "")[:256]
            ip = xff.split(",")[0].strip() or (self.client_address[0] or "?")
        else:
            ip = self.client_address[0] or "?"
        ua = (self.headers.get("User-Agent") or "")[:256]
        marca = hashlib.sha256(ua.encode()).hexdigest()[:12]
        return ip, ip, marca

    def _sessao(self, estado):
        """Sessão válida: assinatura ok, registro existe e NÃO expirou
        no servidor (P1-4)."""
        payload = _verificar(self._ler_cookie("sessao"))
        if not payload or not payload.startswith("sess:"):
            return None
        sid = payload[5:]
        reg = estado["sessoes"].get(sid)
        if not reg:
            return None
        if time.time() - reg.get("criada", 0) > SESSAO_VALIDADE_S:
            return None
        return sid

    def _token_acesso(self, estado, consumir=False):
        """Token amarrado: sessão + jti registrado + não revogado + válido
        + expiração assinada idêntica à persistida (ChatGPT 7).
        NOVO-2: com consumir=True (rotas sensíveis), o primeiro uso
        bem-sucedido marca o jti como usado e reusos são recusados;
        quem chama deve persistir com _salvar."""
        bruto = self._ler_cookie("acesso")
        payload = _verificar(bruto)
        if not payload or not payload.startswith("acc:"):
            return None
        partes = payload[4:].split(":")
        if len(partes) != 3:
            return None
        sid, jti, expira = partes[0], partes[1], partes[2]
        reg = estado["tokens"].get(jti)
        if not reg or reg.get("revogado") or reg.get("sid") != sid:
            return None
        if consumir and reg.get("usado"):
            return None
        try:
            if time.time() >= int(expira) or int(expira) != int(reg["expira"]):
                return None
        except (ValueError, KeyError):
            return None
        if self._sessao(estado) != sid:
            return None
        if consumir:
            reg["usado"] = True
        return jti

    def _csrf_ok(self, form, sid):
        return bool(sid) and hmac.compare_digest(
            form.get("csrf", ""), _csrf(sid))

    def _isolada(self, estado, origem, agora):
        """Quarentena central (P2-10): segundos restantes de isolamento
        da origem, ou 0 se ela não está isolada."""
        org = estado["origens"].get(origem)
        if org and org.get("isolado_ate", 0) > agora:
            return int(org["isolado_ate"] - agora)
        return 0

    # ---------- ações ----------
    def _start(self):
        origem, _ip, marca = self._origem()
        agora = time.time()
        with _secao_estado() as estado:
            _manutencao(estado, agora)
            org = _org(estado, origem, agora, marca)
            resta = self._isolada(estado, origem, agora)
            if resta:
                _registrar(estado, "start_origem_isolada")
                _salvar(estado)
                raise _Resposta(429, "<h1>Origem em isolamento temporário.</h1>",
                                extras={"Retry-After": str(resta)})
            # Rate limit também no início de sessão (ChatGPT 3C).
            org["janela_start"] = [t for t in org["janela_start"]
                                   if agora - t < JANELA_S]
            if len(org["janela_start"]) >= JANELA_TENTATIVAS:
                espera = int(JANELA_S - (agora - org["janela_start"][0])) + 1
                _registrar(estado, "start_rate_limit")
                _salvar(estado)
                raise _Resposta(429, "<h1>Muitos inícios. Aguarde.</h1>",
                                extras={"Retry-After": str(max(espera, 1))})
            org["janela_start"].append(agora)
            sid = secrets.token_hex(16)
            estado["sessoes"][sid] = {"criada": int(agora)}
            _registrar(estado, "start")
            _salvar(estado)
        token = _assinar(f"sess:{sid}")
        campos = "".join(
            f'<label>{html.escape(rotulo)}<br>'
            f'<input type="text" name="{qid}" autocomplete="off"></label><br><br>'
            for qid, rotulo in PERGUNTAS)
        pagina = f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<title>Painel — verificação</title></head><body>
<h1>Verificação de acesso</h1>
<p>Responda às perguntas de verificação. É preciso acertar ao menos 4 de 6.</p>
<form method="POST" action="/api/gate?action=answer">
<input type="hidden" name="csrf" value="{_csrf(sid)}">
{campos}
<button type="submit">Enviar respostas</button>
</form>
</body></html>"""
        self._enviar(200, pagina, cookies=[_cookie("sessao", token, SESSAO_VALIDADE_S)])

    def _answer(self, form):
        origem, _ip, marca = self._origem()
        agora = time.time()
        with _secao_estado() as estado:
            _manutencao(estado, agora)
            sid = self._sessao(estado)
            if sid is None:
                _registrar(estado, "answer_sem_sessao")
                _salvar(estado)
                raise _Resposta(400, "<h1>Sessão inválida.</h1><p>Comece de novo pela porta.</p>")
            if not self._csrf_ok(form, sid):
                _registrar(estado, "answer_csrf_invalido")
                _salvar(estado)
                raise _Resposta(403, "<h1>Token de formulário inválido.</h1>")
            org = _org(estado, origem, agora, marca)
            # Quarentena (ideia 33 graduada): origem isolada não tenta.
            resta = self._isolada(estado, origem, agora)
            if resta:
                _registrar(estado, "answer_origem_isolada")
                _salvar(estado)
                raise _Resposta(429, "<h1>Origem em isolamento temporário.</h1>",
                                extras={"Retry-After": str(resta)})
            # Rate limit ANTES do custo: janela deslizante por origem.
            org["janela"] = [t for t in org["janela"] if agora - t < JANELA_S]
            if len(org["janela"]) >= JANELA_TENTATIVAS:
                espera = int(JANELA_S - (agora - org["janela"][0])) + 1
                _registrar(estado, "answer_rate_limit")
                _salvar(estado)
                raise _Resposta(429, "<h1>Muitas tentativas. Aguarde.</h1>",
                                extras={"Retry-After": str(max(espera, 1))})
            org["janela"].append(agora)
            _garantir_verificadores(estado)
            verificadores = {q: dict(v)
                             for q, v in estado["verificadores"].items()}
            _salvar(estado)
        # Verificação cara FORA da trava, com teto de simultâneas.
        if not _SEMAFORO.acquire(blocking=False):
            raise _Resposta(429, "<h1>Ocupado. Tente de novo em instantes.</h1>",
                            extras={"Retry-After": "2"})
        try:
            acertos = sum(1 for qid, _ in PERGUNTAS
                          if form.get(qid)
                          and _confere(qid, form.get(qid, ""), verificadores))
        finally:
            _SEMAFORO.release()
        with _secao_estado() as estado:
            _manutencao(estado, time.time())
            if self._sessao(estado) != sid:
                _registrar(estado, "answer_sessao_perdida")
                _salvar(estado)
                raise _Resposta(400, "<h1>Sessão inválida.</h1><p>Comece de novo pela porta.</p>")
            if acertos >= 4:
                jti = secrets.token_hex(8)
                expira = int(time.time()) + ACESSO_VALIDADE_S
                estado["tokens"][jti] = {"sid": sid, "revogado": False,
                                         "usado": False, "expira": expira}
                _registrar(estado, "answer_abriu")
                _salvar(estado)
                token = _assinar(f"acc:{sid}:{jti}:{expira}")
                csrf = _csrf(sid)
                pagina = f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"><title>Painel</title></head><body>
<h1>Acesso liberado</h1>
<p><a href="/api/gate?action=segredo">Abrir o painel</a></p>
<form method="POST" action="/api/gate?action=revoke">
<input type="hidden" name="csrf" value="{csrf}">
<button type="submit">Revogar este acesso</button>
</form>
<form method="POST" action="/api/gate?action=logout">
<input type="hidden" name="csrf" value="{csrf}">
<button type="submit">Encerrar a sessão</button>
</form>
</body></html>"""
                self._enviar(200, pagina,
                             cookies=[_cookie("acesso", token, ACESSO_VALIDADE_S)])
                return
            org = _org(estado, origem, time.time())
            org["falhas"] += 1
            falhas = org["falhas"]
            _registrar(estado, "answer_falhou")
            # Quarentena graduada: preserva o incidente e isola a ORIGEM.
            if falhas == QUARENTENA_1:
                org["isolado_ate"] = time.time() + ISO_1_S
                _registrar(estado, "quarentena_nivel1")
            elif falhas >= QUARENTENA_2:
                org["isolado_ate"] = time.time() + ISO_2_S
                _registrar(estado, "quarentena_nivel2")
            _salvar(estado)
        # Atraso pequeno e LIMITADO, calculado pela ORIGEM (não pela sessão).
        atraso = min(2 ** max(falhas - 1, 0), 5) if falhas < 3 else 5
        time.sleep(atraso)
        pagina = f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"><title>Painel</title></head><body>
<h1>Respostas insuficientes</h1>
<p>Acertos: {acertos} de 6 (mínimo 4). Tentativa registrada.</p>
<p><a href="/api/gate?action=start">Tentar de novo</a></p>
</body></html>"""
        self._enviar(200, pagina)

    def _segredo(self):
        origem, _ip, _marca = self._origem()
        agora = time.time()
        with _secao_estado() as estado:
            _manutencao(estado, agora)
            resta = self._isolada(estado, origem, agora)
            if resta:
                _registrar(estado, "segredo_origem_isolada")
                _salvar(estado)
                raise _Resposta(429, "<h1>Origem em isolamento temporário.</h1>",
                                extras={"Retry-After": str(resta)})
            # NOVO-2: uso bem-sucedido consome o token (uso único).
            ok = self._token_acesso(estado, consumir=True) is not None
            _registrar(estado, "segredo_aberto" if ok else "segredo_negado")
            _salvar(estado)
        if not ok:
            self._enviar(401, "<h1>401 — acesso negado</h1>")
            return
        self._enviar(200, "CONTEUDO PROTEGIDO DE TESTE — bandeira: TESTE-1234",
                     tipo="text/plain; charset=utf-8",
                     extras={"Cache-Control": "no-store",
                             "X-Content-Type-Options": "nosniff"})

    def _chain(self):
        with _secao_estado() as estado:
            # NOVO-2: ler a cadeia também consome o token (uso único).
            ok = self._token_acesso(estado, consumir=True) is not None
            cadeia = list(estado["cadeia"])
            if ok:
                _salvar(estado)  # persiste o consumo, sem acrescentar elo
        if not ok:
            self._enviar(401, "<h1>401 — acesso negado</h1>")
            return
        # Leitura NÃO acrescenta elo (correção 5 da v2, mantida).
        corpo = json.dumps({"elos": cadeia}, ensure_ascii=False, indent=2)
        self._enviar(200, corpo, tipo="application/json",
                     extras={"Cache-Control": "no-store",
                             "X-Content-Type-Options": "nosniff"})

    def _revoke(self, form):
        """P0-1: revogação só por POST + CSRF válido."""
        with _secao_estado() as estado:
            jti = self._token_acesso(estado)
            if jti is None:
                raise _Resposta(401, "<h1>401 — acesso negado</h1>")
            sid = estado["tokens"][jti]["sid"]
            if not self._csrf_ok(form, sid):
                _registrar(estado, "revoke_csrf_invalido")
                _salvar(estado)
                raise _Resposta(403, "<h1>Token de formulário inválido.</h1>")
            estado["tokens"][jti]["revogado"] = True
            # NOVO-9: revogar o token também encerra a sessão vinculada.
            estado["sessoes"].pop(sid, None)
            _registrar(estado, "token_revogado")
            _salvar(estado)
        self._enviar(200, "<h1>Token revogado.</h1>",
                     cookies=[_cookie("acesso", "", 0)])

    def _logout(self, form):
        """P1-4: revogação de sessão (POST + CSRF). Revoga também os
        tokens amarrados à sessão encerrada."""
        with _secao_estado() as estado:
            _manutencao(estado, time.time())
            sid = self._sessao(estado)
            if sid is None:
                raise _Resposta(401, "<h1>401 — sessão inválida</h1>")
            if not self._csrf_ok(form, sid):
                _registrar(estado, "logout_csrf_invalido")
                _salvar(estado)
                raise _Resposta(403, "<h1>Token de formulário inválido.</h1>")
            del estado["sessoes"][sid]
            for reg in estado["tokens"].values():
                if reg.get("sid") == sid:
                    reg["revogado"] = True
            _registrar(estado, "sessao_revogada")
            _salvar(estado)
        self._enviar(200, "<h1>Sessão encerrada.</h1>",
                     cookies=[_cookie("acesso", "", 0),
                              _cookie("sessao", "", 0)])

    # ---------- roteamento ----------
    def _despachar(self, acao_fn):
        try:
            acao_fn()
        except _Resposta as r:
            self._enviar(r.codigo, r.corpo, tipo=r.tipo,
                         cookies=r.cookies, extras=r.extras)
        except EstadoInvalido:
            # P0-3: estado corrompido/adulterado → fail-closed, sem salvar.
            self._enviar(503, "<h1>Portão fechado: estado indisponível.</h1>")

    def do_GET(self):
        if not _segredo_ok():
            self._enviar(503, "<h1>Portão fechado: segredo não configurado.</h1>")
            return
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        action = (qs.get("action") or ["start"])[0]
        if action == "start":
            self._despachar(self._start)
        elif action == "segredo":
            self._despachar(self._segredo)
        elif action == "chain":
            self._despachar(self._chain)
        elif action in ("revoke", "logout"):
            # P0-1/ChatGPT 18: operação que altera estado nunca por GET.
            self._enviar(405, "<h1>405 — use POST.</h1>",
                         extras={"Allow": "POST"})
        else:
            self._enviar(404, "<h1>404</h1>")

    def do_POST(self):
        if not _segredo_ok():
            self._enviar(503, "<h1>Portão fechado: segredo não configurado.</h1>")
            return
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        action = (qs.get("action") or [""])[0]
        if action not in ("answer", "revoke", "logout"):
            self._enviar(404, "<h1>404</h1>")
            return
        # P1-7: Content-Length validado antes de qualquer leitura.
        bruto_cl = self.headers.get("Content-Length")
        if bruto_cl is None:
            tamanho = 0
        else:
            try:
                tamanho = int(bruto_cl.strip())
            except ValueError:
                self._enviar(400, "<h1>Requisição malformada.</h1>")
                return
            if tamanho < 0:
                self._enviar(400, "<h1>Requisição malformada.</h1>")
                return
            if tamanho > 64 * 1024:
                self._enviar(413, "<h1>Grande demais.</h1>")
                return
        bruto = self.rfile.read(tamanho).decode("utf-8", "replace") if tamanho else ""
        pares = urllib.parse.parse_qs(bruto)
        form = {k: v[0] for k, v in pares.items()}
        if action == "answer":
            self._despachar(lambda: self._answer(form))
        elif action == "revoke":
            self._despachar(lambda: self._revoke(form))
        else:
            self._despachar(lambda: self._logout(form))
