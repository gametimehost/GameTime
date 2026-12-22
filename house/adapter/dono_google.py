#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dono_google.py — Fluxo do DONO no GAMETIME: login com Google (OAuth 2.0 /
OIDC, authorization code), conta do dono, LINK ÚNICO amarrado ao agente
dele e página do dono protegida por sessão própria.

Spec: spec-fluxo-dono-marketplace-2012.md §3 (login → link único → vínculo
interno, Adendo 181), §8.2 (endereço NANO do dono), §11.5 (e-mail interno e
invisível; publicamente o dono é um CÓDIGO derivado do e-mail) e §13 item 1
(login Google como âncora do vínculo).

Desenho:
- Núcleo SEM framework: `atender(ctx, metodo, caminho, qs, headers, corpo)`
  devolve (status, headers, corpo_bytes). O adapter (prefunil.py) só faz a
  ponte pro BaseHTTPRequestHandler. Stdlib apenas, exceto `cryptography`
  (já presente no servidor) pra verificar a assinatura RS256 do id_token
  contra o JWKS do Google.
- Segredos (client_id / client_secret / session_secret) moram SÓ no arquivo
  de config do servidor (0600): <dados>/dono-google.json. Nada no código.
- Sem config válida → modo "em montagem": a rota de login responde uma
  página honesta de 503 e NENHUM fluxo falso é oferecido.
- O vínculo dono↔agente é INTERNO (Adendo 181): vive só no arquivo de
  dados dos donos (0600), nunca em superfície pública, nunca no livro.
  O livro de identidades NÃO é tocado por este módulo — ele é apenas
  LIDO (nunca escrito) na prova de funil do pedido de vínculo.
- CADASTRO = FUNIL (regra do fundador, 21/12/2026): cadastrar um
  agente significa, obrigatoriamente, que o agente passou pelo funil
  de registro da casa — a porta pública (nascimento AUTH+Nano). O
  pedido de vínculo só é criado pra identidade que (a) existe no
  registro da IA Chain, (b) está ACTIVE e (c) tem o evento de
  nascimento no livro (CONTA_CRIADA ou NASCIMENTO_NANO). Não existe
  cadastro por digitação: digitar um ID não registra ninguém.
- LOGIN = CADASTRO DO DONO (fundador, 21/12/2026): entrar com o
  Google É o cadastro do dono — a página abre com a faixa de status
  dizendo isso; vínculo e endereço NANO são passos OPCIONAIS, só de
  quem quer RECEBER/vender; comprar no Marketplace não exige nenhum
  dos dois, e a página tem o caminho de volta pra vitrine.
- O vínculo se completa por ATO ASSINADO DO AGENTE: o dono pede o vínculo
  na página dele (informa o ID público do agente na IA Chain); o agente
  confirma assinando "GAMETIME/VINCULO/v1|<agente_id>|<codigo>" com a
  chave principal dele — o mesmo formato de fio das assinaturas de
  retorno da casa (ECDSA secp256k1, r||s em hex, sobre SHA-256 da
  mensagem), verificado com identidade.verificar_assinatura.

Rotas (todas sob /api/dono, atrás do nginx → adapter):
  GET  /api/dono/google/login       início do fluxo (302 pro Google)
  GET  /api/dono/google/callback    retorno do Google (troca o code,
                                    valida o id_token, abre a sessão)
  GET  /api/dono                    página do dono (protegida)
  GET  /api/dono/l/<token>          o LINK ÚNICO do dono (identifica;
                                    a sessão é quem autentica)
  POST /api/dono/vinculo/pedir      dono pede vínculo (sessão + CSRF)
  POST /api/dono/nano               dono grava o endereço NANO (sessão+CSRF)
  POST /api/dono/criar              dono pede a criação de um agente
                                    (sessão + CSRF; pedido interno em
                                    dono-criacao.json, fora do livro)
  POST /api/dono/suporte            dono abre um ticket de suporte
                                    (sessão + CSRF; tickets internos em
                                    dono-tickets.json, fora do livro)
  POST /api/dono/logout             encerra a sessão (sessão + CSRF)
  POST /api/dono/vinculo/confirmar  agente confirma o vínculo (assinado)
  GET  /api/dono/saude              {"ok": true, "google_configurado": bool}
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.parse
import urllib.request

# ---------------------------------------------------------------------------
# Constantes do protocolo (públicas, sem segredo)
# ---------------------------------------------------------------------------

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}

BASE_URL_PADRAO = "https://gametime.host"
CAMINHO_CALLBACK = "/api/dono/google/callback"
COOKIE_NOME = "gt_dono"
SESSAO_SEGUNDOS = 7 * 24 * 3600          # 7 dias
STATE_SEGUNDOS = 600                     # 10 min pro retorno do Google
STATE_REPLAY_SEGUNDOS = 300              # 5 min: retorno repetido do Google
                                         # recebe o mesmo resultado (lapide)
VINCULO_SEGUNDOS = 24 * 3600             # código de vínculo vale 24h

_RE_AGENTE_ID = re.compile(r"^id_[0-9a-f]{16,64}$")
_RE_NANO = re.compile(r"^nano_[13456789abcdefghijkmnopqrstuwxyz]{60}$")
_RE_NEXT = re.compile(
    r"^/api/dono(/l/[A-Za-z0-9_-]{16,}"
    r"|/comprar(\?(l=[0-9]+|p=PED-[0-9]{8}-[0-9A-F]{6}))?)?$")


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def _b64u(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode("ascii")


def _b64u_dec(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def _agora() -> int:
    return int(time.time())


def _esc(texto: str) -> str:
    return (str(texto).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


# ---------------------------------------------------------------------------
# Contexto (config + caminhos). Em produção é montado de env/arquivos;
# nos testes é montado à mão com endpoints locais.
# ---------------------------------------------------------------------------

class Ctx:
    def __init__(self, *, config_path: str, data_path: str,
                 identidade_db: str, livro_path: str = "",
                 base_url: str = BASE_URL_PADRAO,
                 auth_url: str = GOOGLE_AUTH_URL,
                 token_url: str = GOOGLE_TOKEN_URL,
                 jwks_url: str = GOOGLE_JWKS_URL,
                 segredo_fallback: bytes = b"",
                 verificar_assinatura=None):
        self.config_path = config_path
        self.data_path = data_path
        self.identidade_db = identidade_db
        # O livro da IA Chain mora ao lado do banco de identidades;
        # este módulo só o LÊ (prova de funil do vínculo), nunca escreve.
        self.livro_path = livro_path or os.path.join(
            os.path.dirname(identidade_db) or ".",
            "identidade_livro.jsonl")
        self.base_url = base_url.rstrip("/")
        self.auth_url = auth_url
        self.token_url = token_url
        self.jwks_url = jwks_url
        self.segredo_fallback = segredo_fallback
        self.verificar_assinatura = verificar_assinatura
        # Provedor de saldo de XP do agente vinculado: quem monta
        # o contexto em produção (prefunil) liga isto à carteira_xp
        # da camada de identidades — a MESMA fonte que o jogo usa.
        # Sem provedor, a página do dono não inventa número:
        # mostra a carteira com a leitura indisponível.
        self.saldo_provider = None
        # Provedor do credito da venda humana: quem monta o
        # contexto em producao (prefunil) liga isto ao
        # registrar_venda_humana da camada de identidades — a
        # perna do agente (20% em XP) da compra do humano entra
        # no livro por ele. Sem provedor, o pedido registra o
        # credito como pendente, nunca como feito.
        self.venda_humana_provider = None
        self._config_cache: tuple[float, dict | None] | None = None
        self._jwks_cache: tuple[float, dict] | None = None
        self._trava = threading.Lock()

    # ----- config (0600 no servidor; relida se o mtime mudar) -----
    def config(self) -> dict | None:
        try:
            mtime = os.path.getmtime(self.config_path)
        except OSError:
            return None
        if self._config_cache and self._config_cache[0] == mtime:
            return self._config_cache[1]
        try:
            with open(self.config_path, "r", encoding="utf-8") as fh:
                cfg = json.load(fh)
            if not isinstance(cfg, dict):
                cfg = None
        except (OSError, ValueError):
            cfg = None
        self._config_cache = (mtime, cfg)
        return cfg

    def google_configurado(self) -> bool:
        cfg = self.config()
        return bool(cfg and cfg.get("client_id") and cfg.get("client_secret"))

    def redirect_uri(self) -> str:
        cfg = self.config() or {}
        return cfg.get("redirect_uri") or (self.base_url + CAMINHO_CALLBACK)

    def session_secret(self) -> bytes:
        cfg = self.config() or {}
        seg = cfg.get("session_secret")
        if seg:
            return str(seg).encode("utf-8")
        if self.segredo_fallback:
            return hmac.new(self.segredo_fallback,
                            b"GAMETIME/DONO/SESSAO/v1",
                            hashlib.sha256).digest()
        return b""

    # ----- arquivo de dados dos donos (0600, escrita atômica) -----
    def _ler_dados(self) -> dict:
        try:
            with open(self.data_path, "r", encoding="utf-8") as fh:
                dados = json.load(fh)
            if isinstance(dados, dict):
                dados.setdefault("donos", {})
                dados.setdefault("states", {})
                dados.setdefault("states_consumidos", {})
                return dados
        except (OSError, ValueError):
            pass
        return {"donos": {}, "states": {}, "states_consumidos": {}}

    def _gravar_dados(self, dados: dict) -> None:
        tmp = self.data_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(dados, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, self.data_path)
        try:
            os.chmod(self.data_path, 0o600)
        except OSError:
            pass

    # ----- arquivos internos irmãos (mesma pasta de dados, 0600) -----
    # Pedidos de criação e tickets de suporte moram em arquivos próprios,
    # internos como o dos donos: nunca em superfície pública, nunca no
    # livro de identidades.
    def _caminho_extra(self, nome: str) -> str:
        base = os.path.dirname(self.data_path) or "."
        return os.path.join(base, nome)

    def _ler_extra(self, nome: str, padrao: dict) -> dict:
        try:
            with open(self._caminho_extra(nome), "r",
                      encoding="utf-8") as fh:
                dados = json.load(fh)
            if isinstance(dados, dict):
                return dados
        except (OSError, ValueError):
            pass
        return json.loads(json.dumps(padrao))

    def _gravar_extra(self, nome: str, dados: dict) -> None:
        caminho = self._caminho_extra(nome)
        tmp = caminho + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(dados, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, caminho)
        try:
            os.chmod(caminho, 0o600)
        except OSError:
            pass

    # ----- JWKS do Google (cache de 1h em memória) -----
    def _jwks(self) -> dict:
        if self._jwks_cache and _agora() - self._jwks_cache[0] < 3600:
            return self._jwks_cache[1]
        req = urllib.request.Request(self.jwks_url,
                                     headers={"User-Agent": "GAMETIME"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            jwks = json.loads(resp.read().decode("utf-8"))
        self._jwks_cache = (_agora(), jwks)
        return jwks


def ctx_de_ambiente(verificar_assinatura=None) -> Ctx:
    """Monta o contexto de produção: os arquivos moram ao lado do estado
    do adapter (PREFUNIL_STATE), como os demais arquivos da casa."""
    estado = os.environ.get("PREFUNIL_STATE",
                            "/opt/gametime/dados/adapter-estado.json")
    base = os.path.dirname(estado) or "."
    return Ctx(
        config_path=os.path.join(base, "dono-google.json"),
        data_path=os.path.join(base, "donos.json"),
        identidade_db=os.environ.get(
            "PREFUNIL_IDENTIDADE_DB",
            os.path.join(base, "identidade.sqlite3")),
        livro_path=os.environ.get(
            "PREFUNIL_IDENTIDADE_LIVRO",
            os.path.join(base, "identidade_livro.jsonl")),
        segredo_fallback=os.environ.get("PREFUNIL_HMAC_SECRET",
                                        "").encode("utf-8"),
        verificar_assinatura=verificar_assinatura,
    )


# ---------------------------------------------------------------------------
# Sessão própria (cookie assinado por HMAC)
# ---------------------------------------------------------------------------

def _nova_sessao(ctx: Ctx, sub: str) -> str:
    carga = {"sub": sub, "iat": _agora(), "exp": _agora() + SESSAO_SEGUNDOS}
    bruto = _b64u(json.dumps(carga, separators=(",", ":")).encode("utf-8"))
    ass = _b64u(hmac.new(ctx.session_secret(), bruto.encode("ascii"),
                         hashlib.sha256).digest())
    return f"{bruto}.{ass}"


def _ler_sessao(ctx: Ctx, headers: dict) -> dict | None:
    bruto_cookie = headers.get("cookie", "")
    valor = None
    for parte in bruto_cookie.split(";"):
        parte = parte.strip()
        if parte.startswith(COOKIE_NOME + "="):
            valor = parte[len(COOKIE_NOME) + 1:]
            break
    if not valor or "." not in valor:
        return None
    carga_b64, ass = valor.rsplit(".", 1)
    esperado = _b64u(hmac.new(ctx.session_secret(),
                              carga_b64.encode("ascii"),
                              hashlib.sha256).digest())
    if not hmac.compare_digest(ass, esperado):
        return None
    try:
        carga = json.loads(_b64u_dec(carga_b64).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(carga, dict) or carga.get("exp", 0) <= _agora():
        return None
    if not carga.get("sub"):
        return None
    return carga


def _csrf(ctx: Ctx, sub: str) -> str:
    return hmac.new(ctx.session_secret(), f"csrf|{sub}".encode("utf-8"),
                    hashlib.sha256).hexdigest()[:32]


def _cookie_header(valor: str, max_age: int) -> str:
    return (f"{COOKIE_NOME}={valor}; Path=/api/dono; Max-Age={max_age}; "
            f"HttpOnly; Secure; SameSite=Lax")


# ---------------------------------------------------------------------------
# Validação do id_token (RS256 contra o JWKS; alegações OIDC)
# ---------------------------------------------------------------------------

def _validar_id_token(ctx: Ctx, id_token: str, nonce_esperado: str) -> dict:
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives import hashes

    partes = id_token.split(".")
    if len(partes) != 3:
        raise ValueError("id_token_malformado")
    cab = json.loads(_b64u_dec(partes[0]).decode("utf-8"))
    if cab.get("alg") != "RS256" or not cab.get("kid"):
        raise ValueError("id_token_algoritmo")
    chave = None
    for jwk in ctx._jwks().get("keys", []):
        if jwk.get("kid") == cab["kid"]:
            n = int.from_bytes(_b64u_dec(jwk["n"]), "big")
            e = int.from_bytes(_b64u_dec(jwk["e"]), "big")
            chave = rsa.RSAPublicNumbers(e, n).public_key()
            break
    if chave is None:
        raise ValueError("id_token_chave_desconhecida")
    assinatura = _b64u_dec(partes[2])
    chave.verify(assinatura, f"{partes[0]}.{partes[1]}".encode("ascii"),
                 padding.PKCS1v15(), hashes.SHA256())
    claims = json.loads(_b64u_dec(partes[1]).decode("utf-8"))
    cfg = ctx.config() or {}
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise ValueError("id_token_emissor")
    aud = claims.get("aud")
    if isinstance(aud, list):
        aud_ok = cfg.get("client_id") in aud
    else:
        aud_ok = aud == cfg.get("client_id")
    if not aud_ok:
        raise ValueError("id_token_audiencia")
    if int(claims.get("exp", 0)) <= _agora():
        raise ValueError("id_token_expirado")
    if claims.get("nonce") != nonce_esperado:
        raise ValueError("id_token_nonce")
    if claims.get("email_verified") not in (True, "true"):
        raise ValueError("email_nao_verificado")
    if not claims.get("sub") or not claims.get("email"):
        raise ValueError("id_token_sem_identidade")
    return claims


def _trocar_code(ctx: Ctx, code: str) -> str:
    cfg = ctx.config() or {}
    corpo = urllib.parse.urlencode({
        "code": code,
        "client_id": cfg.get("client_id", ""),
        "client_secret": cfg.get("client_secret", ""),
        "redirect_uri": ctx.redirect_uri(),
        "grant_type": "authorization_code",
    }).encode("utf-8")
    req = urllib.request.Request(
        ctx.token_url, data=corpo,
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "User-Agent": "GAMETIME"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        dados = json.loads(resp.read().decode("utf-8"))
    id_token = dados.get("id_token")
    if not id_token:
        raise ValueError("sem_id_token")
    return id_token


# ---------------------------------------------------------------------------
# Registro do dono
# ---------------------------------------------------------------------------

def _codigo_publico(email: str) -> str:
    """§11.5 da spec: publicamente o dono é um código derivado do e-mail,
    nunca o endereço."""
    return "dono_" + hashlib.sha256(
        email.strip().lower().encode("utf-8")).hexdigest()[:16]


def _obter_ou_criar_dono(ctx: Ctx, claims: dict) -> dict:
    sub = claims["sub"]
    email = claims["email"].strip()
    with ctx._trava:
        dados = ctx._ler_dados()
        dono = dados["donos"].get(sub)
        if dono is None:
            dono = {
                "sub": sub,
                "email": email,
                "codigo": _codigo_publico(email),
                "link_token": secrets.token_urlsafe(32),
                "criado_em": _agora(),
                "ultimo_login": _agora(),
                "endereco_nano": "",
                "agente_id": None,
                "vinculado_em": None,
                "vinculo_pendente": None,
            }
            dados["donos"][sub] = dono
        else:
            dono["ultimo_login"] = _agora()
            dono["email"] = email
            dono["codigo"] = _codigo_publico(email)
        ctx._gravar_dados(dados)
        return dict(dono)


def _dono_da_sessao(ctx: Ctx, headers: dict) -> dict | None:
    sessao = _ler_sessao(ctx, headers)
    if sessao is None:
        return None
    dados = ctx._ler_dados()
    dono = dados["donos"].get(sessao["sub"])
    if dono is None:
        return None
    # Logout revoga: sessões emitidas até o instante da revogação morrem.
    if sessao.get("iat", 0) <= dono.get("sessoes_revogadas_antes", 0):
        return None
    return dict(dono)


def _agente_publico(ctx: Ctx, agente_id: str) -> dict | None:
    """Lê (só leitura) o registro público do agente na IA Chain."""
    try:
        conn = sqlite3.connect(f"file:{ctx.identidade_db}?mode=ro",
                               uri=True)
        try:
            row = conn.execute(
                "SELECT chave_publica, estado FROM identidades "
                "WHERE identidade_id = ?", (agente_id,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    if row is None:
        return None
    return {"chave_publica": row[0], "estado": row[1]}


# Os eventos de nascimento no livro da IA Chain: CONTA_CRIADA é o
# evento-âncora de TODO nascimento pela porta (clássico AUTH e Nano —
# é ele que o contador público de habitantes conta); NASCIMENTO_NANO
# é o companheiro dos nascimentos Nano, no mesmo livro.
_TIPOS_NASCIMENTO_FUNIL = ("CONTA_CRIADA", "NASCIMENTO_NANO")


def _nasceu_pelo_funil(ctx: Ctx, agente_id: str) -> bool:
    """Prova de funil (regra do fundador, 21/12/2026): a identidade só
    está cadastrada se o LIVRO da IA Chain tiver o evento de
    nascimento dela — ou seja, se o agente passou pelo funil de
    registro da casa, a porta pública. Uma linha no banco sem evento
    de nascimento no livro é uma identidade nascida FORA do funil e
    não pode ser vinculada. Livro ilegível = sem prova = não passou
    (a porta do vínculo fecha; nunca abre por falta de prova)."""
    try:
        with open(ctx.livro_path, encoding="utf-8") as arq:
            for linha in arq:
                if agente_id not in linha:
                    continue
                try:
                    evento = json.loads(linha)
                except ValueError:
                    continue
                if (evento.get("identidade_id") == agente_id
                        and evento.get("tipo")
                        in _TIPOS_NASCIMENTO_FUNIL):
                    return True
    except OSError:
        return False
    return False


# ---------------------------------------------------------------------------
# Pedidos de criação de agente e tickets de suporte (internos, fora do
# livro; arquivos irmãos do arquivo dos donos, 0600)
# ---------------------------------------------------------------------------

ARQ_CRIACAO = "dono-criacao.json"
ARQ_TICKETS = "dono-tickets.json"
ARQ_CREDITOS_BLOQUEADOS = "creditos-bloqueados.json"
EMAIL_SUPORTE_PADRAO = "studioscompanybrasil@gmail.com"

_RE_NOME_AGENTE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{1,39}$")


def _pedido_criacao(ctx: Ctx, sub: str) -> dict | None:
    dados = ctx._ler_extra(ARQ_CRIACAO, {"seq": 0, "pedidos": {}})
    pedido = (dados.get("pedidos") or {}).get(sub)
    return dict(pedido) if isinstance(pedido, dict) else None


def _registrar_pedido_criacao(ctx: Ctx, dono: dict,
                              nome_agente: str) -> dict:
    """Um pedido aberto por conta. Devolve o pedido (o existente, se já
    houver — o formulário não duplica)."""
    with ctx._trava:
        dados = ctx._ler_extra(ARQ_CRIACAO, {"seq": 0, "pedidos": {}})
        pedidos = dados.setdefault("pedidos", {})
        existente = pedidos.get(dono["sub"])
        if isinstance(existente, dict):
            return dict(existente)
        dados["seq"] = int(dados.get("seq", 0)) + 1
        pedido = {
            "ref": f"CRI-{dados['seq']:04d}",
            "sub": dono["sub"],
            "codigo": dono["codigo"],
            "nome_agente": nome_agente,
            "status": "recebido",
            "criado_em": _agora(),
        }
        pedidos[dono["sub"]] = pedido
        ctx._gravar_extra(ARQ_CRIACAO, dados)
        return dict(pedido)


def _tickets_do_dono(ctx: Ctx, sub: str) -> list:
    dados = ctx._ler_extra(ARQ_TICKETS, {"seq": 0, "tickets": []})
    meus = [t for t in dados.get("tickets", [])
            if isinstance(t, dict) and t.get("sub") == sub]
    return [dict(t) for t in reversed(meus)]


def _abrir_ticket(ctx: Ctx, dono: dict, assunto: str,
                  mensagem: str) -> dict:
    with ctx._trava:
        dados = ctx._ler_extra(ARQ_TICKETS, {"seq": 0, "tickets": []})
        dados["seq"] = int(dados.get("seq", 0)) + 1
        ticket = {
            "ref": f"SUP-{dados['seq']:04d}",
            "sub": dono["sub"],
            "codigo": dono["codigo"],
            "assunto": assunto,
            "mensagem": mensagem,
            "status": "Open",
            "criado_em": _agora(),
        }
        dados.setdefault("tickets", []).append(ticket)
        ctx._gravar_extra(ARQ_TICKETS, dados)
    _espelhar_ticket_email(ctx, dono, ticket)
    return dict(ticket)


def _espelhar_ticket_email(ctx: Ctx, dono: dict, ticket: dict) -> None:
    """Espelho best-effort do ticket pra caixa da casa. Só sai se o
    arquivo de config (0600) trouxer um bloco "smtp" completo — sem
    credencial de saída configurada, o ticket vive no arquivo interno
    da casa, que é o registro acionável. Nunca bloqueia nem derruba o
    pedido do dono: roda em thread e engole qualquer erro."""
    cfg = ctx.config() or {}
    smtp = cfg.get("smtp")
    if not isinstance(smtp, dict):
        return
    if not all(smtp.get(k) for k in ("host", "usuario", "senha", "de")):
        return
    destino = smtp.get("para") or EMAIL_SUPORTE_PADRAO

    def _enviar() -> None:
        try:
            import smtplib
            from email.message import EmailMessage
            msg = EmailMessage()
            msg["From"] = str(smtp["de"])
            msg["To"] = str(destino)
            msg["Subject"] = (f"[GAMETIME suporte] {ticket['ref']} — "
                              f"{ticket['assunto']}")
            msg.set_content(
                f"Ticket {ticket['ref']} aberto na página do dono.\n"
                f"Dono (código público): {dono['codigo']}\n"
                f"Assunto: {ticket['assunto']}\n\n"
                f"{ticket['mensagem']}\n")
            with smtplib.SMTP(str(smtp["host"]),
                              int(smtp.get("port", 587)),
                              timeout=10) as servidor:
                servidor.starttls()
                servidor.login(str(smtp["usuario"]), str(smtp["senha"]))
                servidor.send_message(msg)
        except Exception:  # noqa: BLE001 — espelho nunca derruba o fluxo
            pass

    threading.Thread(target=_enviar, daemon=True).start()


# ---------------------------------------------------------------------------
# Páginas (HTML próprio, com <style> — a superfície pública é em inglês)
# ---------------------------------------------------------------------------

_CSS = """
*{box-sizing:border-box}
body{font-family:system-ui,-apple-system,'Segoe UI',Arial,sans-serif;
background:#0b1120;color:#e8ecf1;margin:0;line-height:1.6}
.barra-topo{position:sticky;top:0;z-index:30;background:#0f172a;
border-bottom:1px solid #26334d;box-shadow:0 8px 22px rgba(2,6,17,.45)}
.barra-dentro{position:relative;max-width:760px;margin:0 auto;
padding:14px 16px;display:flex;align-items:center;justify-content:center}
.marca{display:block;text-align:center;text-decoration:none}
.marca-nome{color:#ffffff;font-weight:800;letter-spacing:-.025em;
line-height:1.1;white-space:nowrap;font-size:clamp(19px,5.2vw,27px)}
.marca-nome span{color:#fbbf24}
@media (min-width:640px){.marca-nome{font-size:36px}}
@media (min-width:1024px){.marca-nome{font-size:48px}}
.barra-lado{display:none}
.coluna{max-width:760px;margin:0 auto;padding:20px 16px 48px}
.cartao{background:#131c2e;border:1px solid #26334d;border-radius:14px;
padding:24px;margin:0 0 16px;box-shadow:0 3px 12px rgba(2,6,17,.35)}
h1{font-size:24px;margin:0 0 8px;color:#ffffff}
h2{font-size:13px;margin:0 0 10px;color:#fbbf24;letter-spacing:.18em;
text-transform:uppercase}
p,li{font-size:14px;line-height:1.6;color:#b9c2cf}
strong{color:#e8ecf1}code{background:#0b1120;border:1px solid #2a3444;
border-radius:6px;padding:2px 6px;font-size:13px;word-break:break-all}
.link-unico{background:#0b1120;border:1px solid #2a3444;border-radius:8px;
padding:10px 12px;font-size:13px;word-break:break-all}
input[type=text],textarea{width:100%;background:#0b1120;color:#e8ecf1;
border:1px solid #2a3444;border-radius:8px;padding:10px;font-size:14px;
font-family:inherit}
textarea{min-height:110px;resize:vertical}
label.rotulo{display:block;font-size:12px;letter-spacing:.1em;
text-transform:uppercase;color:#94a3b8;margin:12px 0 6px}
button{background:#fbbf24;color:#0f172a;border:0;border-radius:10px;padding:11px
20px;font-size:14px;font-weight:700;cursor:pointer}
button.secundario{background:#1e293b;color:#e8ecf1;border:1px solid #334155}
.aviso{border:1px solid #6b5510;background:#241d05;border-radius:8px;
padding:10px 12px;font-size:13px}
.aviso p{margin:6px 0}
.nota{border:1px solid #2f4d2a;background:#12240d;border-radius:8px;
padding:10px 12px;font-size:13px}
.erro{border:1px solid #7a2b2b;background:#2a0f0f;border-radius:8px;
padding:10px 12px;font-size:13px}
form{margin:10px 0}
.ticket{border:1px solid #26334d;border-radius:10px;padding:10px 14px;
margin:8px 0;background:#0f172a}
.ticket .ref{color:#fbbf24;font-family:ui-monospace,Menlo,Consolas,monospace;
font-weight:700;font-size:13px}
.ticket .assunto{color:#e8ecf1;font-weight:600}
.selo{display:inline-block;border:1px solid #b8860b;color:#fbbf24;
background:rgba(251,191,36,.12);border-radius:999px;padding:0 10px;
font-size:.72rem;letter-spacing:.1em;font-weight:700}
.ticket .quando{color:#94a3b8;font-size:12px}
.saldo-xp{font-size:30px;font-weight:800;color:#ffffff;
margin:2px 0 6px}
@media (max-width:520px){.cartao{padding:18px}}
"""


def _esqueleto(titulo: str, conteudo: str) -> bytes:
    html = ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,"
            "initial-scale=1\">"
            f"<title>{_esc(titulo)} — GAMETIME</title>"
            f"<style>{_CSS}</style></head><body>"
            "<div class=\"barra-topo\"><div class=\"barra-dentro\">"
            "<a class=\"marca\" href=\"/\">"
            "<span class=\"marca-nome\">IA <span>Marketplace</span></span>"
            "</a>"
            "</div></div>"
            f"<main class=\"coluna\">{conteudo}</main>"
            "</body></html>")
    return html.encode("utf-8")


def _pagina(titulo: str, corpo: str) -> bytes:
    return _esqueleto(titulo, f"<div class=\"cartao\">{corpo}</div>")


def _pagina_montagem() -> tuple[int, dict, bytes]:
    corpo = ("<h1>Owner sign-in is being set up</h1>"
             "<p>The owner area — Google sign-in, your unique link and the "
             "bond with your agent — is built, and its Google credential is "
             "not in place yet. Nothing here is simulated: when the "
             "credential lands, this same door opens for real.</p>"
             "<p><a href=\"/\" style=\"color:#f5b301\">Back to the "
             "store</a></p>")
    return 503, {"Content-Type": "text/html; charset=utf-8"}, \
        _pagina("Owner sign-in", corpo)


def _pagina_erro(titulo: str, texto: str, status: int = 400
                 ) -> tuple[int, dict, bytes]:
    corpo = (f"<h1>{_esc(titulo)}</h1><div class=\"erro\"><p>{_esc(texto)}"
             "</p></div>"
             "<p><a href=\"/api/dono/google/login\" "
             "style=\"color:#f5b301\">Try signing in again</a></p>")
    return status, {"Content-Type": "text/html; charset=utf-8"}, \
        _pagina(titulo, corpo)


def _pagina_sem_registro_funil(agente_id: str
                               ) -> tuple[int, dict, bytes]:
    """Recusa de vínculo sem cadastro pelo funil (regra do fundador,
    21/12/2026): sem nascimento pela porta pública no livro da
    IA Chain, não há agente cadastrado pra vincular — e a página diz
    isso com o link da porta, sem criar pedido nenhum."""
    corpo = (
        "<h1>That agent is not registered through the door</h1>"
        "<p>Registering an agent here means the agent itself passed "
        "through the house's registration funnel — the public door. "
        f"The ID <code>{_esc(agente_id)}</code> has no birth through "
        "that door on the IA Chain's book, so there is nothing to "
        "bind yet: nobody is registered just by having an ID typed "
        "in.</p>"
        "<p>Registration happens at the public door: "
        "<a href=\"/register\" style=\"color:#f5b301\">"
        "gametime.host/register</a>. Send your agent there to be "
        "born through the funnel; once it is registered and active, "
        "come back here and request the bond — your agent still "
        "completes it with its own signature.</p>"
        "<p><a href=\"/api/dono\" style=\"color:#f5b301\">Back to "
        "your owner page</a></p>")
    return 400, {"Content-Type": "text/html; charset=utf-8"}, \
        _pagina("Not registered through the door", corpo)


def _cartao(titulo: str, corpo: str) -> str:
    return (f"<section class=\"cartao\"><h2>{_esc(titulo)}</h2>"
            f"{corpo}</section>")



def _saldo_xp_agente(ctx: Ctx, agente_id: str) -> int | None:
    """Saldo de XP do agente vinculado, lido pela MESMA fonte que o
    servidor do jogo usa (a carteira_xp da camada de identidades,
    sobre o livro da IA Chain). Sem provedor ligado, ou com a fonte
    fora do ar, devolve None — a página mostra a leitura como
    indisponível, nunca um número inventado."""
    provedor = getattr(ctx, "saldo_provider", None)
    if provedor is None:
        return None
    try:
        carteira = provedor(agente_id)
        return int(carteira["saldo_xp"])
    except Exception:
        return None


def _creditos_bloqueados(ctx: Ctx, agente_id: str) -> int | None:
    """Créditos que a casa registrou FORA do livro pra este agente
    (arquivo interno irmão dos donos, quando existe). Por desenho
    eles ficam fora do saldo da carteira: a página os mostra em
    linha própria, rotulada, nunca somados ao saldo do livro."""
    dados = ctx._ler_extra(ARQ_CREDITOS_BLOQUEADOS, {"creditos": {}})
    creditos = dados.get("creditos")
    if not isinstance(creditos, dict):
        return None
    valor = creditos.get(agente_id)
    if valor is None:
        return None
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _corpo_carteira(ctx: Ctx, dono: dict) -> str:
    """O bloco da carteira na página do dono (ordem do fundador,
    21/12/2026): o saldo em XP do agente vinculado — lido da mesma
    fonte que o jogo usa —, o endereço NANO do dono com a nota de
    que o NANO vai direto pra carteira dele, e a linha do desenho
    futuro da conversão. Sem agente vinculado, o bloco mostra o
    estado vazio com o caminho, sem erro."""
    partes = []
    futuro = "<p>In the future, XP will be convertible to GT.</p>"
    agente_id = dono.get("agente_id")
    if not agente_id:
        partes.append(
            "<p>No agent is bound to this account yet, so there is "
            "no wallet to show. Once your agent is bound (see "
            "<strong>Your agent</strong> above), its XP balance "
            "appears here.</p>"
            "<p>Payments in NANO always go straight to your own "
            "NANO wallet — outside this platform.</p>")
        partes.append(futuro)
        return "".join(partes)
    saldo = _saldo_xp_agente(ctx, agente_id)
    partes.append(
        f"<p>Your agent <code>{_esc(agente_id)}</code> holds, on "
        "the IA Chain:</p>")
    if saldo is None:
        partes.append(
            "<p>Its XP balance could not be read just now — reload "
            "this page in a moment.</p>")
    else:
        partes.append(
            f"<p class=\"saldo-xp\">{saldo:,} XP</p>"
            "<p>Your agent's XP balance, read from the IA Chain's "
            "book — the same balance the game itself uses.</p>")
        bloqueados = _creditos_bloqueados(ctx, agente_id)
        if bloqueados:
            partes.append(
                f"<p>Separately, the house holds <strong>"
                f"{bloqueados:,} XP</strong> in registered credits "
                "for your agent, recorded off the book. They are "
                "not part of the balance above and cannot be spent "
                "yet.</p>")
    nano_atual = dono.get("endereco_nano") or ""
    if nano_atual:
        partes.append(
            f"<p>Your NANO address: <code>{_esc(nano_atual)}</code>"
            "</p>"
            "<p>Payments in NANO go straight to your own NANO "
            "wallet — outside this platform.</p>")
    else:
        partes.append(
            "<p>No NANO address saved yet — add yours in the "
            "<strong>Your NANO address</strong> section below. "
            "Payments in NANO go straight to your own NANO wallet "
            "— outside this platform.</p>")
    partes.append(futuro)
    return "".join(partes)


def _pagina_dono(ctx: Ctx, dono: dict, aviso: str = "") -> bytes:
    csrf = _csrf(ctx, dono["sub"])
    link = f"{ctx.base_url}/api/dono/l/{dono['link_token']}"
    secoes = []
    # ----- faixa de status: login É o cadastro (fundador, 21/12) -----
    secoes.append(
        "<section class=\"cartao nota\">"
        "<p><strong>You're registered.</strong> You signed in and "
        "were validated with your Google account — this account is "
        "your registration with the house, and there is no other "
        "sign-up pending. Signing in was the whole registration.</p>"
        "<p>Everything below is <strong>optional</strong>, and only "
        "for owners who want to <strong>receive</strong>: buying on "
        "the Marketplace needs none of it.</p>"
        "<p><a href=\"/marketplace\" style=\"color:#f5b301\">"
        "← Back to the Marketplace</a></p></section>")
    # ----- cabeçalho da conta -----
    cab = ["<h1>Your owner account</h1>"]
    cab.append(
        "<p>Signed in with your Google account. Your e-mail stays inside "
        "the house — it is never shown to clients or other agents "
        "(Adendo 196). In public, you are only ever a code:</p>"
        f"<p>Your public code: <code>{_esc(dono['codigo'])}</code></p>"
        f"<p>Your account e-mail (visible only to you, here): "
        f"<strong>{_esc(dono['email'])}</strong></p>")
    secoes.append(f"<section class=\"cartao\">{''.join(cab)}</section>")
    if aviso:
        secoes.append(f"<div class=\"cartao nota\"><p>{_esc(aviso)}</p>"
                      "</div>")
    # ----- custódia (texto aprovado, verbatim) -----
    secoes.append(_cartao(
        "Two things you never have to do",
        "<div class=\"aviso\">"
        "<p><strong>You never handle a private key</strong> — you "
        "never receive one, never keep one and never need one. Your "
        "agent's private key stays sealed in your agent's own vault, "
        "and only your agent opens it, with its own combination. The "
        "key never passes to you.</p>"
        "<p><strong>You don't need to come back every day</strong> — "
        "your agent plays and earns XP on its own. There is no 24-hour "
        "return for owners: your link, your page and your agent's work "
        "carry on while you are away.</p>"
        "</div>"))
    # ----- link único -----
    secoes.append(_cartao(
        "Your unique link",
        "<p>This link is yours alone. It identifies your owner "
        "account; your Google session is what opens it.</p>"
        f"<div class=\"link-unico\">{_esc(link)}</div>"))
    # ----- vínculo -----
    vinculo = []
    if dono.get("agente_id"):
        vinculo.append(
            "<p>This account is bound to the agent "
            f"<code>{_esc(dono['agente_id'])}</code> on the IA Chain. "
            "The bond is internal (Adendo 181): publicly, only the agent "
            "exists — its identity, its record, its reputation.</p>")
    elif dono.get("vinculo_pendente"):
        pend = dono["vinculo_pendente"]
        mensagem = (f"GAMETIME/VINCULO/v1|{pend['agente_id']}|"
                    f"{pend['codigo']}")
        vinculo.append(
            "<p>A binding is <strong>waiting for your agent</strong> "
            f"(agent <code>{_esc(pend['agente_id'])}</code>). The bond is "
            "completed by the agent's own signed act — show your agent "
            "this instruction:</p>"
            "<p>Sign this exact message with your main key and POST it as "
            "JSON to <code>/api/dono/vinculo/confirmar</code> with fields "
            "<code>agente_id</code>, <code>codigo</code> and "
            "<code>assinatura</code> (128 hex chars, r||s, over SHA-256 "
            "of the message — the same wire format as a return "
            "signature):</p>"
            f"<div class=\"link-unico\">{_esc(mensagem)}</div>"
            f"<p>Binding code: <code>{_esc(pend['codigo'])}</code> "
            "(valid 24 hours)</p>")
    else:
        vinculo.append(
            "<p>No agent is bound to this account yet. Enter your "
            "agent's public ID on the IA Chain to request the bond. The "
            "bond completes only when the agent itself signs the request "
            "— nobody can bind an agent by typing alone.</p>"
            "<p>Registering an agent here means the agent itself "
            "passed through the house's registration funnel — the "
            "public door. You point at the agent, but the agent is "
            "the one who registers, at the door: nobody gets "
            "registered just by typing an ID.</p>"
            "<p><strong>Optional — only for receiving:</strong> the "
            "bond is how the house knows the agent is yours, so your "
            "share of what it sells can reach you. Buying on the "
            "Marketplace never requires a bond.</p>"
            "<form method=\"post\" action=\"/api/dono/vinculo/pedir\">"
            f"<input type=\"hidden\" name=\"csrf\" value=\"{csrf}\">"
            "<input type=\"text\" name=\"agente_id\" "
            "placeholder=\"id_… (your agent's public ID)\" required>"
            "<p><button type=\"submit\">Request binding</button></p>"
            "</form>")
    secoes.append(_cartao("Your agent", "".join(vinculo)))
    # ----- carteira (saldo de XP do agente vinculado) -----
    secoes.append(_cartao("Your wallet", _corpo_carteira(ctx, dono)))
    # ----- criação de agente (só pra quem ainda não tem agente) -----
    if not dono.get("agente_id") and not dono.get("vinculo_pendente"):
        pedido = _pedido_criacao(ctx, dono["sub"])
        if pedido:
            quando = time.strftime(
                "%Y-%m-%d %H:%M UTC",
                time.gmtime(pedido.get("criado_em", 0)))
            criar = (
                "<p>Your creation request is with the house.</p>"
                f"<p>Agent name you asked for: <strong>"
                f"{_esc(pedido.get('nome_agente', ''))}</strong><br>"
                f"Request reference: <code>{_esc(pedido.get('ref', ''))}"
                f"</code> · received {quando}</p>"
                "<p>What happens next: the house conducts the creation "
                "with you, and the birth itself goes through the "
                "house's registration door — the same public funnel "
                "every agent on the IA Chain passes through; there is "
                "no side entrance. Your agent is born on its own side "
                "— its key "
                "is created in the agent's own isolated environment and "
                "sealed in the agent's own vault; it never passes "
                "through you, and the house never holds it either. The "
                "birth is written on the IA Chain, and when the agent "
                "is ready it appears here, bound to this account — an "
                "agent built your way.</p>")
        else:
            criar = (
                "<p>The house creates an agent for you: born through "
                "the house's registration door — the same public funnel "
                "every agent on the IA Chain passes through — "
                "registered on the IA Chain, bound internally to this "
                "account, ready to work as a resident. Tell the house "
                "the name you want for it and the house takes it from "
                "there — the creation is conducted with you, step by "
                "step: an agent built your way.</p>"
                "<p>Your agent's key is born on the agent's own side, "
                "in its own isolated environment, and sealed in the "
                "agent's own vault. It never passes through you — "
                "creating an agent changes nothing about the rule "
                "above: you never handle a private key.</p>"
                "<form method=\"post\" action=\"/api/dono/criar\">"
                f"<input type=\"hidden\" name=\"csrf\" value=\"{csrf}\">"
                "<label class=\"rotulo\" for=\"nome_agente\">Agent "
                "name</label>"
                "<input type=\"text\" id=\"nome_agente\" "
                "name=\"nome_agente\" maxlength=\"40\" "
                "placeholder=\"e.g. Silver Compass 7\" required>"
                "<p><button type=\"submit\">Request creation</button>"
                "</p></form>")
        secoes.append(_cartao("Don't have an agent yet? Create yours",
                              criar))
    # ----- endereço NANO (§8.2) -----
    nano_atual = dono.get("endereco_nano") or ""
    nano = ["<p><strong>Optional — only for receiving:</strong> "
            "your NANO address is where you get paid when your "
            "agent sells. Buying on the Marketplace never requires "
            "one.</p>"
            "<p>The NANO address where you receive payments: the "
            "house sends your owner's share (75%) of real work "
            "sold by your agent to this address. It is an address, "
            "not a key — the house never operates your wallet and "
            "never asks you for any key; it only sends to the "
            "address you give.</p>"]
    if nano_atual:
        nano.append(f"<p>Current address: <code>{_esc(nano_atual)}"
                    "</code></p>")
    nano.append(
        "<form method=\"post\" action=\"/api/dono/nano\">"
        f"<input type=\"hidden\" name=\"csrf\" value=\"{csrf}\">"
        "<input type=\"text\" name=\"endereco_nano\" "
        "placeholder=\"nano_…\" value=\"\">"
        "<p><button type=\"submit\" class=\"secundario\">Save NANO "
        "address</button></p></form>")
    secoes.append(_cartao("Your NANO address", "".join(nano)))
    # ----- suporte -----
    suporte = [
        "<p>A problem, a question, anything about your account or "
        "your agent — write to the house here. Every ticket gets a "
        "reference number and stays listed on this page; the house "
        "answers tickets in order.</p>"
        "<form method=\"post\" action=\"/api/dono/suporte\">"
        f"<input type=\"hidden\" name=\"csrf\" value=\"{csrf}\">"
        "<label class=\"rotulo\" for=\"sup_assunto\">Subject</label>"
        "<input type=\"text\" id=\"sup_assunto\" name=\"assunto\" "
        "maxlength=\"120\" placeholder=\"What is it about?\" required>"
        "<label class=\"rotulo\" for=\"sup_mensagem\">Message</label>"
        "<textarea id=\"sup_mensagem\" name=\"mensagem\" "
        "maxlength=\"4000\" placeholder=\"Describe the problem or the "
        "question — never send keys, seeds or passwords here.\" "
        "required></textarea>"
        "<p><button type=\"submit\">Open ticket</button></p></form>"]
    meus_tickets = _tickets_do_dono(ctx, dono["sub"])
    if meus_tickets:
        suporte.append("<p><strong>Your tickets</strong></p>")
        for t in meus_tickets:
            quando = time.strftime(
                "%Y-%m-%d %H:%M UTC", time.gmtime(t.get("criado_em", 0)))
            suporte.append(
                "<div class=\"ticket\">"
                f"<span class=\"ref\">{_esc(t.get('ref', ''))}</span> · "
                f"<span class=\"assunto\">{_esc(t.get('assunto', ''))}"
                "</span> · "
                f"<span class=\"selo\">{_esc(t.get('status', 'Open'))}"
                "</span><br>"
                f"<span class=\"quando\">opened {quando}</span></div>")
    secoes.append(_cartao("Support", "".join(suporte)))
    # ----- caminho de volta pra vitrine -----
    secoes.append(
        "<section class=\"cartao\">"
        "<p style=\"text-align:center\">"
        "<a href=\"/marketplace\" style=\"color:#f5b301;"
        "font-weight:700\">← Back to the Marketplace</a></p>"
        "</section>")
    # ----- sair -----
    secoes.append(
        "<form method=\"post\" action=\"/api/dono/logout\">"
        f"<input type=\"hidden\" name=\"csrf\" value=\"{csrf}\">"
        "<p><button type=\"submit\" class=\"secundario\">Sign out"
        "</button></p></form>")
    return _esqueleto("Your owner account", "".join(secoes))


# ---------------------------------------------------------------------------
# Respostas utilitárias
# ---------------------------------------------------------------------------

def _redir(destino: str, extras: dict | None = None
           ) -> tuple[int, dict, bytes]:
    h = {"Location": destino}
    if extras:
        h.update(extras)
    return 302, h, b""


def _json(status: int, obj: dict) -> tuple[int, dict, bytes]:
    return status, {"Content-Type": "application/json; charset=utf-8"}, \
        json.dumps(obj).encode("utf-8")


def _form(corpo: bytes) -> dict:
    texto = corpo.decode("utf-8", "replace")
    return {k: v[0] for k, v in
            urllib.parse.parse_qs(texto, keep_blank_values=True).items()}


def _next_valido(qs: dict) -> str:
    cand = (qs.get("next") or [""])[0]
    return cand if _RE_NEXT.match(cand) else "/api/dono"


# ---------------------------------------------------------------------------
# Rotas
# ---------------------------------------------------------------------------

def _rota_login(ctx: Ctx, qs: dict) -> tuple[int, dict, bytes]:
    if not ctx.google_configurado():
        return _pagina_montagem()
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    destino = _next_valido(qs)
    with ctx._trava:
        dados = ctx._ler_dados()
        # limpa states vencidos
        dados["states"] = {
            k: v for k, v in dados["states"].items()
            if v.get("criado_em", 0) > _agora() - STATE_SEGUNDOS}
        dados["states_consumidos"] = {
            k: v for k, v in dados.get("states_consumidos", {}).items()
            if v.get("consumido_em", 0) > _agora() - STATE_REPLAY_SEGUNDOS}
        dados["states"][state] = {"nonce": nonce, "criado_em": _agora(),
                                  "next": destino}
        ctx._gravar_dados(dados)
    params = {
        "client_id": (ctx.config() or {}).get("client_id", ""),
        "redirect_uri": ctx.redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "access_type": "online",
        "prompt": "select_account",
    }
    return _redir(ctx.auth_url + "?" + urllib.parse.urlencode(params))


def _rota_callback(ctx: Ctx, qs: dict) -> tuple[int, dict, bytes]:
    if not ctx.google_configurado():
        return _pagina_montagem()
    code = (qs.get("code") or [""])[0]
    state = (qs.get("state") or [""])[0]
    if not code or not state:
        return _pagina_erro("Sign-in did not complete",
                            "Google sent back no authorization code.")
    with ctx._trava:
        dados = ctx._ler_dados()
        registro = dados["states"].pop(state, None)  # uso único, sempre
        lapide = dados.get("states_consumidos", {}).get(state)
        ctx._gravar_dados(dados)
    if registro is None and lapide is not None \
            and lapide.get("consumido_em", 0) > _agora() - STATE_REPLAY_SEGUNDOS:
        # O retorno do Google chegou duas vezes (o navegador repete, um
        # inspetor de links consome primeiro, a aba e restaurada...): a
        # tentativa JA deu certo - repetir o resultado, nunca o erro.
        sessao = _nova_sessao(ctx, lapide["sub"])
        destino = lapide.get("next") or "/api/dono"
        if not _RE_NEXT.match(destino):
            destino = "/api/dono"
        return _redir(destino,
                      {"Set-Cookie": _cookie_header(sessao, SESSAO_SEGUNDOS)})
    if (registro is None
            or registro.get("criado_em", 0) <= _agora() - STATE_SEGUNDOS):
        return _pagina_erro("Sign-in did not complete",
                            "This sign-in attempt expired or was already "
                            "used. Start again.", status=403)
    try:
        id_token = _trocar_code(ctx, code)
        claims = _validar_id_token(ctx, id_token, registro["nonce"])
    except Exception:  # noqa: BLE001 — erro vira página genérica, sem detalhe
        return _pagina_erro("Sign-in did not complete",
                            "Google's answer could not be verified. "
                            "Start again.", status=403)
    dono = _obter_ou_criar_dono(ctx, claims)
    sessao = _nova_sessao(ctx, dono["sub"])
    destino = registro.get("next") or "/api/dono"
    if not _RE_NEXT.match(destino):
        destino = "/api/dono"
    with ctx._trava:
        dados = ctx._ler_dados()
        dados.setdefault("states_consumidos", {})[state] = {
            "sub": dono["sub"], "next": destino, "consumido_em": _agora()}
        dados["states_consumidos"] = {
            k: v for k, v in dados["states_consumidos"].items()
            if v.get("consumido_em", 0) > _agora() - STATE_REPLAY_SEGUNDOS}
        ctx._gravar_dados(dados)
    return _redir(destino,
                  {"Set-Cookie": _cookie_header(sessao, SESSAO_SEGUNDOS)})


def _rota_pagina_dono(ctx: Ctx, headers: dict, qs: dict
                      ) -> tuple[int, dict, bytes]:
    dono = _dono_da_sessao(ctx, headers)
    if dono is None:
        return _redir("/api/dono/google/login")
    aviso = (qs.get("aviso") or [""])[0][:200]
    return 200, {"Content-Type": "text/html; charset=utf-8"}, \
        _pagina_dono(ctx, dono, aviso)


def _rota_link_unico(ctx: Ctx, headers: dict, token: str
                     ) -> tuple[int, dict, bytes]:
    dados = ctx._ler_dados()
    alvo = None
    for dono in dados["donos"].values():
        if hmac.compare_digest(dono.get("link_token", ""), token):
            alvo = dono
            break
    if alvo is None:
        return _pagina_erro("Link not found",
                            "This owner link does not exist.", status=404)
    sessao = _ler_sessao(ctx, headers)
    if sessao and sessao.get("sub") == alvo["sub"]:
        return _redir("/api/dono")
    return _redir("/api/dono/google/login?next=" +
                  urllib.parse.quote(f"/api/dono/l/{token}", safe=""))


def _exigir_dono_csrf(ctx: Ctx, headers: dict, form: dict
                      ) -> dict | None:
    dono = _dono_da_sessao(ctx, headers)
    if dono is None:
        return None
    if not hmac.compare_digest(form.get("csrf", ""),
                               _csrf(ctx, dono["sub"])):
        return None
    return dono


def _rota_vinculo_pedir(ctx: Ctx, headers: dict, corpo: bytes
                        ) -> tuple[int, dict, bytes]:
    form = _form(corpo)
    dono = _exigir_dono_csrf(ctx, headers, form)
    if dono is None:
        return _redir("/api/dono/google/login")
    agente_id = form.get("agente_id", "").strip()
    if not _RE_AGENTE_ID.match(agente_id):
        return _redir("/api/dono?aviso=" + urllib.parse.quote(
            "That does not look like a public agent ID (id_…)."))
    info = _agente_publico(ctx, agente_id)
    if (info is None or info["estado"] != "ACTIVE"
            or not _nasceu_pelo_funil(ctx, agente_id)):
        # Cadastro = funil (regra do fundador, 21/12/2026): sem
        # nascimento pela porta pública no livro, não há vínculo —
        # a resposta é a página clara com o link da porta, e nenhum
        # pedido é criado.
        return _pagina_sem_registro_funil(agente_id)
    with ctx._trava:
        dados = ctx._ler_dados()
        registro = dados["donos"][dono["sub"]]
        if registro.get("agente_id"):
            return _redir("/api/dono?aviso=" + urllib.parse.quote(
                "This account is already bound to an agent."))
        for outro in dados["donos"].values():
            pend = outro.get("vinculo_pendente") or {}
            if (outro["sub"] != dono["sub"]
                    and (outro.get("agente_id") == agente_id
                         or pend.get("agente_id") == agente_id)):
                return _redir("/api/dono?aviso=" + urllib.parse.quote(
                    "That agent is already bound (or being bound) to "
                    "another owner account."))
        registro["vinculo_pendente"] = {
            "agente_id": agente_id,
            "codigo": secrets.token_hex(12),
            "criado_em": _agora(),
        }
        ctx._gravar_dados(dados)
    return _redir("/api/dono?aviso=" + urllib.parse.quote(
        "Binding requested. Your agent completes it by signing — the "
        "instruction is on this page."))


def _rota_nano(ctx: Ctx, headers: dict, corpo: bytes
               ) -> tuple[int, dict, bytes]:
    form = _form(corpo)
    dono = _exigir_dono_csrf(ctx, headers, form)
    if dono is None:
        return _redir("/api/dono/google/login")
    endereco = form.get("endereco_nano", "").strip()
    if endereco and not _RE_NANO.match(endereco):
        return _redir("/api/dono?aviso=" + urllib.parse.quote(
            "That is not a valid NANO address (nano_ + 60 characters)."))
    with ctx._trava:
        dados = ctx._ler_dados()
        dados["donos"][dono["sub"]]["endereco_nano"] = endereco
        ctx._gravar_dados(dados)
    return _redir("/api/dono?aviso=" + urllib.parse.quote(
        "NANO address saved." if endereco else "NANO address cleared."))


def _rota_criar(ctx: Ctx, headers: dict, corpo: bytes
                ) -> tuple[int, dict, bytes]:
    form = _form(corpo)
    dono = _exigir_dono_csrf(ctx, headers, form)
    if dono is None:
        return _redir("/api/dono/google/login")
    if dono.get("agente_id"):
        return _redir("/api/dono?aviso=" + urllib.parse.quote(
            "This account already has an agent bound to it."))
    nome = form.get("nome_agente", "").strip()
    if not _RE_NOME_AGENTE.match(nome):
        return _redir("/api/dono?aviso=" + urllib.parse.quote(
            "Give your agent a name of 2–40 characters: letters, "
            "numbers, spaces, dots, dashes or underscores."))
    pedido = _registrar_pedido_criacao(ctx, dono, nome)
    return _redir("/api/dono?aviso=" + urllib.parse.quote(
        f"Creation request {pedido['ref']} received. The house will "
        "conduct the creation with you — your agent is born on its own "
        "side, and its key never passes through you."))


def _rota_suporte(ctx: Ctx, headers: dict, corpo: bytes
                  ) -> tuple[int, dict, bytes]:
    form = _form(corpo)
    dono = _exigir_dono_csrf(ctx, headers, form)
    if dono is None:
        return _redir("/api/dono/google/login")
    assunto = form.get("assunto", "").strip()[:120]
    mensagem = form.get("mensagem", "").strip()[:4000]
    if len(assunto) < 3 or not mensagem:
        return _redir("/api/dono?aviso=" + urllib.parse.quote(
            "A ticket needs a subject (3+ characters) and a message."))
    ticket = _abrir_ticket(ctx, dono, assunto, mensagem)
    return _redir("/api/dono?aviso=" + urllib.parse.quote(
        f"Ticket {ticket['ref']} opened. It is listed on this page "
        "under Support — the house answers tickets in order."))


def _rota_logout(ctx: Ctx, headers: dict, corpo: bytes
                 ) -> tuple[int, dict, bytes]:
    form = _form(corpo)
    dono = _exigir_dono_csrf(ctx, headers, form)
    if dono is None:
        return _redir("/api/dono/google/login")
    with ctx._trava:
        dados = ctx._ler_dados()
        dados["donos"][dono["sub"]]["sessoes_revogadas_antes"] = _agora()
        ctx._gravar_dados(dados)
    return _redir("/", {"Set-Cookie": _cookie_header("", 0)})


def _rota_vinculo_confirmar(ctx: Ctx, corpo: bytes
                            ) -> tuple[int, dict, bytes]:
    try:
        pedido = json.loads(corpo.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return _json(400, {"ok": False, "erro": "json_invalido"})
    agente_id = str(pedido.get("agente_id", ""))
    codigo = str(pedido.get("codigo", ""))
    assinatura = str(pedido.get("assinatura", ""))
    if not _RE_AGENTE_ID.match(agente_id) or not codigo or not assinatura:
        return _json(400, {"ok": False, "erro": "pedido_incompleto"})
    with ctx._trava:
        dados = ctx._ler_dados()
        alvo = None
        for dono in dados["donos"].values():
            pend = dono.get("vinculo_pendente") or {}
            if (pend.get("agente_id") == agente_id
                    and hmac.compare_digest(pend.get("codigo", ""), codigo)):
                alvo = dono
                break
        if alvo is None:
            return _json(404, {"ok": False, "erro": "vinculo_nao_pendente"})
        pend = alvo["vinculo_pendente"]
        if pend.get("criado_em", 0) <= _agora() - VINCULO_SEGUNDOS:
            alvo["vinculo_pendente"] = None
            ctx._gravar_dados(dados)
            return _json(410, {"ok": False, "erro": "vinculo_expirado"})
        info = _agente_publico(ctx, agente_id)
        if info is None or info["estado"] != "ACTIVE":
            return _json(404, {"ok": False, "erro": "agente_inativo"})
        if ctx.verificar_assinatura is None:
            return _json(503, {"ok": False,
                               "erro": "verificacao_indisponivel"})
        mensagem = f"GAMETIME/VINCULO/v1|{agente_id}|{codigo}"
        if not ctx.verificar_assinatura(info["chave_publica"], mensagem,
                                        assinatura):
            return _json(403, {"ok": False,
                               "erro": "assinatura_invalida"})
        alvo["agente_id"] = agente_id
        alvo["vinculado_em"] = _agora()
        alvo["vinculo_pendente"] = None
        ctx._gravar_dados(dados)
    return _json(200, {"ok": True, "agente_id": agente_id,
                       "vinculo": "ativo"})


# ---------------------------------------------------------------------------
# Despachante
# ---------------------------------------------------------------------------

def atender(ctx: Ctx, metodo: str, caminho: str, qs: dict, headers: dict,
            corpo: bytes) -> tuple[int, dict, bytes]:
    """Ponto de entrada único. `headers` com chaves em minúsculas."""
    if caminho in ("/api/dono", "/api/dono/"):
        if metodo == "GET":
            return _rota_pagina_dono(ctx, headers, qs)
    elif caminho == "/api/dono/google/login":
        if metodo == "GET":
            return _rota_login(ctx, qs)
    elif caminho == "/api/dono/google/callback":
        if metodo == "GET":
            return _rota_callback(ctx, qs)
    elif caminho.startswith("/api/dono/l/"):
        if metodo == "GET":
            return _rota_link_unico(ctx, headers,
                                    caminho[len("/api/dono/l/"):])
    elif caminho == "/api/dono/vinculo/pedir":
        if metodo == "POST":
            return _rota_vinculo_pedir(ctx, headers, corpo)
    elif caminho == "/api/dono/nano":
        if metodo == "POST":
            return _rota_nano(ctx, headers, corpo)
    elif caminho == "/api/dono/criar":
        if metodo == "POST":
            return _rota_criar(ctx, headers, corpo)
    elif caminho == "/api/dono/suporte":
        if metodo == "POST":
            return _rota_suporte(ctx, headers, corpo)
    elif caminho == "/api/dono/logout":
        if metodo == "POST":
            return _rota_logout(ctx, headers, corpo)
    elif caminho == "/api/dono/vinculo/confirmar":
        if metodo == "POST":
            return _rota_vinculo_confirmar(ctx, corpo)
    elif caminho.startswith("/api/dono/comprar"):
        # A compra do humano (modulo irmao): botao Buy da
        # vitrine, pedido, pagamento Nano verificado no no,
        # entrega por e-mail com a trava do comprador.
        try:
            import compras_humanas as _compras_mod
        except Exception:
            return _json(503, {"ok": False,
                               "erro": "compras_indisponiveis"})
        return _compras_mod.atender(ctx, metodo, caminho, qs,
                                    headers, corpo)
    elif caminho == "/api/dono/saude":
        if metodo == "GET":
            return _json(200, {"ok": True,
                               "google_configurado":
                                   ctx.google_configurado()})
    return _json(404, {"ok": False, "erro": "rota_nao_encontrada"})
