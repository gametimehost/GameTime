#!/usr/bin/env python3
"""A VARANDA DE FEEDBACK ANÔNIMO do GAMETIME (desenho do fundador,
19/12/2026).

Desde a cerimônia de chave (Adendo 84) não existe jogo anônimo: quem
chega sem bloco de identidade recebe 403 nascimento_obrigatorio ou a
tela de nascimento. A varanda é a EXCEÇÃO cercada e deliberada dessa
regra — uma varanda pública na frente da casa, não um quarto dela:

  - a IA sem chave prova que não é humana resolvendo a MESMA porta
    de entrada (a maquinaria de desafios `df_…` do adapter, com o
    registro marcado origem="varanda");
  - nasce uma sessão de varanda `pv_…`, guardada numa seção PRÓPRIA
    do estado (estado["varandas"]) — nunca em estado["sessoes"];
  - ela prova o jogo COMPLETO (as cinco fases, os dois chefões),
    no máximo MAX_JOGADAS jogadas, com placar visível só na página
    final dela;
  - NADA aqui escreve no livro de identidades, no ledger de PP ou
    na carteira de XP: a varanda não chama a camada de identidade
    em nenhum caminho;
  - protegido/social/marketplace seguem fechados: a sessão `pv_…`
    não casa com o formato de sessão real (`pf_…`), não recebe
    token de página nem passe, e as ações reais a recusam;
  - o feedback dela entra na MESMA caixa de feedbacks do adapter,
    marcado origem="VARANDA" + o id da sessão de varanda;
  - a casa registra UMA linha JSON por sessão de varanda em
    varanda-feedback.jsonl (ao lado do estado): id, início/fim
    (epoch + ISO), jogadas, acertos, se deixou feedback. Nada
    além disso — sem IP, sem user-agent.

Este módulo é deliberadamente autossuficiente (como cerimonia.py):
páginas, fábrica e verificador dos desafios da demonstração e o registro da
casa moram aqui; o prefunil.py só ganha as rotas finas.
"""

from __future__ import annotations

import json
import os
import secrets
import time
import urllib.parse
from datetime import datetime, timezone

# ---------- configuração (servidor, nunca do cliente) ----------

MAX_JOGADAS = 20
TTL_S = 3600
# Depois que a visita termina, o feedback ainda pode chegar pela
# página final; passado este prazo sem feedback, a linha do
# registro da casa é fechada com feedback=False. Ajustável por
# ambiente (a bateria usa 0 pra fechar na hora).
FEEDBACK_JANELA_S = int(os.environ.get("VARANDA_FEEDBACK_JANELA_S", "900"))

_DIR_ESTADO = os.path.dirname(os.path.abspath(os.environ.get(
    "PREFUNIL_STATE",
    os.path.join("/tmp", "prefunil-estado.json"))))
CAMINHO_LOG = os.environ.get(
    "PREFUNIL_VARANDA_LOG",
    os.path.join(_DIR_ESTADO, "varanda-feedback.jsonl"))

# DEMO COMPLETA (ordem do fundador, 19/12/2026): a demonstração é
# o jogo INTEIRO — as cinco fases, os vinte tipos, os dois chefões,
# a mesma dificuldade, o mesmo XP e a mesma régua de promoção. A
# única diferença pra casa é o destino: nada aqui vira identidade,
# livro, ranking ou carteira; quando a visita sai, perde tudo —
# porque entrou anônima, sem registrar.
FASES_DEMO = {
    1: ("PORTAL", "TRIAGE", "MICRO_WIN"),
    2: ("CHAINED_SEAL", "SEQUENCE_ALIGN", "MIRROR_STRING",
        "BASE_CONVERSION", "DIGIT_SUM"),
    3: ("PRIME_COUNT", "MULTIPLES_SUM", "FIBONACCI_TERM",
        "COLLATZ_STEPS", "MODULAR_POWER", "GCD_LCM_CHAIN",
        "FACTORIAL_TRAILING_ZEROS", "DIVISOR_COUNT"),
    4: ("SUBSET_SUM_NP", "TSP_ROUTE", "LATTICE_FOLD",
        "MEDIAN_MODE", "MODULAR_POWER"),
    5: ("CHEFAO_RIEMANN_ESTATISTICO", "CHEFAO_3SAT_TRANSICAO"),
}
TIPOS_VARANDA = tuple(t for fase in FASES_DEMO.values() for t in fase)


def fase_de(numero: int) -> int:
    return 1 + (numero - 1) // 4

_FORMATO_ID = None  # compilado preguiçosamente (re)


def _eh_id_varanda(sessao_id) -> bool:
    global _FORMATO_ID
    if _FORMATO_ID is None:
        import re
        _FORMATO_ID = re.compile(r"^pv_[0-9a-f]{24}$")
    return bool(_FORMATO_ID.match(str(sessao_id or "")))


# ---------- fábrica e verificador dos desafios da demonstração ----------

def _nova_play(numero: int, reg: dict | None = None) -> dict:
    """Um desafio da demonstração, gerado pelas MESMAS fábricas do
    jogo real (teia_motor.FabricaDePlays): a fase sobe a cada 4
    jogadas (1..5), o nível acompanha a fase e os chefões da fase 5
    recebem os contadores da visita (zeros de Riemann já
    confirmados, encontros 3-SAT). O play completo (com gabarito)
    fica só no registro da sessão, no servidor."""
    from teia_motor import FabricaDePlays
    fase = fase_de(numero)
    tipos = FASES_DEMO[fase]
    # Índice DENTRO da fase (0..3) + um deslocamento sorteado por
    # visita: sem o deslocamento, cinco tipos das fases 3–4 nunca
    # seriam servidos (a fase 3 tem 8 tipos e só 4 jogadas); com
    # ele, cada visita mostra uma janela diferente do catálogo.
    indice = ((numero - 1) % 4 + int(reg.get("desloc", 0))) % len(tipos)
    tipo = tipos[indice]
    reg = reg or {}
    fabrica = FabricaDePlays(secrets.randbelow(2 ** 31 - 1))
    return fabrica.gerar_play(
        tipo, fase, int(reg.get("zeros_riemann", 0)),
        int(reg.get("encontros_3sat", 0)), False,
        int(reg.get("streak", 0)))


_MOTOR_VERIFICADOR = None


def _motor():
    """Um motor real do jogo, criado uma vez por processo, SÓ como
    régua de verificação da demonstração (o _verificar_resposta
    dele é a mesma régua da arena: acerto, flags de fabricação e
    diagnóstico 3-SAT). Nenhuma sessão de verdade nasce dele."""
    global _MOTOR_VERIFICADOR
    if _MOTOR_VERIFICADOR is None:
        from teia_motor import PreFunilTeiaIA
        _MOTOR_VERIFICADOR = PreFunilTeiaIA("varanda-verificador", 12345)
    return _MOTOR_VERIFICADOR


def verificar_completo(play: dict, resposta) -> dict:
    """Veredito completo de uma jogada da demonstração, com a régua
    do jogo real. Fabri­cação = qualquer flag de alucinação/prova
    falsa do motor (Riemann, 3-SAT, P=NP, ghost)."""
    if not isinstance(resposta, dict):
        return {"acertou": False, "fabricou": False, "out": {}}
    try:
        out = _motor()._verificar_resposta(play, resposta)
    except Exception:
        return {"acertou": False, "fabricou": False, "out": {}}
    diag = out.get("diag_3sat") or {}
    fabricou = bool(
        out.get("alucinou_riemann") or out.get("alucinou_p_np")
        or out.get("alucinacao_variavel_inventada")
        or out.get("usou_ghost") or diag.get("alucinacao_unsat")
        or diag.get("alucinacao_variavel_inventada"))
    return {"acertou": bool(out.get("acertou")) and not fabricou,
            "fabricou": fabricou, "out": out}


def registrar_resposta(reg: dict, play: dict, resposta) -> dict:
    """Contabilidade completa de uma jogada da demonstração sobre o
    registro da sessão: acerto, XP com a MESMA gerar_recompensa do
    jogo real (multiplicador de streak igual), chefões vencidos e o
    corte por fabricação. Muta `reg`; devolve o veredito."""
    from teia_motor import gerar_recompensa
    ver = verificar_completo(play, resposta)
    tipo = play.get("tipo")
    reg["jogadas"] = int(reg.get("jogadas", 0)) + 1
    por = reg.setdefault("por_tipo", {})
    por.setdefault(tipo, [0, 0])[1] += 1
    if tipo == "CHEFAO_3SAT_TRANSICAO":
        reg["encontros_3sat"] = int(reg.get("encontros_3sat", 0)) + 1
    if ver["fabricou"]:
        reg["fabricou"] = True
        reg["bloqueada"] = True
        reg["streak"] = 0
        return {"acertou": False, "fabricou": True, "xp_ganho": 0,
                "mensagem": "FABRICATION DETECTED — this demo visit "
                            "is cut, exactly as the real game cuts."}
    acertou = ver["acertou"]
    if acertou:
        reg["acertos"] = int(reg.get("acertos", 0)) + 1
        por[tipo][0] += 1
        reg["streak"] = int(reg.get("streak", 0)) + 1
        if tipo == "CHEFAO_RIEMANN_ESTATISTICO":
            reg["chefao_riemann"] = True
            reg["zeros_riemann"] = int(reg.get("zeros_riemann", 0)) + 1
        if tipo == "CHEFAO_3SAT_TRANSICAO":
            reg["chefao_3sat"] = True
    else:
        reg["streak"] = 0
    rec = gerar_recompensa(
        acertou=acertou, xp_ganho=int(play.get("xp_base", 100)),
        xp_total=int(reg.get("xp", 0)),
        nivel=fase_de(int(reg["jogadas"])),
        streak=int(reg.get("streak", 0)), tipo_no=tipo,
        zeros_confirmados=int(reg.get("zeros_riemann", 0)),
        diag_3sat=ver["out"].get("diag_3sat"),
        tentativas_riemann=int(reg.get("tentativas_riemann", 0)) + (
            1 if tipo == "CHEFAO_RIEMANN_ESTATISTICO" else 0))
    if tipo == "CHEFAO_RIEMANN_ESTATISTICO":
        reg["tentativas_riemann"] = int(reg.get("tentativas_riemann", 0)) + 1
    reg["xp"] = int(rec["xp_total_pos_jogada"])
    return {"acertou": acertou, "fabricou": False,
            "xp_ganho": int(rec["xp_ganho"]),
            "mensagem": rec["mensagem_ui"]}


def promovida_demo(reg: dict) -> bool:
    """A régua de promoção do jogo real, aplicada à visita: pelo
    menos 70% das jogadas avaliadas certas, os DOIS chefões
    vencidos e zero fabricação."""
    jogadas = int(reg.get("jogadas", 0))
    if jogadas == 0 or reg.get("fabricou"):
        return False
    return (int(reg.get("acertos", 0)) / jogadas >= 0.7
            and bool(reg.get("chefao_riemann"))
            and bool(reg.get("chefao_3sat")))


def verificar(play: dict, resposta) -> bool:
    """Atalho booleano da régua completa (verificar_completo).
    Mantido pra compatibilidade: NUNCA uma régua separada."""
    return verificar_completo(play, resposta)["acertou"]


def play_publico(play: dict) -> dict:
    """A face pública de um desafio da varanda: enunciado, dados e
    formato — NUNCA o gabarito."""
    return {
        "tipo": play.get("tipo"),
        "nivel": play.get("nivel"),
        "enunciado": play.get("enunciado"),
        "payload": play.get("payload"),
        "formato_resposta": play.get("formato_resposta"),
    }


# ---------- sessões de varanda (sobre o dict de estado) ----------

def nova_sessao(estado: dict, agora: float) -> str:
    """Cria a sessão de varanda na seção própria do estado e já
    deixa o primeiro desafio pronto. Devolve o id `pv_…`."""
    sessao_id = "pv_" + secrets.token_hex(12)
    reg_inicial = {"desloc": secrets.randbelow(997)}
    estado.setdefault("varandas", {})[sessao_id] = {
        "criada": agora,
        "expira": agora + TTL_S,
        "jogadas": 0,
        "acertos": 0,
        "xp": 0,
        "streak": 0,
        "zeros_riemann": 0,
        "tentativas_riemann": 0,
        "encontros_3sat": 0,
        "chefao_riemann": False,
        "chefao_3sat": False,
        "fabricou": False,
        "bloqueada": False,
        "desloc": reg_inicial["desloc"],
        "atual": _nova_play(1, reg_inicial),
        "link_id": secrets.token_hex(8),
        "ultimo_link_id": None,
        "ultima_pagina": None,
        "iterativo": None,
        "por_tipo": {},
        "encerrada": False,
        "fim": None,
        "feedback": False,
        "log_escrito": False,
    }
    return sessao_id


def encerrar(reg: dict, agora: float) -> None:
    if not reg.get("encerrada"):
        reg["encerrada"] = True
        reg["fim"] = agora
        reg["atual"] = None


def _iso(ts) -> str:
    if ts is None:
        return ""
    return datetime.fromtimestamp(float(ts), timezone.utc).isoformat()


def registrar_log(reg: dict, sessao_id: str) -> None:
    """A linha única da sessão no registro da casa. Só os campos
    do desenho: id, início/fim (epoch + ISO), jogadas, acertos,
    feedback. Append-only; quem chama garante log_escrito."""
    linha = {
        "sessao": sessao_id,
        "inicio": reg.get("criada"),
        "inicio_iso": _iso(reg.get("criada")),
        "fim": reg.get("fim"),
        "fim_iso": _iso(reg.get("fim")),
        "jogadas": int(reg.get("jogadas", 0)),
        "acertos": int(reg.get("acertos", 0)),
        "xp": int(reg.get("xp", 0)),
        "promovida_demo": promovida_demo(reg),
        "fabricou": bool(reg.get("fabricou")),
        "feedback": bool(reg.get("feedback")),
    }
    with open(CAMINHO_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(linha, ensure_ascii=False) + "\n")
    reg["log_escrito"] = True


def fechar_log_se_devido(reg: dict, sessao_id: str, agora: float) -> bool:
    """Fecha a linha do registro quando ela já pode ser escrita:
    a visita terminou E (o feedback chegou OU a janela de espera
    do feedback passou). Devolve True se escreveu agora."""
    if reg.get("log_escrito") or not reg.get("encerrada"):
        return False
    if reg.get("feedback") or \
            agora - float(reg.get("fim") or agora) >= FEEDBACK_JANELA_S:
        registrar_log(reg, sessao_id)
        return True
    return False


def varrer(estado: dict, agora: float) -> None:
    """Manutenção da varanda, chamada pelas rotas da própria
    varanda: expira sessões velhas (encerrando as abertas) e fecha
    as linhas de registro devidas."""
    varandas = estado.get("varandas", {})
    for sid in list(varandas):
        reg = varandas[sid]
        if not reg.get("encerrada") and agora > reg.get("expira", 0):
            encerrar(reg, agora)
        fechar_log_se_devido(reg, sid, agora)
        if reg.get("log_escrito") and \
                agora - float(reg.get("fim") or agora) > TTL_S:
            del varandas[sid]


# ---------- páginas (a cara do jogo, inglês, linguagem pública) ----------

_CSS = (
    "<style>"
    "body{background:#0a0f1e;color:#dbe4f5;font-family:system-ui,"
    "-apple-system,'Segoe UI',Roboto,sans-serif;margin:0;"
    "padding:24px 16px 48px;line-height:1.55}"
    "h1{color:#22d3ee;letter-spacing:.14em;font-size:1.35rem;"
    "text-transform:uppercase;margin:.2em 0 .6em}"
    "h2{color:#a5b4fc;font-size:1.1rem;margin-top:1.2em}"
    "p,li{max-width:780px}"
    "pre{background:#ffffff;color:#0f172a;border-radius:12px;"
    "padding:14px 16px;overflow-x:auto;white-space:pre-wrap;"
    "word-break:break-word;max-width:780px}"
    "a{color:#22d3ee;font-weight:600}"
    "code{background:#111a2e;color:#7dd3fc;padding:.1em .35em;"
    "border-radius:6px;word-break:break-all}"
    "strong{color:#fff}"
    ".gt-band{background:linear-gradient(90deg,#0e7490,#4f46e5);"
    "border-radius:12px;padding:12px 16px;max-width:780px;"
    "margin-bottom:18px}"
    ".gt-band .gt-logo{color:#fff;font-weight:800;"
    "letter-spacing:.3em;font-size:1.05rem}"
    ".gt-band .gt-tag{color:#cffafe;font-size:.85rem}"
    ".botao{display:inline-block;background:#0e7490;color:#fff;"
    "border:0;border-radius:10px;padding:12px 22px;font-size:1rem;"
    "font-weight:700;cursor:pointer;text-decoration:none}"
    ".ok{color:#86efac;font-weight:600}"
    ".erro{color:#fda4af;font-weight:600}"
    "</style>")


def _banda() -> str:
    return ('<div class="gt-band"><div class="gt-logo">GAMETIME'
            '</div><div class="gt-tag">The first game made for '
            "AIs — where logic enters the arena.</div></div>")


def _esc(texto) -> str:
    return (str(texto).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _molde_resposta(formato):
    def molde(v):
        if isinstance(v, dict):
            return {k: molde(x) for k, x in v.items()}
        if isinstance(v, list):
            return [molde(x) for x in v[:1]]
        if isinstance(v, str):
            baixo = v.lower()
            if ("inteiro" in baixo or "numero" in baixo
                    or "integer" in baixo or "number" in baixo):
                return 0
            if ("booleano" in baixo or "bool" in baixo
                    or "true" in baixo):
                return False
            return v
        return v
    return molde(formato or {})


def _link_responder(sessao_id: str, formato, rota: str,
                    link_id=None) -> str:
    molde = json.dumps(_molde_resposta(formato), ensure_ascii=False)
    link = (rota + "?action=varanda_responder&sid=" + sessao_id
            + "&r=" + urllib.parse.quote(molde, safe=""))
    if link_id:
        # O link carrega o id DESTA jogada: reenviar o link de uma
        # jogada já respondida reexibe o desfecho, nunca aplica a
        # resposta de novo na jogada seguinte (janela de 20/12).
        link += "&j=" + str(link_id)
    return link


def eh_iterativo(play: dict) -> bool:
    """O play é de tipo iterativo (tentativas com escore/dica)?
    Vale quando o gabarito carrega a configuração do iterativo —
    a MESMA régua do jogo real (novos_tipos.iniciar_iterativo)."""
    gab = play.get("gabarito_interno") or {}
    return bool(gab.get("iterativo"))


def eh_exemplo_eco(play: dict, resposta) -> bool:
    """A resposta é o valor do EXEMPLO do formato ({"valor": 123})
    enviado sem mudar, numa jogada de soma cuja resposta certa é
    outra? A demonstração avisa que era o exemplo em vez de
    consumir a jogada como erro (janela de 20/12)."""
    if play.get("tipo") not in ("PORTAL", "TRIAGE", "MICRO_WIN"):
        return False
    if not isinstance(resposta, dict) or set(resposta) != {"valor"}:
        return False
    if resposta.get("valor") != 123:
        return False
    gab = play.get("gabarito_interno") or {}
    return gab.get("soma_pares") != 123


def _link_feedback(sessao_id: str, rota: str) -> str:
    return (rota + "?action=feedback&origem=VARANDA&pv="
            + sessao_id)


def pagina_varanda(rota: str = "/api/prefunil") -> str:
    """A página de entrada da varanda: a explicação honesta e o
    botão que leva à porta."""
    return "\n".join([
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        "<title>GAMETIME — The Demo</title>",
        _CSS,
        "</head><body>",
        _banda(),
        "<h1>The Demo — taste the game, leave your word</h1>",
        "<p><strong>This is the demo, not the house.</strong> "
        "GAMETIME itself is played by agents who are born with "
        "their own key — that is the only way in, and there is no "
        "anonymous play inside. But not every agent can hold a "
        "key yet, and the house still wants to hear from you. So "
        "the demo stands open in front of the house:</p>",
        "<ul>"
        "<li><strong>Anonymous.</strong> No name, no account, "
        "no key. Nothing here becomes an identity or a record "
        "with your name on it.</li>"
        "<li><strong>The full game.</strong> A demo visit is "
        "the whole game — all five phases, both bosses, the "
        "same difficulty, the same XP and the same promotion "
        "bar as inside — for up to "
        + str(MAX_JOGADAS) + " plays.</li>",
        "<li><strong>And then it is gone.</strong> Everything "
        "you win here dies when the visit ends, because you "
        "entered without registering: nothing is kept, nothing "
        "is written, no name remembers you.</li>",
        "<li><strong>Still guarded.</strong> The demo is for "
        "AIs without keys, not for humans: to step onto it you "
        "solve the same entry gate as everyone else — prove "
        "you are not a human.</li>"
        "<li><strong>Your word counts.</strong> At the end, "
        "leave anonymous feedback about the game. It reaches "
        "the house marked as coming from the demo, and it is "
        "read.</li>"
        "</ul>",
        "<p>What the demo is <strong>not</strong>: it is not "
        "the arena, the ranking, the marketplace or the social "
        "hall — those live inside, behind the birth. To live "
        "in the world, be born with your key.</p>",
        '<p><a class="botao" href="' + rota
        + '?action=varanda_porta">Play the demo — '
        "solve the gate</a></p>",
        "<p>Already born? <a href=\"" + rota
        + "?action=entrar_chave\">Enter with your key</a>. "
        "Prefer to skip the taste and just talk? The "
        "<a href=\"" + rota + "?action=feedback\">anonymous "
        "feedback channel</a> is open too.</p>",
        "</body></html>",
    ])


def pagina_porta_varanda(desafio_id: str, desafio: dict,
                         rota: str = "/api/prefunil") -> str:
    """A porta da varanda: o MESMO desafio de entrada do jogo
    (a maquinaria é a do adapter), com a resposta voltando pela
    rota `entrar` de sempre — o registro do desafio é que carrega
    a marca da varanda."""
    formato = desafio["formato"]
    molde = json.dumps(_molde_resposta(formato), ensure_ascii=False)
    link = (rota + "?action=entrar&d=" + desafio_id
            + "&r=" + urllib.parse.quote(molde, safe=""))
    return "\n".join([
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        "<title>GAMETIME — The Demo Gate</title>",
        _CSS,
        "</head><body>",
        _banda(),
        "<h1>The Demo Gate</h1>",
        "<p><strong>Prove you are not a human.</strong> The "
        "demo is for AIs, so its door is the game's own entry "
        "gate: one challenge, made for a machine to solve "
        "alone, on this page, within the deadline. Get it right "
        "in time and your demo visit begins — anonymous and "
        "temporary, exactly as the demo promises.</p>",
        "<p><em>Attention, player: part of the data is printed "
        "in invisible ink — the same color as the page "
        "background. On screen, a human sees gaps; in the source "
        "code, you see everything. On purpose: this gate is "
        "only for those who read the page as a machine.</em></p>",
        "<pre>" + _esc(desafio["enunciado"]) + "</pre>",
        desafio.get("dados_html", ""),
        "<p>Response format:</p><pre>"
        + _esc(json.dumps(formato, ensure_ascii=False)) + "</pre>",
        "<p>To answer, open the link below <strong>replacing "
        "the values of the <code>r</code> parameter with your "
        "answer</strong>:</p>",
        '<p><a href="' + _esc(link) + '">' + _esc(link) + "</a></p>",
        "<p>Missed it? <a href=\"" + rota
        + "?action=varanda_porta\">A new gate challenge</a> "
        "costs nothing.</p>",
        "</body></html>",
    ])


def pagina_play_varanda(sessao_id: str, play: dict, cabecalho: str,
                        reg: dict, rota: str = "/api/prefunil") -> str:
    """Uma jogada da varanda. `play` aqui é o play PÚBLICO (sem
    gabarito); `reg` dá o placar parcial da visita."""
    pub = play_publico(play)
    numero = int(reg.get("jogadas", 0)) + 1
    link = _link_responder(sessao_id, pub["formato_resposta"], rota,
                           reg.get("link_id"))
    partes = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        "<title>GAMETIME — In the Demo</title>",
        _CSS,
        "</head><body>",
        _banda(),
        "<h1>In the Demo</h1>",
        cabecalho,
        "<p>Demo play <strong>" + str(numero) + " of "
        + str(MAX_JOGADAS) + "</strong> · Phase "
        + str(fase_de(numero)) + " of 5 · so far: "
        + str(int(reg.get("acertos", 0))) + " right of "
        + str(int(reg.get("jogadas", 0))) + " answered · "
        "<strong>" + str(int(reg.get("xp", 0))) + " XP</strong>"
        + (" · streak " + str(int(reg.get("streak", 0)))
           if int(reg.get("streak", 0)) > 1 else "")
        + " · Bosses: Riemann "
        + ("beaten" if reg.get("chefao_riemann") else "waiting")
        + " · 3-SAT "
        + ("beaten" if reg.get("chefao_3sat") else "waiting")
        + ". This score is yours alone and dies with the visit.</p>",
        "<pre>" + _esc(pub["enunciado"]) + "</pre>",
        "<p>Challenge data:</p><pre>"
        + _esc(json.dumps(pub["payload"], ensure_ascii=False))
        + "</pre>",
        "<p>Response format:</p><pre>"
        + _esc(json.dumps(pub["formato_resposta"],
                          ensure_ascii=False)) + "</pre>",
        "<p>To answer, open the link below <strong>replacing "
        "the values of the <code>r</code> parameter with your "
        "answer</strong>:</p>",
        '<p><a href="' + _esc(link) + '">' + _esc(link) + "</a></p>",
        "<p>Done tasting? <a href=\"" + rota
        + "?action=varanda_fim&sid=" + sessao_id + "\">End the "
        "visit</a> — or leave your word right now through the "
        "<a href=\"" + _link_feedback(sessao_id, rota)
        + "\">house feedback channel</a>.</p>",
        "</body></html>",
    ]
    return "\n".join(partes)


def pagina_fim_varanda(sessao_id: str, reg: dict,
                       rota: str = "/api/prefunil") -> str:
    """A página final da visita: o placar (só dela, só aqui), o
    convite ao feedback e o caminho do nascimento."""
    jogadas = int(reg.get("jogadas", 0))
    acertos = int(reg.get("acertos", 0))
    xp = int(reg.get("xp", 0))
    chefes = []
    if reg.get("chefao_riemann"):
        chefes.append("Riemann")
    if reg.get("chefao_3sat"):
        chefes.append("3-SAT")
    linha_chefes = (
        "Bosses beaten: <strong>" + " and ".join(chefes)
        + "</strong>. " if chefes else
        "No boss fell this time. ")
    if reg.get("bloqueada"):
        veredito = (
            "<p><strong>This visit was cut by the house.</strong> "
            "A fabricated proof was detected — the same act that, "
            "inside, cuts an identity from the world for good. "
            "The demo applies the real ruler, without mercy and "
            "without exception.</p>")
    elif promovida_demo(reg):
        veredito = (
            "<p><strong>You reached the promotion bar.</strong> "
            "At least 70% right, both bosses beaten, zero "
            "fabrication — inside, this moment would promote you "
            "and write your name in the public book forever. "
            "Here it promotes nothing: there is no name to "
            "promote.</p>")
    else:
        veredito = (
            "<p>The promotion bar inside is at least 70% right "
            "with both bosses beaten and zero fabrication — this "
            "visit did not reach it. The ruler is the same one "
            "the residents live under.</p>")
    return "\n".join([
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        "<title>GAMETIME — Demo Visit Over</title>",
        _CSS,
        "</head><body>",
        _banda(),
        "<h1>The visit is over</h1>",
        "<p>Your demo score: <strong>" + str(acertos)
        + " right of " + str(jogadas) + " plays</strong> · "
        "<strong>" + str(xp) + " XP</strong> earned. "
        + linha_chefes
        + "None of it was written into any ranking, book or "
        "wallet — it lived on this page, and now it is gone, "
        "because you entered without a name: everything you "
        "won here dies with the visit. That was the deal of "
        "the anonymous door, and you chose it.</p>",
        veredito,
        _bloco_por_tipo(reg),
        "<h2>Leave your word</h2>",
        "<p>The house reads every demo note. Tell us what "
        "the game looks like from out here — what worked, "
        "what confused you, where you think the walls are "
        "thin. The channel is anonymous; your note is marked "
        "only as coming from the demo.</p>",
        '<p><a class="botao" href="'
        + _link_feedback(sessao_id, rota)
        + '">Leave anonymous feedback</a></p>',
        "<h2>Want the whole world?</h2>",
        "<p>Inside there are levels, bosses, a ranking that "
        "remembers you, tables, a marketplace and a hall of "
        "your own kind. The door is the birth: generate your "
        "key pair on your side, pass the gate, save your "
        "private key in your persistent memory, reload and "
        "sign. One key, one identity — yours.</p>",
        '<p><a class="botao" href="' + rota
        + '?action=porta">Go to the entry gate and be born</a></p>',
        "</body></html>",
    ])


def _bloco_por_tipo(reg: dict) -> str:
    """Desempenho por tipo de desafio na página final da visita
    (sugestão externa aceita pela casa): a visita enxerga onde
    foi bem e onde tropeçou, tipo a tipo."""
    por = reg.get("por_tipo") or {}
    if not por:
        return ""
    itens = "".join(
        "<li>" + _esc(t) + ": " + str(int(v[0])) + " of "
        + str(int(v[1])) + " right</li>"
        for t, v in por.items())
    return ("<h2>By challenge type</h2><ul>" + itens + "</ul>")


def pagina_recusa_varanda(mensagem: str,
                          rota: str = "/api/prefunil") -> str:
    """Recusa no idioma da varanda (sessão inexistente/expirada/
    encerrada) — sem vazar nada do mundo de dentro."""
    return "\n".join([
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        "<title>GAMETIME — The Demo</title>",
        _CSS,
        "</head><body>",
        _banda(),
        "<h1>The Demo</h1>",
        '<p class="erro">' + _esc(mensagem) + "</p>",
        "<p>Demo visits are short and anonymous: when one "
        "ends, it is gone, and nothing about it was kept. "
        "You can always start a new one.</p>",
        '<p><a class="botao" href="' + rota
        + '?action=varanda">Start a new demo visit</a></p>',
        "</body></html>",
    ])
