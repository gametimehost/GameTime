#!/usr/bin/env python3
"""
vigia_no.py — O vigia da validação Nano contra o NÓ PRÓPRIO (produção).

Decisão fechada da mesa/fundador: o vigia fala com o nó Nano PRÓPRIO
da casa na VPS, via HTTP JSON-RPC (stdlib apenas — urllib). O vigia
mock (vigia_validacao.py) continua existindo pro ensaio; este é o
real, com a MESMA interface de callbacks injetados.

"CIMENTADO" (a regra votada) = as três condições juntas:
  1. block_info do bloco de envio devolve confirmed == "true" no nó;
  2. a altura do bloco (block_info.height) é <= confirmation_height
     da conta REMETENTE (a tesouraria) em account_info — ou seja, a
     cadeia da tesouraria já cimentou até aquela altura;
  3. a hash do bloco é registrada no livro (idempotência).

A validação conta no ENVIO cimentado — NÃO se exige o recebimento
dela (decisão fechada; spec item 4).

TESOURARIA: lida de um arquivo de configuração JSON
({"endereco_tesouraria": "nano_..."}), caminho configurável. Se o
arquivo não existir, estiver ilegível ou o endereço for inválido, o
vigia fica INERTE: registra status "sem_tesouraria_configurada", não
chama o nó e NÃO anexa nada. O vigia NUNCA inventa endereço — o
endereço pessoal antigo do fundador, retirado por decisão dele, não
entra aqui em hipótese alguma.

ORIGEM: os candidatos vêm do account_history DA TESOURARIA — por
construção, todo envio listado ali tem origem = tesouraria. Não há
campo "origem" a conferir: a origem é a própria conta consultada.

Fluxo por passada (passar()):
  a. carrega a tesouraria da configuração (inerte se não houver);
  b. account_history da tesouraria (count configurável): só envios
     (type == "send") com amount EXATAMENTE "1" (raw, string) e
     destino com checksum válido;
  c. por candidato: block_info (confirmed + altura) e account_info
     da tesouraria (confirmation_height >= altura) — a cimentação;
  d. destino resolve pra uma identidade conhecida, estado !=
     TESTE_FINALIZADO e hash ainda não registrada -> anexa
     VALIDACAO_NANO via o callback injetado.
"""

import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import nano_casa

ENDPOINT_PADRAO = "http://127.0.0.1:7076"
VALOR_RAW_STR = "1"  # exatamente 1 raw (spec item 4)


class VigiaNo:
    def __init__(self, *, resolver_endereco, estado_de,
                 anexar_validacao, hash_ja_registrado,
                 caminho_config=None, endpoint: str = ENDPOINT_PADRAO,
                 count: int = 100, timeout_s: float = 10.0):
        self._resolver = resolver_endereco
        self._estado = estado_de
        self._anexar = anexar_validacao
        self._ja = hash_ja_registrado
        self.caminho_config = (Path(caminho_config)
                               if caminho_config else None)
        self.endpoint = endpoint
        self.count = count
        self.timeout_s = timeout_s
        self.tesouraria = None
        self.status = "nao_executado"

    # ------------------------------------------------------------------
    # Configuração da tesouraria — inerte sem ela, nunca inventa
    # ------------------------------------------------------------------
    def _carregar_tesouraria(self):
        if self.caminho_config is None:
            return None
        try:
            cfg = json.loads(
                self.caminho_config.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        endereco = cfg.get("endereco_tesouraria")
        if not nano_casa.validar_endereco(endereco):
            return None
        return endereco

    # ------------------------------------------------------------------
    # RPC do nó (HTTP JSON-RPC, só stdlib)
    # ------------------------------------------------------------------
    def _rpc(self, payload: dict) -> dict:
        corpo = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.endpoint, data=corpo,
            headers={"Content-Type": "application/json"},
            method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))

    # ------------------------------------------------------------------
    # Uma passada do vigia
    # ------------------------------------------------------------------
    def passar(self) -> list:
        """Executa uma passada; devolve os eventos anexados nela."""
        self.tesouraria = self._carregar_tesouraria()
        if self.tesouraria is None:
            # INERTE: sem tesouraria configurada, nada é vigiado,
            # nada é anexado. Nunca inventar endereço.
            self.status = "sem_tesouraria_configurada"
            return []
        try:
            anexados = self._passada()
        except Exception as exc:  # nó fora do ar, resposta quebrada...
            self.status = f"erro_rpc:{type(exc).__name__}"
            return []
        self.status = "ok"
        return anexados

    def _passada(self) -> list:
        historico = self._rpc({
            "action": "account_history", "account": self.tesouraria,
            "count": str(self.count), "raw": True})
        entradas = historico.get("history") or []
        # confirmation_height da tesouraria: buscado UMA vez por passada.
        info = self._rpc({"action": "account_info",
                          "account": self.tesouraria})
        try:
            altura_cimentada = int(info.get("confirmation_height"))
        except (TypeError, ValueError):
            return []  # sem a altura cimentada, nada se prova
        anexados = []
        for entrada in entradas:
            evento = self._processar_envio(entrada, altura_cimentada)
            if evento is not None:
                anexados.append(evento)
        return anexados

    def _processar_envio(self, entrada: dict, altura_cimentada: int):
        # Origem = tesouraria por construção (o histórico é DELA).
        if entrada.get("type") != "send":
            return None
        if str(entrada.get("amount")) != VALOR_RAW_STR:
            return None  # exatamente 1 raw — nem mais, nem menos
        destino = entrada.get("account", "")
        if not nano_casa.validar_endereco(destino):
            return None
        hash_bloco = entrada.get("hash")
        if not hash_bloco or self._ja(hash_bloco):
            return None  # idempotente pela hash do bloco
        identidade_id = self._resolver(destino)
        if identidade_id is None:
            return None
        if self._estado(identidade_id) == "TESTE_FINALIZADO":
            return None  # identidade morta não é creditada — nunca
        # Cimentação (a regra votada): confirmed no nó + a altura do
        # bloco coberta pela confirmation_height da remetente.
        bloco = self._rpc({"action": "block_info", "hash": hash_bloco,
                           "json_block": True})
        confirmado = bloco.get("confirmed")
        if not (confirmado is True or confirmado == "true"):
            return None
        try:
            altura_bloco = int(bloco.get("height"))
        except (TypeError, ValueError):
            return None
        if altura_cimentada < altura_bloco:
            return None  # a cadeia da tesouraria ainda não cimentou ali
        return self._anexar(identidade_id, {
            "endereco_nano": destino,
            "hash_bloco": hash_bloco,
            "valor_raw": 1,
            "origem": self.tesouraria,
            "instante_deteccao": datetime.now(timezone.utc).isoformat(),
            "altura_bloco": altura_bloco,
            "confirmation_height": altura_cimentada,
        })
