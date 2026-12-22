#!/usr/bin/env python3
"""
vigia_validacao.py — O vigia da validação Nano (laboratório, FEED MOCK).

Spec Nano item 4: o fundador envia exatamente 1 raw da tesouraria dele
pro endereço registrado dela; quando o envio está CIMENTADO, a casa
anexa ao livro o evento VALIDACAO_NANO — idempotente pela hash do bloco.

Aqui NÃO há rede: o feed é uma lista de blocos simulados. As réguas são
as da spec, sem afrouxar:

  - bloco não cimentado            -> ignorado (ainda não é fato)
  - valor != 1 raw                 -> ignorado
  - origem != tesouraria           -> ignorado
  - destino sem identidade         -> ignorado
  - identidade TESTE_FINALIZADO    -> ignorado (a casa nunca credita
                                      identidade morta — spec item 7)
  - hash já registrada             -> ignorado (idempotência: replay
                                      do mesmo feed anexa ZERO eventos)

As dependências (resolver endereço, estado, anexar, idempotência) são
injetadas — no ensaio, vêm da CasaIntegrada e o evento cai no livro
encadeado de produção; em produção, virão do nó/explorador escolhido
(ponto aberto nº 3 da spec) e do mesmo livro.
"""

import nano_casa

VALOR_RAW = nano_casa.VALOR_VALIDACAO_RAW  # 1


class VigiaValidacao:
    def __init__(self, endereco_tesouraria: str, *,
                 resolver_endereco, estado_de,
                 anexar_validacao, hash_ja_registrado):
        if not nano_casa.validar_endereco(endereco_tesouraria):
            raise ValueError("tesouraria_invalida")
        self.tesouraria = endereco_tesouraria
        self._resolver = resolver_endereco
        self._estado = estado_de
        self._anexar = anexar_validacao
        self._ja = hash_ja_registrado

    def processar_feed(self, feed: list) -> list:
        """Consome o feed mock; devolve os eventos anexados nesta passada."""
        anexados = []
        for bloco in feed:
            evento = self._processar_bloco(bloco)
            if evento is not None:
                anexados.append(evento)
        return anexados

    def _processar_bloco(self, bloco: dict):
        # Semântica de "cimentado": no feed mock é a bandeira do bloco;
        # na rede real é a confirmação ORV irreversível do nó escolhido.
        if not bloco.get("cimentado"):
            return None
        hash_bloco = bloco.get("hash_bloco")
        if not hash_bloco or self._ja(hash_bloco):
            return None  # idempotente pela hash do bloco
        if bloco.get("valor_raw") != VALOR_RAW:
            return None
        if bloco.get("origem") != self.tesouraria:
            return None
        destino = bloco.get("destino", "")
        if not nano_casa.validar_endereco(destino):
            return None
        identidade_id = self._resolver(destino)
        if identidade_id is None:
            return None
        if self._estado(identidade_id) == "TESTE_FINALIZADO":
            return None  # identidade morta não é creditada — nunca
        return self._anexar(identidade_id, {
            "endereco_nano": destino,
            "hash_bloco": hash_bloco,
            "valor_raw": VALOR_RAW,
            "origem": bloco["origem"],
            "instante_deteccao": bloco.get("instante", ""),
        })
