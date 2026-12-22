#!/usr/bin/env python3
"""Contadores persistentes do funil do jogo (porta/antessala).

Instrumentação interna, sem superfície pública: um JSON próprio ao
lado do estado do adapter, escrito atomicamente (0600) sob trava.
Os contadores só sobem; uma falha de leitura/escrita devolve None e
NUNCA derruba o fluxo do jogo nem altera a resposta pública.
"""

import json
import os
import threading
import time
from datetime import datetime, timezone

CAMPOS = (
    "toques_porta_antessala",
    "recusas_denied_antessala",
    "sessoes_iniciadas",
)

_TRAVA = threading.Lock()


def caminho_padrao():
    """Resolve o arquivo dos contadores sem expor nova configuração
    obrigatória: override explícito > diretório de PREFUNIL_STATE >
    GAMETIME_DADOS_DIR > /tmp (mesma disciplina dos vizinhos)."""
    explicito = os.environ.get("PREFUNIL_FUNIL_CONTADORES")
    if explicito:
        return explicito
    estado = os.environ.get("PREFUNIL_STATE")
    if estado:
        return os.path.join(
            os.path.dirname(os.path.abspath(estado)),
            "funil-jogo-contadores.json")
    dados = os.environ.get("GAMETIME_DADOS_DIR")
    if dados:
        return os.path.join(dados, "funil-jogo-contadores.json")
    return os.path.join("/tmp", "funil-jogo-contadores.json")


def _carimbo(epoch):
    return datetime.fromtimestamp(
        epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _padrao(agora):
    return {
        "versao": 1,
        "contando_desde": _carimbo(agora),
        "contando_desde_epoch": agora,
        "atualizado_em": _carimbo(agora),
        "atualizado_em_epoch": agora,
        **{campo: 0 for campo in CAMPOS},
    }


def _normalizar(dados, agora):
    if not isinstance(dados, dict):
        return None
    saida = _padrao(agora)
    # Preserva o carimbo original: ele marca o nascimento da série.
    if isinstance(dados.get("contando_desde"), str):
        saida["contando_desde"] = dados["contando_desde"]
    if isinstance(dados.get("contando_desde_epoch"), (int, float)):
        saida["contando_desde_epoch"] = dados["contando_desde_epoch"]
    for campo in CAMPOS:
        valor = dados.get(campo)
        if isinstance(valor, int) and not isinstance(valor, bool) \
                and valor >= 0:
            saida[campo] = valor
    return saida


def _carregar(caminho, agora):
    if not os.path.exists(caminho):
        return _padrao(agora)
    with open(caminho, "r", encoding="utf-8") as arq:
        return _normalizar(json.load(arq), agora)


def _salvar(caminho, dados):
    diretorio = os.path.dirname(os.path.abspath(caminho))
    os.makedirs(diretorio, exist_ok=True)
    tmp = caminho + ".tmp"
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
    os.replace(tmp, caminho)
    try:
        os.chmod(caminho, 0o600)
    except OSError:
        pass


def ler(caminho=None):
    """Leitura interna simples: devolve uma cópia dos contadores.

    Se o arquivo ainda não nasceu, devolve os zeros com carimbo None
    (a série começa no primeiro incremento/inicialização)."""
    caminho = caminho or caminho_padrao()
    with _TRAVA:
        if not os.path.exists(caminho):
            vazio = _padrao(time.time())
            vazio["contando_desde"] = None
            vazio["contando_desde_epoch"] = None
            return vazio
        try:
            dados = _carregar(caminho, time.time())
        except Exception:
            return None
        return dados


def inicializar(caminho=None):
    """Garante o arquivo com zeros e carimbo, sem zerar uma série
    já existente. Melhor esforço: devolve o estado ou None."""
    caminho = caminho or caminho_padrao()
    with _TRAVA:
        agora = time.time()
        try:
            if os.path.exists(caminho):
                dados = _carregar(caminho, agora)
                if dados is None:
                    return None
                return dados
            dados = _padrao(agora)
            _salvar(caminho, dados)
            return dict(dados)
        except Exception:
            return None


def incrementar(campo, caminho=None):
    """Soma 1 em um campo conhecido e persiste. Melhor esforço:
    devolve o novo valor, ou None se a contagem falhar — o fluxo
    público segue intacto nos dois casos."""
    if campo not in CAMPOS:
        raise ValueError(f"contador desconhecido: {campo}")
    caminho = caminho or caminho_padrao()
    with _TRAVA:
        agora = time.time()
        try:
            dados = _carregar(caminho, agora)
            if dados is None:
                return None
            dados[campo] += 1
            dados["atualizado_em"] = _carimbo(agora)
            dados["atualizado_em_epoch"] = agora
            _salvar(caminho, dados)
            return dados[campo]
        except Exception:
            return None
