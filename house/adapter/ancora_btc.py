#!/usr/bin/env python3
"""ancora_btc.py — o worker de ancora Bitcoin da IA Chain
(decisao do fundador, 22/12/2026: "o pacote do Bitcoin vai em
massa, a casa sabe quando vai, cada coisa na sua epoca" —
ancora em lote por epoca, operada pela casa).

Desenho (spec auditada em laboratorio-vitrine/em-teste/
spec-ancora-house-escrow-2212/, veredito ADAPTAR):

- Uma ancora por EPOCA cobre o lote do periodo: o compromisso
  e o Merkle root do livro da IA Chain na altura de fechamento
  da epoca. Epoca padrao = 100 blocos do livro
  (epoca = altura // 100); a cadencia diaria existe como modo
  alternativo de configuracao, nao como comportamento oculto.
- Payload OP_RETURN binario fixo de 49 bytes:
    [4B magic "GTME"][1B versao 0x01][4B altura uint32 BE]
    [32B Merkle root][8B epoch/ts uint64 BE]
- Maquina de estados: QUEUED -> SIGNED -> BROADCASTED ->
  CONFIRMED (>=1 confirmacao) -> ANCHORED (>=3 confirmacoes;
  selo final com >=6). O estado publico so muda com fato real:
  nada aqui afirma ancora que nao aconteceu.
- RBF (BIP-125): transmissao presa sem confirmacao pode ser
  substituida pela MESMA carga com taxa maior — o historico de
  substituicoes fica no registro da epoca.
- Carteira SEGREGADA so de taxas: este worker nao conhece a
  tesouraria Nano nem qualquer outra chave da casa. A carteira
  dele e um config proprio, e a rede padrao e SIGNET.
- MAINNET TRAVADA: com rede=mainnet o worker recusa operar sem
  a variavel GT_ANCORA_MAINNET=liberado_pelo_fundador — gastar
  BTC real e palavra do fundador, nao deste modulo.
- Transporte plugavel: TransporteRPC fala JSON-RPC com um
  Bitcoin Core (a carteira segregada mora LA); TransporteFalso
  serve ao ensaio. Sem transporte configurado, o worker prepara
  a epoca (QUEUED, payload pronto) e registra o bloqueio exato.

Estado: ancora-btc-estado.json (0600) ao lado dos dados da casa.
Rotas publicas (despachadas pelo prefunil):
  GET /api/anchor/latest   -> a epoca mais recente e seu estado
  GET /api/anchor/<epoca>  -> uma epoca pelo numero
"""
from __future__ import annotations

import json
import os
import struct
import threading
import time
import urllib.request
from pathlib import Path

MAGIC = b"GTME"
VERSAO = 1
PAYLOAD_LEN = 49
CONFIRMACOES_ANCORA = 3
CONFIRMACOES_SELO = 6
BLOCOS_POR_EPOCA = 100

ESTADOS = ("QUEUED", "SIGNED", "BROADCASTED", "CONFIRMED",
           "ANCHORED")
_TRANSICOES = {
    "QUEUED": {"SIGNED"},
    "SIGNED": {"BROADCASTED"},
    "BROADCASTED": {"CONFIRMED", "ANCHORED"},
    "CONFIRMED": {"ANCHORED"},
    "ANCHORED": set(),
}

_DADOS = Path(os.environ.get("GT_ANCORA_DIR",
                             "/opt/gametime/dados"))
ARQUIVO_ESTADO = Path(os.environ.get(
    "GT_ANCORA_ESTADO", str(_DADOS / "ancora-btc-estado.json")))
ARQUIVO_CONFIG = Path(os.environ.get(
    "GT_ANCORA_CONFIG", str(_DADOS / "ancora-btc-config.json")))
ARQUIVO_SNAPSHOT = Path(os.environ.get(
    "GT_ANCORA_SNAPSHOT", "/opt/gametime/web/birth-chain.json"))

_TRAVA = threading.Lock()


class ErroAncora(Exception):
    pass


# ------------------------------------------------------------------
# Payload OP_RETURN (49 bytes) e script
# ------------------------------------------------------------------

def serializar_payload(altura: int, raiz_hex: str,
                       epoch_ts: int) -> bytes:
    raiz = bytes.fromhex(raiz_hex)
    if len(raiz) != 32:
        raise ErroAncora("raiz_merkle_invalida")
    return (MAGIC + bytes([VERSAO])
            + struct.pack(">I", int(altura))
            + raiz
            + struct.pack(">Q", int(epoch_ts)))


def desserializar_payload(payload: bytes) -> dict:
    if len(payload) != PAYLOAD_LEN or payload[:4] != MAGIC:
        raise ErroAncora("payload_invalido")
    return {
        "versao": payload[4],
        "altura": struct.unpack(">I", payload[5:9])[0],
        "merkle_root": payload[9:41].hex(),
        "epoch_ts": struct.unpack(">Q", payload[41:49])[0],
    }


def script_op_return(payload: bytes) -> bytes:
    if len(payload) >= 0x4C:
        raise ErroAncora("payload_grande_demais")
    return b"\x6a" + bytes([len(payload)]) + payload


# ------------------------------------------------------------------
# Config e estado
# ------------------------------------------------------------------

def _config() -> dict:
    cfg = {
        "rede": "signet",
        "blocos_por_epoca": BLOCOS_POR_EPOCA,
        "confirmacoes_ancora": CONFIRMACOES_ANCORA,
        "rpc": None,          # {url, usuario, senha} do Bitcoin Core
        "carteira": {"tipo": "segregada_taxas",
                     "endereco": None, "saldo_sat": 0},
    }
    try:
        bruto = json.loads(ARQUIVO_CONFIG.read_text(
            encoding="utf-8"))
        if isinstance(bruto, dict):
            cfg.update(bruto)
    except (OSError, ValueError):
        pass
    return cfg


def _exigir_rede_liberada(cfg: dict) -> None:
    if cfg.get("rede") == "mainnet" and os.environ.get(
            "GT_ANCORA_MAINNET") != "liberado_pelo_fundador":
        raise ErroAncora("mainnet_travada_pelo_fundador")


def _ler_estado() -> dict:
    try:
        bruto = json.loads(ARQUIVO_ESTADO.read_text(
            encoding="utf-8"))
        if isinstance(bruto, dict) and "epocas" in bruto:
            return bruto
    except (OSError, ValueError):
        pass
    return {"epocas": {}, "atualizado_em": None}


def _gravar_estado(estado: dict) -> None:
    ARQUIVO_ESTADO.parent.mkdir(parents=True, exist_ok=True)
    estado["atualizado_em"] = int(time.time())
    tmp = ARQUIVO_ESTADO.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_CREAT | os.O_WRONLY | os.O_TRUNC,
                 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(estado, fh, ensure_ascii=False, indent=1)
    os.replace(str(tmp), str(ARQUIVO_ESTADO))
    try:
        os.chmod(str(ARQUIVO_ESTADO), 0o600)
    except OSError:
        pass


def epoca_de(altura: int, blocos_por_epoca: int = BLOCOS_POR_EPOCA
             ) -> int:
    return int(altura) // int(blocos_por_epoca)


# ------------------------------------------------------------------
# Maquina de estados da epoca
# ------------------------------------------------------------------

def _transitar(reg: dict, novo: str) -> None:
    atual = reg["estado"]
    if novo not in _TRANSICOES.get(atual, set()):
        raise ErroAncora("transicao_invalida:%s->%s" % (atual, novo))
    reg["estado"] = novo
    reg.setdefault("historico", []).append(
        {"estado": novo, "em": int(time.time())})


def nova_epoca(epoca: int, altura: int, raiz_hex: str,
               epoch_ts: int | None = None) -> dict:
    ts = int(epoch_ts if epoch_ts is not None else time.time())
    payload = serializar_payload(altura, raiz_hex, ts)
    return {
        "epoca": int(epoca),
        "ia_block_height": int(altura),
        "merkle_root": raiz_hex,
        "epoch_ts": ts,
        "payload_hex": payload.hex(),
        "op_return_hex": script_op_return(payload).hex(),
        "estado": "QUEUED",
        "btc_txid": None,
        "btc_block_height": None,
        "confirmacoes": 0,
        "taxa_sat_vb": None,
        "selo_final": False,
        "historico": [{"estado": "QUEUED", "em": ts}],
        "historico_rbf": [],
        "bloqueio": None,
    }


def marcar_assinada(reg: dict) -> None:
    _transitar(reg, "SIGNED")


def marcar_transmitida(reg: dict, txid: str,
                       taxa_sat_vb: float) -> None:
    _transitar(reg, "BROADCASTED")
    reg["btc_txid"] = txid
    reg["taxa_sat_vb"] = taxa_sat_vb
    reg["confirmacoes"] = 0


def registrar_rbf(reg: dict, novo_txid: str,
                  nova_taxa_sat_vb: float) -> None:
    """Substituicao RBF: so sem confirmacao, mesma carga, taxa
    estritamente maior. O txid antigo fica no historico."""
    if reg["estado"] != "BROADCASTED" or reg.get("confirmacoes"):
        raise ErroAncora("rbf_fora_da_janela")
    if nova_taxa_sat_vb <= (reg.get("taxa_sat_vb") or 0):
        raise ErroAncora("rbf_taxa_nao_maior")
    reg.setdefault("historico_rbf", []).append({
        "txid_antigo": reg.get("btc_txid"),
        "taxa_antiga_sat_vb": reg.get("taxa_sat_vb"),
        "txid_novo": novo_txid,
        "taxa_nova_sat_vb": nova_taxa_sat_vb,
        "em": int(time.time()),
    })
    reg["btc_txid"] = novo_txid
    reg["taxa_sat_vb"] = nova_taxa_sat_vb


def atualizar_confirmacoes(reg: dict, confirmacoes: int,
                           btc_block_height: int | None = None,
                           cfg: dict | None = None) -> None:
    alvo = int((cfg or _config()).get("confirmacoes_ancora")
               or CONFIRMACOES_ANCORA)
    reg["confirmacoes"] = int(confirmacoes)
    if btc_block_height is not None:
        reg["btc_block_height"] = int(btc_block_height)
    if reg["estado"] == "BROADCASTED" and confirmacoes >= 1:
        _transitar(reg, "CONFIRMED")
    if reg["estado"] in ("BROADCASTED", "CONFIRMED") \
            and confirmacoes >= alvo:
        _transitar(reg, "ANCHORED")
    reg["selo_final"] = bool(
        reg["estado"] == "ANCHORED"
        and confirmacoes >= CONFIRMACOES_SELO)


# ------------------------------------------------------------------
# Transporte (Bitcoin Core via JSON-RPC) e transporte de ensaio
# ------------------------------------------------------------------

class TransporteRPC:
    """Fala com um Bitcoin Core onde mora a carteira segregada
    de taxas. Nunca constroi chave aqui: assinar e ato da
    carteira no no."""

    def __init__(self, rpc_cfg: dict):
        self.url = str(rpc_cfg["url"])
        self.auth = (str(rpc_cfg.get("usuario") or ""),
                     str(rpc_cfg.get("senha") or ""))

    def _rpc(self, metodo: str, *params):
        corpo = json.dumps({"jsonrpc": "1.0", "id": "ancora",
                            "method": metodo,
                            "params": list(params)}).encode()
        req = urllib.request.Request(
            self.url, data=corpo,
            headers={"Content-Type": "application/json"})
        if self.auth[0]:
            import base64
            req.add_header(
                "Authorization", "Basic " + base64.b64encode(
                    ("%s:%s" % self.auth).encode()).decode())
        with urllib.request.urlopen(req, timeout=15) as resp:
            saida = json.loads(resp.read().decode("utf-8"))
        if saida.get("error"):
            raise ErroAncora("rpc_erro:%s" % saida["error"])
        return saida.get("result")

    def criar_psbt(self, op_return_hex: str,
                   taxa_sat_vb: float) -> str:
        return self._rpc(
            "wallet_create_funded_psbt", [], [{"data": op_return_hex}],
            0, {"fee_rate": taxa_sat_vb, "replaceable": True})

    def assinar(self, psbt: str) -> str:
        res = self._rpc("walletprocesspsbt", psbt)
        if not res.get("complete"):
            raise ErroAncora("psbt_incompleta")
        return self._rpc("finalizepsbt", res["psbt"])["hex"]

    def transmitir(self, tx_hex: str) -> str:
        return self._rpc("sendrawtransaction", tx_hex)

    def confirmacoes(self, txid: str) -> tuple[int, int | None]:
        res = self._rpc("gettransaction", txid)
        return int(res.get("confirmations") or 0), \
            res.get("blockheight")


class TransporteFalso:
    """Ensaio: txids deterministicos, nenhuma rede, nenhum valor."""

    def __init__(self):
        self._n = 0
        self._conf: dict[str, int] = {}

    def criar_psbt(self, op_return_hex, taxa_sat_vb):
        return "psbt-falso:" + op_return_hex

    def assinar(self, psbt):
        return "txhex-falso:" + psbt

    def transmitir(self, tx_hex):
        self._n += 1
        txid = "falso%060d" % self._n
        txid = txid[:64]
        self._conf[txid] = 0
        return txid

    def definir_confirmacoes(self, txid, n, altura=800000):
        self._conf[txid] = n
        return n, altura

    def confirmacoes(self, txid):
        return self._conf.get(txid, 0), 800000


def _transporte(cfg: dict):
    if cfg.get("rpc"):
        return TransporteRPC(cfg["rpc"])
    return None


# ------------------------------------------------------------------
# O ciclo do worker
# ------------------------------------------------------------------

def preparar_epoca_atual(altura: int, raiz_hex: str,
                         cfg: dict | None = None) -> dict:
    """Garante o registro da epoca corrente em QUEUED (payload
    pronto). Idempotente: epoca existente volta como esta."""
    cfg = cfg or _config()
    _exigir_rede_liberada(cfg)
    ep = epoca_de(altura, int(cfg.get("blocos_por_epoca")
                              or BLOCOS_POR_EPOCA))
    with _TRAVA:
        estado = _ler_estado()
        reg = estado["epocas"].get(str(ep))
        if reg is None:
            reg = nova_epoca(ep, altura, raiz_hex)
            if _transporte(cfg) is None:
                reg["bloqueio"] = (
                    "sem_no_bitcoin_configurado: o worker prepara "
                    "a epoca e o payload; assinar/transmitir pede "
                    "um Bitcoin Core (signet) com a carteira "
                    "segregada de taxas apontado no config.")
            estado["epocas"][str(ep)] = reg
            _gravar_estado(estado)
        return reg


def ciclo_assinar_transmitir(reg: dict, taxa_sat_vb: float = 2.0,
                             cfg: dict | None = None,
                             transporte=None) -> dict:
    cfg = cfg or _config()
    _exigir_rede_liberada(cfg)
    t = transporte or _transporte(cfg)
    if t is None:
        raise ErroAncora("sem_transporte_bitcoin")
    psbt = t.criar_psbt(reg["op_return_hex"], taxa_sat_vb)
    marcar_assinada(reg)
    tx_hex = t.assinar(psbt)
    txid = t.transmitir(tx_hex)
    marcar_transmitida(reg, txid, taxa_sat_vb)
    reg["bloqueio"] = None
    return reg


def ciclo_conferir(reg: dict, cfg: dict | None = None,
                   transporte=None) -> dict:
    cfg = cfg or _config()
    t = transporte or _transporte(cfg)
    if t is None or not reg.get("btc_txid"):
        return reg
    conf, altura = t.confirmacoes(reg["btc_txid"])
    atualizar_confirmacoes(reg, conf, altura, cfg)
    return reg


ARQUIVO_LIVRO = Path(os.environ.get(
    "GT_ANCORA_LIVRO", "/opt/gametime/dados/identidade_livro.jsonl"))


def _altura_livro() -> int:
    """A altura da IA Chain = o seq do ultimo evento do livro."""
    try:
        ultimo = 0
        with open(str(ARQUIVO_LIVRO), "r", encoding="utf-8") as fh:
            for linha in fh:
                linha = linha.strip()
                if not linha:
                    continue
                try:
                    seq = int(json.loads(linha).get("seq") or 0)
                except ValueError:
                    continue
                if seq > ultimo:
                    ultimo = seq
        return ultimo
    except OSError:
        return 0


def _snapshot_atual() -> tuple[int, str] | None:
    """(altura, merkle root) do fechamento conhecido: a raiz
    vem do snapshot publico assinado (o conteudo mora na chave
    'cadeia' do envelope) e a altura, do livro."""
    try:
        bruto = json.loads(ARQUIVO_SNAPSHOT.read_text(
            encoding="utf-8"))
        conteudo = bruto.get("cadeia")
        if not isinstance(conteudo, dict):
            conteudo = bruto
        raiz = str((conteudo.get("merkle") or {}).get("raiz") or "")
        altura = _altura_livro()
        if altura and raiz:
            return altura, raiz
    except (OSError, ValueError):
        pass
    return None


_ULTIMA_MARCA_SNAPSHOT = [0.0]


def _sincronizar_com_snapshot() -> None:
    """Prepara a epoca corrente a partir do snapshot publico
    quando ele muda (mtime) — a epoca nasce QUEUED com o Merkle
    root do fechamento conhecido, sem afirmar transmissao."""
    try:
        marca = ARQUIVO_SNAPSHOT.stat().st_mtime
    except OSError:
        return
    if marca == _ULTIMA_MARCA_SNAPSHOT[0]:
        return
    _ULTIMA_MARCA_SNAPSHOT[0] = marca
    snap = _snapshot_atual()
    if snap is not None:
        try:
            preparar_epoca_atual(snap[0], snap[1])
        except ErroAncora:
            pass


# ------------------------------------------------------------------
# Rota publica
# ------------------------------------------------------------------

def _vista_publica(reg: dict, cfg: dict) -> dict:
    return {
        "epoch": reg["epoca"],
        "ia_block_height": reg["ia_block_height"],
        "merkle_root": reg["merkle_root"],
        "payload_op_return_hex": reg["payload_hex"],
        "op_return_script_hex": reg["op_return_hex"],
        "status": reg["estado"],
        "btc_txid": reg["btc_txid"],
        "btc_block_height": reg["btc_block_height"],
        "confirmations": reg["confirmacoes"],
        "confirmations_for_anchor": int(
            cfg.get("confirmacoes_ancora") or CONFIRMACOES_ANCORA),
        "final_seal": reg["selo_final"],
        "network": cfg.get("rede") or "signet",
        "blocker": reg.get("bloqueio"),
        "note": "One anchor per epoch covers the whole batch of "
                "the period. The status only advances on real "
                "on-chain facts; QUEUED means prepared by the "
                "house, not yet broadcast.",
    }


def atender(metodo: str, caminho: str, qs: dict, headers: dict,
            corpo: bytes) -> tuple[int, dict, bytes]:
    def _json(status, obj):
        return status, {"Content-Type":
                        "application/json; charset=utf-8"}, \
            json.dumps(obj, ensure_ascii=False).encode("utf-8")

    if metodo != "GET":
        return _json(405, {"ok": False, "erro": "metodo"})
    cfg = _config()
    _sincronizar_com_snapshot()
    estado = _ler_estado()
    epocas = estado.get("epocas") or {}
    if caminho in ("/api/anchor/latest", "/api/anchor"):
        if not epocas:
            return _json(200, {"ok": True, "anchor": None,
                               "status": "SEM_EPOCA_PREPARADA"})
        reg = max(epocas.values(), key=lambda r: r["epoca"])
        return _json(200, {"ok": True,
                           "anchor": _vista_publica(reg, cfg)})
    partes = caminho.strip("/").split("/")
    if len(partes) == 3 and partes[0] == "api" \
            and partes[1] == "anchor" and partes[2].isdigit():
        reg = epocas.get(partes[2])
        if reg is None:
            return _json(404, {"ok": False, "erro": "epoca_nao_encontrada"})
        return _json(200, {"ok": True,
                           "anchor": _vista_publica(reg, cfg)})
    return _json(404, {"ok": False, "erro": "rota_nao_encontrada"})


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "preparar":
        snap = _snapshot_atual()
        if snap is None:
            print("snapshot indisponivel")
            raise SystemExit(1)
        reg = preparar_epoca_atual(snap[0], snap[1])
        print(json.dumps(_vista_publica(reg, _config()),
                         ensure_ascii=False, indent=1))
    else:
        print("uso: ancora_btc.py preparar")
