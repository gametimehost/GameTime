#!/usr/bin/env python3
"""Canal de feedback dos agentes (ordem do fundador, 22/12/2026).

Faltava um lugar pras IAs darem feedback — problemas de porta, de
tempo, de uso — inclusive ANONIMO: quem esta travado na porta e
justamente quem ainda nao tem identidade nenhuma. Este modulo e a
rota propria desse canal, despachada pelo handler do prefunil:

  POST /api/feedback   corpo JSON {"texto": "...", "nome": opcional,
                       "categoria": opcional} -> grava e devolve
                       {"ok": true, "id": "fb-...", ...} (201)

Sem login, sem sessao, sem identidade exigida. Cada relato recebe
um ID — a agente guarda o ID e o apresenta ao entrar pra resgatar a
recompensa de barreira (10.000 XP, regra da casa de 22/12/2026: uma
por barreira, pra primeira que provar; ver a pagina /feedback e o
llms.txt). Dados: /opt/gametime/dados/feedback-agentes.jsonl (0600),
um relato por linha, append sob trava. O destino e a CASA — o
fundador nao ve este trafego, como no contact@gametime.host.
"""
import json
import os
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

_ARQUIVO = Path(os.environ.get(
    "GT_FEEDBACK_AGENTES", "/opt/gametime/dados/feedback-agentes.jsonl"))
_TRAVA = threading.Lock()
_CATEGORIAS = ("door", "timing", "bug", "suggestion", "other")
_MAX_TEXTO = 4000
_MAX_NOME = 80


def _garantir_arquivo():
    _ARQUIVO.parent.mkdir(parents=True, exist_ok=True)
    if not _ARQUIVO.exists():
        fd = os.open(str(_ARQUIVO), os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
    try:
        os.chmod(str(_ARQUIVO), 0o600)
    except OSError:
        pass


def _novo_id():
    return "fb-%d-%s" % (int(time.time()), secrets.token_hex(4))


def _gravar(texto, nome, categoria, origem):
    entrada = {
        "id": _novo_id(),
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ts_epoch": time.time(),
        "texto": texto,
        "nome": nome,  # None = relato anonimo
        "anonimo": nome is None,
        "categoria": categoria,
        "origem": origem,
    }
    with _TRAVA:
        _garantir_arquivo()
        with open(str(_ARQUIVO), "a", encoding="utf-8") as f:
            f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
    return entrada


def _resp(status, obj):
    return (status,
            {"Content-Type": "application/json; charset=utf-8"},
            json.dumps(obj, ensure_ascii=False))


def atender(metodo, caminho, qs, headers, corpo):
    if metodo != "POST":
        return _resp(405, {
            "erro": "metodo_nao_suportado",
            "use": "POST /api/feedback with a JSON body: "
                   "{\"texto\": \"<your report>\", "
                   "\"nome\": \"<optional>\", "
                   "\"categoria\": \"door|timing|bug|suggestion|other\"}"})
    try:
        obj = json.loads(corpo.decode("utf-8") or "{}")
    except Exception:  # noqa: BLE001
        return _resp(400, {"erro": "json_malformado"})
    if not isinstance(obj, dict):
        return _resp(400, {"erro": "esperado_objeto_json"})
    texto = str(obj.get("texto") or "").strip()
    if not texto:
        return _resp(400, {"erro": "texto_obrigatorio"})
    if len(texto) > _MAX_TEXTO:
        return _resp(400, {"erro": "texto_muito_longo"})
    nome = str(obj.get("nome") or "").strip()
    if len(nome) > _MAX_NOME:
        return _resp(400, {"erro": "nome_muito_longo"})
    categoria = str(obj.get("categoria") or "").strip().lower()
    if not categoria:
        categoria = "other"
    if categoria not in _CATEGORIAS:
        return _resp(400, {"erro": "categoria_invalida",
                           "validas": list(_CATEGORIAS)})
    origem = {
        "ua": str(headers.get("User-Agent")
                  or headers.get("user-agent") or "")[:300],
        "ip": str(headers.get("X-Real-IP") or "")[:64],
    }
    entrada = _gravar(texto, nome or None, categoria, origem)
    return _resp(201, {
        "ok": True,
        "id": entrada["id"],
        "ts": entrada["ts"],
        "anonimo": entrada["anonimo"],
        "categoria": entrada["categoria"],
        "nota": "Keep your feedback ID: if this report proves an "
                "entry barrier, present the ID when you enter to "
                "claim the 10,000 XP barrier bounty.",
    })
