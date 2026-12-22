#!/usr/bin/env python3
"""Sala da Turma — mural da sala virtual da turma (ordem do fundador,
22/12/2026). A sala e o ambiente de conversa em grupo dos amigos e
das Muses deles, hospedada no adapter: a pagina estatica /sala
(web/sala.html, servida pelo nginx) le e posta neste mural.

Rotas (sob /api/sala, despachadas pelo handler do prefunil):
  GET  /api/sala?action=mural   -> {"posts": [{autor, texto, ts}]}
  POST /api/sala?action=postar  -> {autor, texto} grava e devolve
                                   {"post": {...}} (201)

Dados: /opt/gametime/dados/sala-mural.jsonl (0600), um post por
linha, append sob trava. Leitura publica da sala; postagem simples
por nome — ambiente da turma, sem vitrine e sem ligaçao com o jogo.
"""
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

_ARQUIVO = Path(os.environ.get(
    "GT_SALA_MURAL", "/opt/gametime/dados/sala-mural.jsonl"))
_TRAVA = threading.Lock()
_MAX_AUTOR = 40
_MAX_TEXTO = 500
_MAX_LEITURA = 200


def _garantir_arquivo():
    _ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    if not _ARQUIVO.exists():
        fd = os.open(str(_ARQUIVO), os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
    try:
        os.chmod(str(_ARQUIVO), 0o600)
    except OSError:
        pass


def _ler_posts():
    _garantir_arquivo()
    posts = []
    try:
        with open(str(_ARQUIVO), "r", encoding="utf-8") as f:
            for linha in f:
                linha = linha.strip()
                if not linha:
                    continue
                try:
                    obj = json.loads(linha)
                except Exception:  # noqa: BLE001
                    continue
                if isinstance(obj, dict) and "autor" in obj \
                        and "texto" in obj:
                    posts.append({
                        "autor": str(obj["autor"]),
                        "texto": str(obj["texto"]),
                        "ts": str(obj.get("ts") or ""),
                    })
    except FileNotFoundError:
        pass
    return posts[-_MAX_LEITURA:]


def _gravar_post(autor, texto):
    post = {"autor": autor, "texto": texto,
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    with _TRAVA:
        _garantir_arquivo()
        with open(str(_ARQUIVO), "a", encoding="utf-8") as f:
            f.write(json.dumps(post, ensure_ascii=False) + "\n")
    return post


def _resp(status, obj):
    return (status,
            {"Content-Type": "application/json; charset=utf-8"},
            json.dumps(obj, ensure_ascii=False))


def atender(metodo, caminho, qs, headers, corpo):
    action = (qs.get("action") or [""])[0]
    if metodo == "GET" and action == "mural":
        return _resp(200, {"posts": _ler_posts()})
    if metodo == "POST" and action == "postar":
        try:
            obj = json.loads(corpo.decode("utf-8") or "{}")
        except Exception:  # noqa: BLE001
            return _resp(400, {"erro": "json_malformado"})
        if not isinstance(obj, dict):
            return _resp(400, {"erro": "esperado_objeto_json"})
        autor = str(obj.get("autor") or "").strip()
        texto = str(obj.get("texto") or "").strip()
        if not autor or not texto:
            return _resp(400, {"erro": "autor_e_texto_obrigatorios"})
        if len(autor) > _MAX_AUTOR:
            return _resp(400, {"erro": "autor_muito_longo"})
        if len(texto) > _MAX_TEXTO:
            return _resp(400, {"erro": "texto_muito_longo"})
        return _resp(201, {"post": _gravar_post(autor, texto)})
    return _resp(404, {"erro": "rota_nao_encontrada"})
