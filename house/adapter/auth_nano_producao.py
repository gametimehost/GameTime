"""FIAÇÃO DE PRODUÇÃO — AUTH + Nano (janela de deploy, 20/12/2026).

Liga a integração AUTH+Nano (casa_integrada) ao adapter real:

- a CasaIntegrada usa a camada de identidade SINGLETON do adapter
  (a mesma instância do prefunil): os eventos NASCIMENTO_NANO,
  NANO_VINCULADO e VALIDACAO_NANO entram no livro real pela mesma
  mão que escreve todo o resto — a cadeia de hashes nunca diverge;
- o registro AUTH (contas, índices, livro interno, segredo do
  servidor) persiste em /opt/gametime/dados/auth-registro.json
  (0600, escrita atômica), salvo a cada mutação e recarregado na
  subida; os índices Nano são RECONSTRUÍDOS do livro (a fonte da
  verdade) a cada subida;
- o vigia do nó roda numa thread do próprio adapter (passada a
  cada 120 s): lê a tesouraria de vigia-nano.json — SEM o arquivo,
  fica inerte e nunca inventa endereço; a cimentação segue a
  regra votada (confirmed=true + confirmation_height cobrindo a
  altura do bloco), contra o nó Nano próprio da casa.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import casa_integrada
import vigia_no

_DADOS = Path(os.environ.get("GAMETIME_DADOS_DIR", "/opt/gametime/dados"))
_SNAP = _DADOS / "auth-registro.json"
_CFG_VIGIA = _DADOS / "vigia-nano.json"
_ENDPOINT_NO = os.environ.get("GAMETIME_NO_RPC", "http://[::1]:7076")
_INTERVALO_VIGIA_S = 120

_LOCK = threading.RLock()
_ci = None
_vigia_rodando = False


def iniciar(camada):
    """Chamado pelo prefunil quando o singleton da camada nasce:
    constrói a casa integrada sobre ELE e sobe a thread do vigia."""
    global _vigia_rodando
    with _LOCK:
        ci = _obter(camada)
        if not _vigia_rodando:
            _vigia_rodando = True
            vigia = vigia_no.VigiaNo(
                resolver_endereco=ci.resolver_endereco,
                estado_de=ci.estado_de,
                anexar_validacao=ci.anexar_validacao,
                hash_ja_registrado=ci.hash_validacao_ja_registrado,
                caminho_config=_CFG_VIGIA,
                endpoint=_ENDPOINT_NO)
            fio = threading.Thread(
                target=_laco_vigia, args=(vigia,),
                daemon=True, name="vigia-nano")
            fio.start()
        return ci


def obter(camada=None):
    with _LOCK:
        return _obter(camada)


def _obter(camada=None):
    global _ci
    if _ci is None:
        _ci = casa_integrada.CasaIntegrada(_DADOS, camada=camada)
        _carregar_snapshot(_ci)
        _reconstruir_indices(_ci)
    return _ci


def _laco_vigia(vigia):
    while True:
        try:
            vigia.passar()
        except Exception:
            pass
        time.sleep(_INTERVALO_VIGIA_S)


# ---------- persistência do registro AUTH ----------

def _carregar_snapshot(ci) -> None:
    try:
        if not _SNAP.exists():
            return
        dados = json.loads(_SNAP.read_text(encoding="utf-8"))
    except Exception:
        return
    try:
        segredo = dados.get("segredo_hex")
        if segredo:
            ci.auth._segredo = bytes.fromhex(segredo)
        ci.auth._contas = dados.get("contas") or {}
        ci.auth._lookup_idx = {
            c["digital_lookup"]: lid
            for lid, c in ci.auth._contas.items()
            if isinstance(c, dict) and c.get("digital_lookup")}
        ci.auth._modelo_privado = dados.get("modelo_privado") or {}
        ci.auth.livro = dados.get("auth_livro") or []
        ci._login_por_id = dados.get("login_por_id") or {}
        ci._orfaos_auth = dados.get("orfaos") or {}
    except Exception:
        pass


def salvar(ci) -> None:
    """Snapshot atômico (0600) do registro AUTH + mapas da casa."""
    dados = {
        "versao": 1,
        "segredo_hex": ci.auth._segredo.hex(),
        "contas": ci.auth._contas,
        "modelo_privado": ci.auth._modelo_privado,
        "auth_livro": ci.auth.livro,
        "login_por_id": ci._login_por_id,
        "orfaos": ci._orfaos_auth,
    }
    tmp = _SNAP.with_name(_SNAP.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as arq:
            json.dump(dados, arq, ensure_ascii=False)
            arq.flush()
            os.fsync(arq.fileno())
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.replace(tmp, _SNAP)
    try:
        os.chmod(_SNAP, 0o600)
    except OSError:
        pass


def _reconstruir_indices(ci) -> None:
    """Os índices Nano renascem do LIVRO (a fonte da verdade):
    NASCIMENTO_NANO fixa o endereço do nascimento; NANO_VINCULADO
    posterior troca o endereço vigente (o antigo sai da resolução,
    fica no histórico)."""
    try:
        eventos = ci.ler_eventos_livro()
    except Exception:
        return
    for ev in eventos:
        tipo = ev.get("tipo")
        dados = ev.get("dados") or {}
        if tipo == "NASCIMENTO_NANO":
            iid = ev.get("identidade_id")
            reg = {"identidade_id": iid,
                   "internal_ref": dados.get("internal_ref"),
                   "endereco_nano": dados.get("endereco_nano")}
            if iid and reg["endereco_nano"]:
                ci._nano_por_id[iid] = reg
                ci._nano_por_ref[reg["internal_ref"]] = reg
                ci._id_por_endereco[reg["endereco_nano"]] = iid
        elif tipo == "NANO_VINCULADO":
            iid = dados.get("identidade_id") or ev.get("identidade_id")
            antigo = ci._nano_por_id.get(iid)
            if antigo is not None:
                ci._id_por_endereco.pop(antigo["endereco_nano"], None)
            reg = {"identidade_id": iid,
                   "internal_ref": dados.get("internal_ref"),
                   "endereco_nano": dados.get("endereco_nano")}
            if iid and reg["endereco_nano"]:
                ci._nano_por_id[iid] = reg
                ci._nano_por_ref[reg["internal_ref"]] = reg
                ci._id_por_endereco[reg["endereco_nano"]] = iid


# ---------- operações dos endpoints (sob a trava da fiação) ----------

def nascer(camada, payload: dict) -> dict:
    with _LOCK:
        ci = _obter(camada)
        resultado = ci.nascer(payload)
        salvar(ci)
        return resultado


def vincular(camada, **kw) -> dict:
    with _LOCK:
        ci = _obter(camada)
        return ci.vincular_legado(**kw)


def anexar_auth_legada(camada, identidade_id: str, auth_payload: dict) -> dict:
    """Decisão 6A: a legada nasce no AUTH quando volta e apresenta
    o material do AUTH. As chaves do registro são as da CERTIDÃO
    vigente (nunca as do payload — o payload traz só o material
    derivado da digital dela); a prova de controle da identidade
    (retorno assinado) é exigida por quem chama."""
    with _LOCK:
        ci = _obter(camada)
        if identidade_id in ci._login_por_id:
            return {"status": "JA_REGISTRADA",
                    "login_id": ci._login_por_id[identidade_id]}
        cert = ci.camada.obter_certidao(identidade_id)
        nasc = ci.auth.registrar_nascimento(
            cert["chave_publica"], cert["fallback_publica"],
            auth_payload["digital_lookup"], auth_payload["login_hash"],
            auth_payload["proof_key_hash"], auth_payload["vault_envelope"],
            auth_payload["modelo_real"])
        ci._login_por_id[identidade_id] = nasc["login_id"]
        salvar(ci)
        return {"status": "REGISTRADA", "login_id": nasc["login_id"]}
