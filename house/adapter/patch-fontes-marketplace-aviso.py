#!/usr/bin/env python3
"""Patch dos ganchos da notificação do Marketplace.

Roda NO SERVIDOR, na pasta do adapter. Aplica, com âncoras
estritas (cada uma casa exatamente 1 vez, senão nada é
escrito):

- identidade.py: o ajudante _avisar_marketplace + os
  ganchos em publicar_servico (LISTAGEM_NOVA, só listagem
  nova), comprar_servico (COMPRA_INTERNA) e
  registrar_entrega_servico (AVALIACAO_PENDENTE interna,
  só quando a pendência de fato nasce);
- compras_humanas.py: o ajudante + os ganchos em
  _rota_confirmar (COMPRA_HUMANA e, com a entrega
  despachada, AVALIACAO_PENDENTE humana) e em _liberar
  (LIBERACAO_VENDA — cobre a liberação pela avaliação e a
  pelo prazo, porque as duas passam por _liberar).

Os backups (.bak-2212-marketplace-aviso) são feitos por
quem chama, antes deste script.
"""

import sys
from pathlib import Path

AJUDANTE_IDENTIDADE = '''

def _avisar_marketplace(tipo: str, chave: Any, fatos: dict) -> None:
    """Marketplace notice hook (the founder's order of
    22/12/2026 05:16): the house tells the programme's
    workers that the market moved. Lazy import + total
    guard, in the house's hook style — the notice NEVER
    breaks the act that fired it."""
    try:
        import marketplace_aviso as _mkt
        _mkt.notificar(tipo, chave, fatos)
    except Exception:
        pass
'''

AJUDANTE_COMPRAS = '''

def _avisar_marketplace(tipo, chave, fatos):
    """Marketplace notice hook (the founder's order of
    22/12/2026 05:16): lazy import + total guard — the
    notice NEVER breaks the purchase flow."""
    try:
        import marketplace_aviso as _mkt
        _mkt.notificar(tipo, chave, fatos)
    except Exception:
        pass
'''

PATCHES = [
    (
        "identidade.py",
        "from typing import Any, Callable\n",
        "from typing import Any, Callable\n" + AJUDANTE_IDENTIDADE,
    ),
    (
        "identidade.py",
        '            self._anexar_evento("SERVICO_PUBLICADO", identidade_id, {',
        '            ev_publicado = self._anexar_evento("SERVICO_PUBLICADO", identidade_id, {',
    ),
    (
        "identidade.py",
        """            servico = next(
                (s for s in self.servicos_de(identidade_id)
                 if s["listagem_id"] == listagem_id), None)""",
        """            if not atualiza:
                _avisar_marketplace("LISTAGEM_NOVA",
                                    ev_publicado["seq"], {
                                        "vendedora_id": identidade_id,
                                        "titulo": titulo_ok,
                                        "listagem_id": listagem_id,
                                        "preco_xp": int(preco_xp),
                                    })
            servico = next(
                (s for s in self.servicos_de(identidade_id)
                 if s["listagem_id"] == listagem_id), None)""",
    ),
    (
        "identidade.py",
        """            return {
                "seq_compra": ev_compra["seq"],
                "seq_venda": ev_venda["seq"],""",
        """            _avisar_marketplace("COMPRA_INTERNA",
                                ev_compra["seq"], {
                                    "vendedora_id": vendedora_id,
                                    "compradora_id": compradora_id,
                                    "titulo": servico["titulo"],
                                    "listagem_id":
                                        servico["listagem_id"],
                                    "preco_xp": preco,
                                    "liquido_xp": liquido,
                                    "taxa_xp": taxa,
                                    "seq_venda": ev_venda["seq"],
                                })
            return {
                "seq_compra": ev_compra["seq"],
                "seq_venda": ev_venda["seq"],""",
    ),
    (
        "identidade.py",
        """            evento = self._anexar_evento(
                "ENTREGA_SERVICO", compradora_id, dados_evento)
            return {""",
        """            evento = self._anexar_evento(
                "ENTREGA_SERVICO", compradora_id, dados_evento)
            if self.avaliacao_pendente_de(compradora_id) \\
                    is not None:
                _avisar_marketplace("AVALIACAO_PENDENTE",
                                    int(seq_compra), {
                                        "origem": "interna",
                                        "vendedora_id": vendedora_id,
                                        "compradora_id": compradora_id,
                                        "titulo":
                                            dados_compra.get(
                                                "titulo"),
                                        "seq_compra":
                                            int(seq_compra),
                                    })
            return {""",
    ),
    (
        "compras_humanas.py",
        "import dono_google as dg\n",
        "import dono_google as dg\n" + AJUDANTE_COMPRAS,
    ),
    (
        "compras_humanas.py",
        """    _creditar_agente(ctx, pedido)
    _registrar_distribuicao(pedido, motivo)""",
        """    _creditar_agente(ctx, pedido)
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
    })""",
    ),
    (
        "compras_humanas.py",
        """    _registrar_custodia(pedido)
    _processar_entrega(ctx, pedido)
    _salvar_pedido(ctx, pedido)
    return dg._redir(destino)""",
        """    _registrar_custodia(pedido)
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
    return dg._redir(destino)""",
    ),
]


def main():
    base = Path(__file__).resolve().parent
    textos = {}
    for nome in ("identidade.py", "compras_humanas.py"):
        textos[nome] = (base / nome).read_text(encoding="utf-8")
        if "_avisar_marketplace" in textos[nome]:
            print("JÁ APLICADO ou resíduo em", nome)
            return 1
    for nome, ancora, novo in PATCHES:
        texto = textos[nome]
        vezes = texto.count(ancora)
        if vezes != 1:
            print("ÂNCORA FALHOU em", nome, "—", vezes,
                  "ocorrências de:", ancora[:60].replace(
                      "\n", "\\n"))
            return 1
        textos[nome] = texto.replace(ancora, novo, 1)
    for nome, texto in textos.items():
        (base / nome).write_text(texto, encoding="utf-8")
        print("patch aplicado:", nome)
    return 0


if __name__ == "__main__":
    sys.exit(main())
