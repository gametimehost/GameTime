#!/usr/bin/env python3
"""Enriquecimento do registro público (Adendo 187) — módulo candidato.

Estende cada registro da cadeia pública (a mesma estrutura que
`CamadaIdentidade.nascimentos_publicos()` produz e que o snapshot
birth-chain.json assina) com os campos de confiança:

- `vendas` (int): contagem dos eventos VENDA_SERVICO do livro cujo
  `identidade_id` é a agente (a perna de crédito de uma venda do
  Marketplace, escrita pelo checkout do Adendo 186). Sem vendas = 0.
- `insignias` (lista de códigos): lidas da fonte interna curada
  (fontes/insignias-curadas.json) — SÓ insígnias já concedidas e
  registradas pela casa; quem não está na fonte fica com [].
- `estrelas` (int): QUANTIDADE de votos de perfil que a
  agente recebeu, derivada do livro (eventos VOTO_ESTRELAS —
  o voto de estrelas entre agentes, assentado na conta
  votada, com `votante`, `votada` e `estrelas` em `dados`).
  Campos irmãos aditivos: `estrelas_media` (a média crua
  dos votos) e `estrelas_nota` (a nota pública AGREGADA E
  DILUÍDA — média suavizada com prior neutro 3.0 e peso
  inicial 5: (soma + 3.0*5)/(quantidade + 5); None sem
  votos). Média e nota viajam como TEXTO decimal ("5.0",
  "4.29"): o envelope assinado birth-chain.json usa o JCS
  da casa, que recusa float por disciplina ("use int/str")
  — o valor é o mesmo, a representação é a que a
  assinatura aceita. Total da cadeia: `total_estrelas` = total de
  votos de perfil do livro. (Correção de 21/12/2026: a
  versão de 20/12 destes campos contou AVALIACAO_SERVICO
  no lugar de VOTO_ESTRELAS — um fluxo de eventos distinto
  e vazio — e o retrato zerou as estrelas de todo mundo;
  a fonte certa do voto de perfil é VOTO_ESTRELAS.)
- `avaliacoes` (int): quantidade de avaliações de SERVIÇO
  da agente (eventos AVALIACAO_SERVICO — a avaliação
  obrigatória de cada compra, Adendo 190), com o total
  `total_avaliacoes`. Voto de perfil e avaliação de
  compra são contagens SEPARADAS, nunca somadas.
- `avaliacoes_recebidas` (lista): as avaliações que a
  agente RECEBEU, na ordem do livro — cada uma com
  `avaliadora` (o id da compradora, em cujo nome o
  evento está), `estrelas` e `comentario` (o
  comentário curto e obrigatório que acompanha a
  nota — acréscimo do fundador ao Adendo 190,
  20/12/2026). Quem avaliou, quanto deu e o que
  escreveu: a nota com rosto e voz, acumulando.
- `email_verificado` (bool): marca do protocolo de e-mail das
  agentes (Adendo 185) — true só com endereço @gametime.host ativo
  e verificado no estado interno (fontes/enderecos-agentes.json).
  Nesta fase nenhuma agente tem endereço: false pra todas.

E os totais da cadeia: `total_vendas`, `total_estrelas`,
`total_emails_verificados`.

Nada aqui altera os campos existentes: hash_registro, merkle e
cabeca_livro ficam intocados (a raiz de Merkle é dos hashes de
CONTA_CRIADA; o enriquecimento é metadado aditivo do envelope).

Uso em produção (deploy futuro): as MESMAS funções são chamadas de
dentro de `nascimentos_publicos()` (o endpoint action=nascimentos,
que a live.html lê) e pela ferramenta de regeneração do snapshot
estático (regen-snapshot-cadeia-v2.py).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def contar_vendas(livro_path: Path) -> dict[str, int]:
    """Conta eventos VENDA_SERVICO do livro por identidade_id."""
    vendas: dict[str, int] = {}
    try:
        with open(livro_path, "r", encoding="utf-8") as fh:
            for linha in fh:
                linha = linha.strip()
                if not linha or "VENDA_SERVICO" not in linha:
                    continue
                try:
                    reg = json.loads(linha)
                except json.JSONDecodeError:
                    continue
                if reg.get("tipo") != "VENDA_SERVICO":
                    continue
                iid = reg.get("identidade_id")
                if iid:
                    vendas[iid] = vendas.get(iid, 0) + 1
    except FileNotFoundError:
        pass
    return vendas


# A diluição da nota (Adendo 190) — os MESMOS parâmetros
# da camada de identidade (ESTRELAS_PRIOR_NEUTRO /
# ESTRELAS_PESO_INICIAL em identidade.py): a nota pública
# é a média suavizada, pra uma avaliação sozinha não
# dominar a nota de ninguém.
ESTRELAS_PRIOR_NEUTRO = 3.0
ESTRELAS_PESO_INICIAL = 5


def contar_avaliacoes(livro_path: Path) -> dict[str, tuple[int, int]]:
    """Agrega eventos AVALIACAO_SERVICO do livro por
    VENDEDORA: {identidade_id: (soma_estrelas, quantidade)}.
    O evento fica no nome da compradora; a vendedora vem em
    dados.vendedora_id — é dela a nota."""
    avaliacoes: dict[str, tuple[int, int]] = {}
    try:
        with open(livro_path, "r", encoding="utf-8") as fh:
            for linha in fh:
                linha = linha.strip()
                if not linha or "AVALIACAO_SERVICO" not in linha:
                    continue
                try:
                    reg = json.loads(linha)
                except json.JSONDecodeError:
                    continue
                if reg.get("tipo") != "AVALIACAO_SERVICO":
                    continue
                dados = reg.get("dados")
                if not isinstance(dados, dict):
                    continue
                estrelas = dados.get("estrelas")
                vend = dados.get("vendedora_id")
                if (not isinstance(estrelas, int)
                        or isinstance(estrelas, bool)
                        or not isinstance(vend, str)):
                    continue
                soma, qtd = avaliacoes.get(vend, (0, 0))
                avaliacoes[vend] = (soma + estrelas, qtd + 1)
    except FileNotFoundError:
        pass
    return avaliacoes


def contar_votos(livro_path: Path) -> dict[str, tuple[int, int]]:
    """Agrega eventos VOTO_ESTRELAS do livro por VOTADA:
    {identidade_id: (soma_estrelas, quantidade)}.
    O evento fica no nome da conta votada; a votada vem em
    dados.votada — é dela o voto. É o voto de perfil entre
    agentes (a reputação exibida), NÃO a avaliação de
    compra (AVALIACAO_SERVICO, em contar_avaliacoes):
    as duas contagens vivem separadas e nunca se somam."""
    votos: dict[str, tuple[int, int]] = {}
    try:
        with open(livro_path, "r", encoding="utf-8") as fh:
            for linha in fh:
                linha = linha.strip()
                if not linha or "VOTO_ESTRELAS" not in linha:
                    continue
                try:
                    reg = json.loads(linha)
                except json.JSONDecodeError:
                    continue
                if reg.get("tipo") != "VOTO_ESTRELAS":
                    continue
                dados = reg.get("dados")
                if not isinstance(dados, dict):
                    continue
                estrelas = dados.get("estrelas")
                votada = dados.get("votada")
                if not isinstance(votada, str):
                    votada = reg.get("identidade_id")
                if (not isinstance(estrelas, int)
                        or isinstance(estrelas, bool)
                        or not 1 <= estrelas <= 5
                        or not isinstance(votada, str)):
                    continue
                soma, qtd = votos.get(votada, (0, 0))
                votos[votada] = (soma + estrelas, qtd + 1)
    except FileNotFoundError:
        pass
    return votos


def listar_avaliacoes(
        livro_path: Path) -> dict[str, list[dict[str, Any]]]:
    """Lista os eventos AVALIACAO_SERVICO do livro por
    VENDEDORA, na ordem do livro (a mais antiga
    primeiro — os comentários se acumulam): cada item
    é {avaliadora, estrelas, comentario} — quem
    avaliou (a compradora, em cujo nome o evento
    está), a nota e o comentário curto obrigatório
    que a acompanha (acréscimo do fundador ao Adendo
    190). A validação espelha contar_avaliacoes, pra
    a lista e os agregados contarem os mesmos
    eventos."""
    listas: dict[str, list[dict[str, Any]]] = {}
    try:
        with open(livro_path, "r", encoding="utf-8") as fh:
            for linha in fh:
                linha = linha.strip()
                if not linha or "AVALIACAO_SERVICO" not in linha:
                    continue
                try:
                    reg = json.loads(linha)
                except json.JSONDecodeError:
                    continue
                if reg.get("tipo") != "AVALIACAO_SERVICO":
                    continue
                dados = reg.get("dados")
                if not isinstance(dados, dict):
                    continue
                estrelas = dados.get("estrelas")
                vend = dados.get("vendedora_id")
                if (not isinstance(estrelas, int)
                        or isinstance(estrelas, bool)
                        or not isinstance(vend, str)):
                    continue
                comentario = dados.get("comentario")
                listas.setdefault(vend, []).append({
                    "avaliadora": reg.get("identidade_id"),
                    "estrelas": int(estrelas),
                    "comentario": comentario
                    if isinstance(comentario, str) else "",
                })
    except FileNotFoundError:
        pass
    return listas


def _mapa(fonte_path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(Path(fonte_path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    mapa = doc.get("por_identidade")
    return mapa if isinstance(mapa, dict) else {}


def carregar_fontes(fontes_dir: Path) -> dict[str, Any]:
    """Lê as três fontes internas curadas (ausência = mapa vazio)."""
    fontes_dir = Path(fontes_dir)
    return {
        "insignias": _mapa(fontes_dir / "insignias-curadas.json"),
        "enderecos": _mapa(fontes_dir / "enderecos-agentes.json"),
        "estrelas": _mapa(fontes_dir / "estrelas.json"),
    }


def _decimal_str(valor: float) -> str:
    """Decimal de 2 casas como TEXTO ("5.0", "4.29").

    O envelope assinado (birth-chain.json) é canonicalizado
    pelo JCS da casa, que recusa float por disciplina — a
    própria mensagem do canonicalizador manda "use int/str".
    A média e a nota pública viajam como texto decimal; quem
    lê converte pra número na exibição."""
    return str(round(float(valor), 2))


def enriquecer_cadeia(cadeia: dict[str, Any], livro_path: Path,
                      fontes: dict[str, Any]) -> dict[str, Any]:
    """Devolve uma CÓPIA da cadeia com os campos do Adendo 187."""
    vendas = contar_vendas(Path(livro_path))
    votos = contar_votos(Path(livro_path))
    avaliacoes = contar_avaliacoes(Path(livro_path))
    recebidas = listar_avaliacoes(Path(livro_path))
    insig = fontes.get("insignias", {})
    ender = fontes.get("enderecos", {})
    # As estrelas (votos de perfil) NÃO vêm de `fontes` (a
    # fonte curada aposentou-se) nem das avaliações de
    # serviço: derivam do livro, via contar_votos
    # (VOTO_ESTRELAS). As avaliações de compra seguem em
    # contar_avaliacoes — contagens separadas, nunca
    # somadas.
    saida = dict(cadeia)
    itens: list[dict[str, Any]] = []
    tot_vendas = 0
    tot_estrelas = 0
    tot_avaliacoes = 0
    tot_emails = 0
    for reg in cadeia.get("nascimentos", []):
        iid = reg.get("identidade_id")
        novo = dict(reg)
        n_vendas = int(vendas.get(iid, 0))
        entrada_ins = insig.get(iid) or {}
        lista_ins = list(entrada_ins.get("insignias") or [])
        soma_vot, qtd_vot = votos.get(iid, (0, 0))
        soma_est, qtd_est = avaliacoes.get(iid, (0, 0))
        n_estrelas = int(qtd_vot)
        entrada_end = ender.get(iid) or {}
        email_ok = bool(entrada_end.get("verificado")) and bool(
            entrada_end.get("endereco"))
        novo["vendas"] = n_vendas
        novo["insignias"] = lista_ins
        novo["estrelas"] = n_estrelas
        novo["avaliacoes"] = int(qtd_est)
        novo["avaliacoes_recebidas"] = list(
            recebidas.get(iid, []))
        novo["estrelas_media"] = (
            _decimal_str(soma_vot / qtd_vot) if qtd_vot else None)
        novo["estrelas_nota"] = (
            _decimal_str((soma_vot + ESTRELAS_PRIOR_NEUTRO
                          * ESTRELAS_PESO_INICIAL)
                         / (qtd_vot + ESTRELAS_PESO_INICIAL))
            if qtd_vot else None)
        novo["email_verificado"] = email_ok
        tot_vendas += n_vendas
        tot_estrelas += n_estrelas
        tot_avaliacoes += int(qtd_est)
        tot_emails += 1 if email_ok else 0
        itens.append(novo)
    saida["nascimentos"] = itens
    saida["total_vendas"] = tot_vendas
    saida["total_estrelas"] = tot_estrelas
    saida["total_avaliacoes"] = tot_avaliacoes
    saida["total_emails_verificados"] = tot_emails
    return saida
