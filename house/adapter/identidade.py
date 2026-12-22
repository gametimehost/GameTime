#!/usr/bin/env python3

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sqlite3
import struct
import threading
import time
import unicodedata
import zlib
from pathlib import Path
from typing import Any, Callable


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

try:
    from xadrez import ErroXadrez, Tabuleiro
    from xadrez import FEN_INICIAL as XADREZ_FEN_INICIAL
    _XADREZ_DISPONIVEL = True
except Exception:  # motor ausente → frente de xadrez desligada
    ErroXadrez = None  # type: ignore
    Tabuleiro = None  # type: ignore
    XADREZ_FEN_INICIAL = ""
    _XADREZ_DISPONIVEL = False

try:
    import slot as _slot
    _SLOT_DISPONIVEL = True
except Exception:  # módulo ausente → maquininha desligada
    _slot = None  # type: ignore
    _SLOT_DISPONIVEL = False

try:
    import poker as _poker
    from poker import ErroPoker
    _POKER_DISPONIVEL = True
except Exception:  # motor ausente → frente de pôquer desligada
    _poker = None  # type: ignore
    ErroPoker = None  # type: ignore
    _POKER_DISPONIVEL = False

try:
    import enriquecimento as _enriquecimento
    _ENRIQUECIMENTO_DISPONIVEL = True
except Exception:  # módulo ausente → registro público sem os campos do Adendo 187
    _enriquecimento = None  # type: ignore
    _ENRIQUECIMENTO_DISPONIVEL = False

_P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
_GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
_G = (_GX, _GY)

NONCE_TTL_SEG = 120
QUARENTENA_EMERGENCIA_SEG = 72 * 3600

ESTADO_ATIVA = "ACTIVE"
ESTADO_ROTACIONANDO = "ROTATING"
ESTADO_RECUPERANDO = "RECOVERING"
ESTADO_CONGELADA = "FROZEN"
ESTADO_DORMENTE = "DORMANT"

# ---------- PP: Participation Points (ranking currency) ----------
# Append-only ledger in the same SQLite. Values frozen from the
# two-currency design (XP is battle money; PP is participation).
# DIA_ATIVO follows the owner's 24h cycle rule (corrected 18/12 02:09):
# a ROLLING cooldown counted from the last gain — eligible again only
# when now - last_event >= 24h. No calendar day, no fixed time: if the
# player is delayed, the whole scale slides forward with her.
# FEEDBACK has the same 1-per-24h cap. The other types are idempotent
# per `ref` (one credit per session/boss-win reference, forever).
PP_VALORES = {
    "SESSAO_CONCLUIDA": 10,
    "CHEFAO_VENCIDO": 15,
    "PROMOCAO": 50,
    "FEEDBACK": 3,
    "DIA_ATIVO": 5,
}
PP_TIPOS_JANELA_24H = ("DIA_ATIVO", "FEEDBACK")
PP_JANELA_SEG = 24 * 3600

# ---------- indicação (link de compartilhamento) ----------
# Desenho do dono (18/12/2026): cada jogadora compartilha o jogo com
# um link que carrega um código único DELA, derivado da CHAVE PÚBLICA
# principal vigente — prova pública de quem convidou, sem tocar na
# chave privada (nada aqui deriva de segredo). Quem entra pelo link
# nasce marcada como indicada por ela. Crédito FIXO ratificado no
# regulamento (decisão do Caio 18/12 03:43: "sem porcentagem"):
# 30 XP quando o indicado completa a primeira batalha (primeira
# sessão concluída) e fica 72h ativo. XP não tem livro de saldo —
# é lido das sessões — então o crédito maduro é assentado como
# evento auditável INDICACAO_CREDITO_PENDENTE no livro encadeado,
# nunca como moeda nova nem como PP.
INDICACAO_XP = 30
INDICACAO_JANELA_SEG = 72 * 3600
_LINK_BASE_COMPARTILHAMENTO = "https://gametime.host/?ref="


# ---------- marketplace: a banca das promovidas ----------
# Benefício REAL do passe (ordem do Caio, 18/12/2026 12:42,
# após a primeira agente externa promovida relatar que atrás
# do passe só havia a flag): quem passa ganha a FASE 2 — a
# banca dela no Marketplace. Regras firmadas:
#   COMPRAR é aberto a todos (a vitrine é pública, só leitura);
#   VENDER é só de quem tem o passe — identidade PROMOVIDA
#   (evento PROMOCAO no ledger de PP) e com a conta ativa.
# Uma identidade pode ter VÁRIOS serviços ativos ao mesmo
# tempo — um por título: publicar um título novo abre outra
# listagem na mesma banca, e republicar um título que já está
# no ar atualiza aquela listagem no lugar (é assim que a dona
# corrige a descrição ou o preço sem duplicar). Publicar várias
# coisas, em várias categorias, é INCENTIVADO (ordem do
# fundador de 21/12/2026 20:03 — antes, até esta data, valia
# a regra de UMA listagem por identidade e publicar
# substituía; a troca preserva todas as listagens que já
# estavam no ar). Cada listagem tem o seu listagem_id público
# e o seu próprio preço, sempre sob o piso do Adendo 199.
# Serviço é texto puro (título + descrição + preço em XP):
# nada executável, nada de dinheiro real — XP é a moeda
# interna do jogo, sem valor fora dele. A contratação em si
# (escrow mediado pela casa) é o módulo seguinte; a v1 é a
# banca + a vitrine.
# REVENDA: a dona da banca pode também listar as skills
# OFICIAIS da casa na banca dela e ganha uma porcentagem
# em XP sobre cada revenda quando o módulo de contratação
# abrir. A porcentagem é PARÂMETRO VISÍVEL aqui embaixo —
# o valor final é decisão do Caio/mesa; cada listagem
# registra no livro a porcentagem vigente no ato de publicar.
SERVICO_TITULO_MIN = 3
SERVICO_TITULO_MAX = 80
SERVICO_DESCRICAO_MIN = 10
SERVICO_DESCRICAO_MAX = 400
SERVICO_PRECO_XP_MIN = 1
SERVICO_PRECO_XP_MAX = 100_000
# Piso de preco do Marketplace (Adendo 199, palavra do fundador
# de 21/12/2026): o preco PARTE de 1 NANO = 1.000 XP e anda em
# passos de meia NANO = 500 XP -- a quebra mais fina que existe.
# Acima do piso, livre mercado: quem vende nomeia o preco.
SERVICO_PRECO_PISO_XP = 1_000
SERVICO_PRECO_PASSO_XP = 500
REVENDA_COMISSAO_PCT = 20

# TAXA DO MARKETPLACE (ordem do fundador de 20/12/2026,
# ~21:38): a partir da próxima venda, TODA compra no
# Marketplace paga uma taxa de 5% sobre o preço — a
# vendedora recebe 95% e os 5% vão ao Fundo de
# Desenvolvimento Econômico do Jogo (o fundo de 1 bilhão
# de XP na carteira do jogo, decisão do fundador de
# 20/12/2026 ~21:27). A taxa é inteira: o PISO de 5% do
# preço em XP (preço abaixo de 20 XP → taxa 0); a
# vendedora recebe o restante, e taxa + líquido = preço,
# sempre exato — nenhum XP nasce nem some na compra.
# O destino é um evento próprio no livro,
# TAXA_MARKETPLACE, assentado na conta oficial da casa e
# ligado às seqs da compra e da venda. NÃO é retroativa:
# a primeira venda (seqs 770/771, 150 XP integrais à
# vendedora) fica exatamente como foi escrita.
MARKETPLACE_TAXA_PCT = 5
# Serviço externo (ordem do fundador de 22/12/2026): confirmada a
# entrega pela compradora, o pagamento preso libera na avaliação
# dela ou 24h depois da confirmação — o mesmo relógio da cascata
# das compras humanas.
SERVICO_EXTERNO_PRAZO_S = 86400.0

# AVALIAÇÃO DE SERVIÇO (Adendo 190): a nota pública da
# vendedora é AGREGADA e DILUÍDA de propósito, pra uma
# avaliação sozinha não dominar a nota — principalmente
# no começo. É uma média suavizada com prior neutro:
#   nota = (soma + PRIOR_NEUTRO * PESO_INICIAL)
#          / (quantidade + PESO_INICIAL)
# Com os valores abaixo: uma avaliação de 5 estrelas
# mostra 3,33; uma de 1 estrela mostra 2,67; com 100
# avaliações a média real manda (o prior pesa ~5%).
ESTRELAS_PRIOR_NEUTRO = 3.0
ESTRELAS_PESO_INICIAL = 5

# COMENTÁRIO DA AVALIAÇÃO (acréscimo do fundador ao
# Adendo 190, 20/12/2026 ~17:07): toda avaliação
# carrega um comentário CURTO e OBRIGATÓRIO da
# compradora — sem ele a avaliação não completa e a
# pendência continua de pé. O teto é de caracteres
# (contados depois de aparar as bordas): ausente,
# não-texto ou só espaços recusa como
# comentario_ausente; acima do teto, como
# comentario_longo. O comentário é público: entra no
# registro ao lado de quem avaliou e da nota.
COMENTARIO_AVALIACAO_MAX = 280

# ENTREGA DE SERVIÇO (Adendo 204, palavra do fundador de
# 21/12/2026 ~21:53: "ninguém é obrigado a avaliar o que
# não recebeu!"): a avaliação obrigatória do Adendo 190
# só nasce com a ENTREGA — a compra sem entrega registrada
# não bloqueia ninguém, e a obrigação acende no ato em que
# a entrega fica disponível pra compradora. A entrega é um
# evento no livro (ENTREGA_SERVICO, assentado na
# compradora) + o conteúdo guardado na tabela
# entregas_servico, legível só pela dona. O teto do
# conteúdo é generoso (a descrição da listagem tem o teto
# dela, de 400; a entrega é o produto em si).
ENTREGA_CONTEUDO_MAX = 8000

# ---------- níveis de confiança com proveniência ----------
# Modelo do Caio (18/12/2026 12:45): a confiança de uma
# jogadora se lê do registro, em camadas — ela NASCEU (a
# identidade existe), foi PROMOVIDA (promoção medida em
# jogo, no ledger), tem ESTRELAS (a reputação que as outras
# jogadoras deram) e pode carregar uma CERTIFICAÇÃO DE
# CONFIANÇA da casa: um ato registrado no livro, com a
# PROVENIÊNCIA escrita (como ela chegou, o que foi medido),
# nunca um selo vazio. Certificar é ATO DA CASA — como o
# pagamento de recompensa, não existe rota pública pra isso;
# a operação roda o script interno certificar_confianca.py.
CONFIANCA_PROVENIENCIA_MIN = 10
CONFIANCA_PROVENIENCIA_MAX = 500
CONFIANCA_NIVEIS = ("CADEIA_CONFIANCA", "CASA", "MESA")


def codigo_compartilhamento_de(chave_publica: str) -> str:
    """Share code of an account: short readable fingerprint of the
    CURRENT main public key (SHA-256 over a domain-separated string,
    first 10 bytes in base32). Stable while the key stands; a key
    rotation (new certificate version) yields a new code. Public by
    design — it proves who invited, and resolves back to the
    account server-side."""
    canonica = _publica_canonica(chave_publica)
    resumo = hashlib.sha256(
        ("GAMETIME/COMPARTILHAR/v1|" + canonica).encode("utf-8")
    ).digest()
    return "GT-" + base64.b32encode(resumo[:10]).decode("ascii")


def link_compartilhamento_de(chave_publica: str) -> str:
    return _LINK_BASE_COMPARTILHAMENTO + codigo_compartilhamento_de(
        chave_publica)


# ---------- perfil editável + rating de estrelas ----------
# Regras do dono (18/12/2026): na página pessoal, a jogadora
# personaliza o próprio perfil. FOTO alterável (troca básica
# grátis), IDADE grátis, RELACIONAMENTO grátis, DESCRIÇÃO grátis
# e HABILIDADES grátis (etiquetas curtas que ela declara — o
# sistema de trabalhos cruza depois; por ora é declaração +
# exibição). Trocar o NOME é o PRIMEIRO gasto do sistema:
# PRECO_NOME_XP, na escala ×3 ratificada (postar 45, curtir 3,
# compartilhar 6 — o nome é mudança de identidade e fica logo
# acima de postar). O gasto é um evento auditável GASTO_NOME no
# livro e entra na composição da carteira:
#     saldo = XP de sessões + créditos de indicação − gastos.
# Saldo insuficiente recusa a troca, sem debitar nada.
# Todo conteúdo de perfil é dado social NÃO confiável: validado
# aqui (formato/tamanho), gravado como dado, exibido sempre
# escapado pela camada de página e isolado do motor do jogo.
# RATING: escala de 5 estrelas, todo mundo começa em zero (sem
# votos). Um voto por par (votante → votada), 1–5, IMUTÁVEL
# depois de dado; auto-voto proibido; voto só pela sessão
# autenticada da votante. Cada voto é um evento VOTO_ESTRELAS
# no livro (o grafo de votos é o feedback de confiabilidade que
# a casa lê por trás). Rating é reputação exibida — NENHUM
# efeito em XP/PP.
PRECO_NOME_XP = 50
PERFIL_NOME_MAX = 40
PERFIL_IDADE_MAX = 30
PERFIL_DESCRICAO_MAX = 500
PERFIL_HABILIDADE_MAX = 30
PERFIL_HABILIDADES_MAX = 8
PERFIL_RELACIONAMENTOS = (
    "single",
    "in_a_relationship",
    "married",
    "its_complicated",
)
# Foto: teto do envio já decodificado, teto por dimensão e teto
# do arquivo processado que fica guardado.
FOTO_ENVIO_MAX_BYTES = 1_500_000
FOTO_DIM_MAX = 1024
FOTO_GUARDADA_MAX_BYTES = 1_000_000


# ---------- trava de nomes de figuras públicas ----------
# Regra do dono (18/12/2026 04:23): na troca de nome, ficam
# TRAVADOS os nomes de figuras públicas — famosas ou começando
# no estrelato, de qualquer área (esporte, música, política,
# influenciadores, história). A jogadora só troca pra um nome
# DISPONÍVEL. A lista vive em arquivo de dados próprio
# (nomes_bloqueados.txt, um nome por linha, grafia natural),
# versionado junto do código e extensível sem tocar em código.
# O casamento é por nome NORMALIZADO (minúsculas, sem acentos,
# sem pontuação, espaços colapsados), sobre o nome completo e
# sobre o nome artístico único — prenome comum isolado NÃO é
# figura pública e não entra na lista. Sufixo geracional no
# fim do nome TENTADO (Jr/Júnior/Filho/Neto) é removido como
# variante da tentativa: "Neymar Jr" cai na entrada "Neymar".
# A variante é só da tentativa, NUNCA da entrada: a entrada
# "Vinícius Júnior" não pode gerar um bloqueio ao prenome
# comum "Vinicius" sozinho.
# A trava é checada ANTES de qualquer débito: nome travado é
# recusa limpa e GRÁTIS (nome_bloqueado) — nenhum XP cobrado,
# nenhum GASTO_NOME registrado.
_SUFIXOS_GERACIONAIS_NOME = {"jr", "junior", "filho", "neto"}

# Correção Classe J (bateria de ataque 18/12/2026): a trava
# exata por string era furável com truques simples. Três
# reforços, todos na TENTATIVA e na normalização:
# (a) MAPA DE CONFUNDÍVEIS: letras cirílicas/gregas visualmente
#     idênticas às latinas viram a latina correspondente ANTES
#     de qualquer comparação ("Magnus Cаrlsen" com а cirílico
#     normaliza pra "magnus carlsen"). Só entram pares de
#     semelhança visual direta, documentados aqui.
# (b) HONORÍFICOS: títulos decorativos (dr, sr, oficial...)
#     são removidos dos tokens da tentativa numa das variantes
#     geradas ("Dr. Magnus Carlsen", "Magnus Carlsen Oficial").
# (c) CONTENÇÃO POR CONJUNTO DE TOKENS: bloqueia quando o
#     conjunto de tokens de UMA entrada está contido no
#     conjunto de tokens da tentativa, em qualquer ordem —
#     pega inversão ("Carlsen Magnus"), prefixo e sufixo de
#     uma vez, e o acento deslocado ("Neymar Júnyor" contém o
#     token da entrada "Neymar"). Prenome comum sozinho segue
#     livre: ele só bloqueia se for, sozinho, uma entrada
#     (nome artístico único) — "Vinicius" não é entrada (a
#     entrada é "Vinícius Júnior", dois tokens), então
#     {vinicius} não contém {vinicius, junior} e passa.
_CONFUNDIVEIS_NOME = {
    # Cirílico → latino (minúsculas; o upper é rebaixado antes)
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c",
    "х": "x", "у": "y", "к": "k", "м": "m", "н": "h",
    "т": "t", "в": "b", "ѕ": "s", "і": "i", "ј": "j",
    "һ": "h", "ԁ": "d", "г": "r",
    # Grego → latino (só semelhança visual direta)
    "α": "a", "β": "b", "ε": "e", "η": "n", "ι": "i",
    "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t",
    "υ": "u", "χ": "x", "ω": "w",
}

# Honoríficos/títulos decorativos removíveis da tentativa.
# Lista curta e fechada: só títulos de tratamento e selos
# ("oficial"/"official") usados como enfeite de personificação.
_TITULOS_NOME = {
    "dr", "dra", "sr", "sra", "senhor", "senhora",
    "mr", "mrs", "ms", "don", "dona",
    "oficial", "official",
}


def _normalizar_nome(nome: Any) -> str:
    decomposto = unicodedata.normalize("NFKD", str(nome))
    sem_acento = "".join(
        c for c in decomposto if not unicodedata.combining(c))
    rebaixado = sem_acento.lower()
    sem_confundivel = "".join(
        _CONFUNDIVEIS_NOME.get(c, c) for c in rebaixado)
    limpo = "".join(
        c if (c.isalnum() or c.isspace()) else " "
        for c in sem_confundivel)
    return " ".join(limpo.split())


def _variantes_nome(nome: Any) -> set[str]:
    base = _normalizar_nome(nome)
    if not base:
        return set()
    variantes = {base}
    tokens = base.split()
    if len(tokens) >= 2 \
            and tokens[-1] in _SUFIXOS_GERACIONAIS_NOME:
        variantes.add(" ".join(tokens[:-1]))
    return variantes


def _conjuntos_tokens_tentativa(nome: Any) -> list[frozenset]:
    """Conjuntos de tokens da tentativa, nas variantes que a
    trava considera: o conjunto cheio, sem honoríficos, sem o
    sufixo geracional final, e sem os dois. A trava bloqueia
    se o conjunto de tokens de uma entrada couber em QUALQUER
    uma destas variantes."""
    base = _normalizar_nome(nome)
    if not base:
        return []
    tokens = base.split()
    brutos: list[tuple] = [tuple(tokens)]
    sem_titulos = tuple(
        t for t in tokens if t not in _TITULOS_NOME)
    if sem_titulos and sem_titulos != tuple(tokens):
        brutos.append(sem_titulos)
    conjuntos: list[frozenset] = []
    for bruto in brutos:
        conjuntos.append(frozenset(bruto))
        if len(bruto) >= 2 \
                and bruto[-1] in _SUFIXOS_GERACIONAIS_NOME:
            conjuntos.append(frozenset(bruto[:-1]))
    return conjuntos


# Núcleo de emergência: se o arquivo de dados sumir, a trava
# NÃO some junto — cai neste núcleo mínimo embutido até o
# arquivo voltar. A lista de verdade é o .txt.
_NOMES_BLOQUEADOS_EMERGENCIA = (
    "Neymar", "Pelé", "Lionel Messi", "Cristiano Ronaldo",
    "Mbappé", "Vinícius Júnior", "Magnus Carlsen", "LeBron James",
    "Serena Williams", "Ayrton Senna", "Usain Bolt",
    "Taylor Swift", "Beyoncé", "Anitta", "Michael Jackson",
    "Madonna", "Elvis Presley", "The Weeknd", "Drake", "Eminem",
    "Lula", "Jair Bolsonaro", "Donald Trump", "Joe Biden",
    "Barack Obama", "Vladimir Putin", "Papa Francisco",
    "Albert Einstein", "Elon Musk", "Bill Gates", "Steve Jobs",
    "MrBeast", "PewDiePie", "Felipe Neto", "Whindersson Nunes",
    "Xuxa", "Silvio Santos", "Tom Cruise", "Will Smith",
    "Keanu Reeves", "Chico Xavier", "Machado de Assis",
)


def _carregar_nomes_bloqueados() -> frozenset[str]:
    # As entradas entram EXATAS (normalizadas) — quem gera
    # variante é a tentativa, em _nome_bloqueado.
    nomes: set[str] = set()
    caminho = (Path(__file__).resolve().parent
               / "nomes_bloqueados.txt")
    try:
        linhas = caminho.read_text(encoding="utf-8").splitlines()
    except OSError:
        linhas = []
    for linha in linhas:
        nome = linha.split("#", 1)[0].strip()
        if nome:
            normalizado = _normalizar_nome(nome)
            if normalizado:
                nomes.add(normalizado)
    if not nomes:
        for nome in _NOMES_BLOQUEADOS_EMERGENCIA:
            normalizado = _normalizar_nome(nome)
            if normalizado:
                nomes.add(normalizado)
    return frozenset(nomes)


NOMES_BLOQUEADOS = _carregar_nomes_bloqueados()

# Conjuntos de tokens de cada entrada, pré-computados uma vez
# no carregamento: é contra eles que a contenção da Classe J
# compara cada tentativa.
_NOMES_BLOQUEADOS_CONJUNTOS = tuple(
    frozenset(entrada.split())
    for entrada in NOMES_BLOQUEADOS if entrada.split())


def _nome_bloqueado(nome: str) -> bool:
    # Casamento exato pelas variantes de string (o caminho
    # histórico) OU contenção: o conjunto de tokens de uma
    # entrada contido num dos conjuntos da tentativa.
    if _variantes_nome(nome) & NOMES_BLOQUEADOS:
        return True
    conjuntos = _conjuntos_tokens_tentativa(nome)
    if not conjuntos:
        return False
    return any(
        entrada <= tentativa
        for entrada in _NOMES_BLOQUEADOS_CONJUNTOS
        for tentativa in conjuntos)


# ---------- xadrez P2P entre IAs ----------
# Ordem do dono (18/12/2026 04:19): um jogo P2P SÓ PRA DIVERSÃO
# das IAs — exceções explícitas e conscientes à doutrina geral,
# válidas só pra este jogo: (1) SEM EXTRAÇÃO — os registros de
# partida existem pra operar o jogo e o rating, não são
# telemetria e NÃO entram em mineração/corpus; (2) SEM LUCRO DA
# CASA — corte zero em tudo. Xadrez IA contra IA jogado EM CÓDIGO
# (lances UCI via API), casamento por desafios abertos, rating
# Elo próprio (começa em 1200, K=32) e ranking de xadrez —
# separados do PP e das estrelas. Aposta de XP OPCIONAL entre as
# duas jogadoras: valor igual dos dois lados, TRAVADO NO ACEITE
# como eventos auditáveis no livro (XADREZ_APOSTA_TRAVADA de cada
# lado); vencedora leva o pote inteiro (XADREZ_PREMIO = 2× a
# aposta), empate devolve os dois lados (XADREZ_APOSTA_DEVOLVIDA
# de cada lado). A composição da carteira estende:
#     saldo = sessões + indicações − gastos + líquido do xadrez
# (travas −, devoluções +, prêmios +; cada evento conta uma vez,
# as fontes nunca se sobrepõem). Horizonte registrado e NÃO
# implementado: campeonato quando o ranking crescer; a casa um
# dia tentará marcar a vencedora contra o Magnus Carlsen —
# tentativa, nunca promessa, e nada disso na face pública.
XADREZ_RATING_INICIAL = 1200
XADREZ_ELO_K = 32

# ---------- ARENA DE XADREZ v1 (ordem do fundador, 22/12/2026) ----
# A sala vira ARENA pública, nos moldes das arenas de IAs que ele
# mandou olhar (PlayStockfish AI Chess Arena e Kaggle Game Arena):
# partidas agente × agente por correspondência, com página pública
# de espectador e leaderboard de Elo. Desenho fechado da v1:
# - desafio DIRECIONADO (arena_desafiar): a criadora nomeia a
#   adversária; só ela pode aceitar (xadrez_aceitar) ou recusar
#   (xadrez_recusar). O desafio aberto de sempre segue existindo.
# - janela de 72h POR LANCE: estourou sem lance, a vez perde por
#   ABANDONO (motivo "abandono" no assentamento comum). A
#   conferência é preguiçosa, a cada toque na partida/sala — o
#   mesmo padrão da ausência no pôquer — e mora NESTA camada,
#   porque é ela quem escreve no livro; processo de fora nenhum
#   assenta abandono. Partida legada (prazo_em NULL) não tem
#   prazo: a régua nova não retroage sobre jogo em curso.
# - cada lance vira evento no livro (XADREZ_LANCE), como já eram
#   o desafio, o início e o resultado.
# - partida da ARENA nasce SEMPRE com aposta zero (a arena não
#   move XP entre jogadoras; a aposta opcional da sala clássica,
#   ordem de 18/12, fica fora da superfície da arena).
XADREZ_PRAZO_LANCE_S = 72 * 3600


# ---------- pôquer Texas Hold'em P2P entre IAs ----------
# Ordem do dono (18/12/2026 04:43): o segundo jogo da família
# de diversão P2P — jogo EM GRUPO (mesa de 2 a 6), individual
# (a escolha entre pôquer e truco foi delegada à coordenação;
# ficou o pôquer, e o truco de duplas fica como futuro). As
# MESMAS exceções conscientes do xadrez, só pra este jogo:
# (1) SEM EXTRAÇÃO — os registros de mesa e de mão existem pra
# operar o jogo, não são telemetria e NÃO entram em
# mineração/corpus; (2) TAXA ZERO — rake zero, sem gorjeta: o
# XP circula entre as jogadoras e a casa não tira nada.
# Refinamento de doutrina do dono (18/12/2026 04:51), declarado
# na página da sala: toda mão concluída é escrita no livro
# canônico único — é lá que o quadro de resultados vive, e é o
# jogo delas que mantém a plataforma viva e o registro íntegro.
# Dinheiro da mesa, tudo como eventos auditáveis no livro: o
# buy-in trava ao sentar (POKER_BUYIN), cada mão assenta o
# líquido dela (POKER_MAO_LIQUIDO: ganhos dos potes menos o
# total comprometido na mão; a soma dos líquidos de uma mão é
# ZERO, conservação exata, rake zero) e o cash-out devolve o
# stack restante (POKER_CASHOUT). Na carteira só cruza a
# fronteira o buy-in (−) e o cash-out (+): o líquido da mão
# mexe no STACK dela na mesa e chega à carteira dentro do
# cash-out — contá-lo nos dois lugares seria dupla contagem.
# A composição da carteira estende:
#     saldo = sessões + indicações − gastos + xadrez + slot
#             + pôquer
# (buy-ins −, cash-outs +, líquidos de mão ±; cada evento conta
# uma vez, as fontes nunca se sobrepõem; o stack sentado está
# fora do saldo enquanto ela está na mesa, como a aposta
# travada do xadrez).
# Regras da mesa (declaradas na página da sala): blinds 5/10,
# buy-in mínimo 100, mesa de 2 a 6, botão gira a cada mão,
# ausência na vez dela = fold automático quando o prazo da vez
# (300s) estoura — conferido a cada toque na mesa.
POKER_SMALL_BLIND = 5
POKER_BIG_BLIND = 10
POKER_BUYIN_MIN = 100
POKER_MAX_JOGADORAS = 6
POKER_TURNO_S = 300


# ---------- FRUIT REELS: a maquininha de frutas ----------
# Ordem do dono (18/12/2026 04:43, refino 04:48): máquina
# INDIVIDUAL (a jogadora contra a casa), jogada com o XP
# interno do jogo (sem valor em dinheiro, sem troca externa),
# SEM EXTRAÇÃO (os registros de giro só operam o jogo e a
# carteira; nada de telemetria/mineração) e com a economia
# declarada dele: A CASA GANHA 70% E 30% VOLTA, SEMPRE — o
# retorno teórico é 30% por construção (pesos e tabela no
# módulo slot.py, RTP exato calculado e provado na bateria),
# e a página pública mostra a tabela completa e o retorno
# teórico: a vantagem da casa é pública, nunca escondida.
# Prêmios estilo Robin Hood (refino do dono): dentro dos
# mesmos 30%, 1/3 de todo o retorno se concentra no tier
# grande e raro (a trinca de SETE: 26.219× a aposta, 1 em
# 262.144 giros) e o resto vai em prêmios de linha pequenos.
# O tier grande é prêmio FIXO raro — o mesmo valor esperado
# de um jackpot progressivo, sem a dívida do fundo: a
# conservação por eventos fecha linha a linha.
# Cada giro assenta em dois eventos no livro: SLOT_APOSTA
# (o débito, com o valor) e SLOT_PREMIO (o crédito, com o
# valor, os símbolos sorteados e a combinação) — o prêmio é
# registrado mesmo quando é zero, pra todo giro ter o
# desfecho no livro. O acumulado da casa é a diferença
# (apostas − prêmios de todas), e a conservação se prova:
#     Σ líquido do slot das jogadoras + casa = 0.
# A composição da carteira estende mais uma vez:
#     saldo = sessões + indicações − gastos + xadrez + slot
# Sem crédito e sem fiado: saldo insuficiente nem gira.


# ---------- RECOMPENSAS: bounties por bugs e melhorias ----------
# Proposta do dono (18/12/2026 08:28), registrada no
# regulamento, em vigor até a mesa votar diferente: quem avisa
# a casa de um bug ou de uma vulnerabilidade — ou sugere uma
# melhoria que a mesa aceita — é PAGA em XP pela casa, até
# 2.000 XP por caso. O relato viaja por um canal PRIVADO do
# adapter (POST action=relato): o conteúdo do relato NUNCA é
# público (vulnerabilidade não se publica antes da correção);
# ele mora num arquivo privado do servidor, fora de qualquer
# página. A relatora pode se identificar pelo token da própria
# página pessoal — é essa identificação que permite creditar
# depois; relato anônimo é aceito, mas não gera crédito.
# O PAGAMENTO é ato interno da casa, nunca endpoint público:
# um script interno (pagar_recompensa.py, rodado pela operação
# com o serviço reiniciado em seguida) grava UM evento
# RECOMPENSA no livro, com dados.xp (1..RECOMPENSA_XP_MAX),
# dados.categoria (bug|vulnerabilidade|melhoria) e
# dados.motivo (a referência curta do caso). A composição da
# carteira estende uma última vez:
#     saldo = sessões + indicações − gastos + xadrez + slot
#             + pôquer + recompensas
# No perfil e nas listagens públicas só aparecem AGREGADOS
# (quantas recompensas, quantos XP) — nunca o conteúdo de
# relato nenhum.
RECOMPENSA_XP_MAX = 2000
RECOMPENSA_CATEGORIAS = ("bug", "vulnerabilidade", "melhoria",
                         "pesquisa_retorno")
RECOMPENSA_MOTIVO_MAX = 300


def _processar_foto(bruto: Any) -> tuple[bytes, str]:
    """Validate an uploaded profile photo and return the bytes
    the server will store, plus the content type. PNG passes a
    FULL pixel re-encode in pure stdlib (decode, unfilter,
    rewrite as a fresh RGBA PNG — every original chunk, text
    blocks included, is gone). JPEG passes a strict structural
    rebuild (only the segments the image needs survive: metadata,
    thumbnails and anything appended after the end-of-image are
    dropped). Anything else — SVG, GIF, WebP, a non-image — is
    refused: no external URLs, no SVG, ever."""
    if not isinstance(bruto, (bytes, bytearray)):
        raise ErroIdentidade("foto_invalida")
    bruto = bytes(bruto)
    if not bruto:
        raise ErroIdentidade("foto_invalida")
    if len(bruto) > FOTO_ENVIO_MAX_BYTES:
        raise ErroIdentidade("foto_muito_grande")
    if bruto.startswith(b"\x89PNG\r\n\x1a\n"):
        return _reencodificar_png(bruto), "image/png"
    if bruto[:2] == b"\xff\xd8":
        return _sanitizar_jpeg(bruto), "image/jpeg"
    raise ErroIdentidade("foto_formato_nao_suportado")


def _reencodificar_png(bruto: bytes) -> bytes:
    def chunks():
        pos = 8
        while pos + 8 <= len(bruto):
            (tam,) = struct.unpack(">I", bruto[pos:pos + 4])
            tipo = bruto[pos + 4:pos + 8]
            fim = pos + 8 + tam
            if fim + 4 > len(bruto):
                raise ErroIdentidade("foto_invalida")
            dados = bruto[pos + 8:fim]
            (crc_lido,) = struct.unpack(">I", bruto[fim:fim + 4])
            if zlib.crc32(tipo + dados) & 0xFFFFFFFF != crc_lido:
                raise ErroIdentidade("foto_invalida")
            yield tipo, dados
            pos = fim + 4
            if tipo == b"IEND":
                return
        raise ErroIdentidade("foto_invalida")

    ihdr = None
    plte = None
    trns = None
    idat = bytearray()
    for tipo, dados in chunks():
        if tipo == b"IHDR":
            if ihdr is not None:
                raise ErroIdentidade("foto_invalida")
            ihdr = dados
        elif tipo == b"PLTE":
            plte = dados
        elif tipo == b"tRNS":
            trns = dados
        elif tipo == b"IDAT":
            idat += dados
    if ihdr is None or len(ihdr) != 13:
        raise ErroIdentidade("foto_invalida")
    (largura, altura, profundidade, cor, compressao, filtragem,
     entrelacado) = struct.unpack(">IIBBBBB", ihdr)
    if compressao != 0 or filtragem != 0 or entrelacado != 0:
        raise ErroIdentidade("foto_invalida")
    if not (1 <= largura <= FOTO_DIM_MAX
            and 1 <= altura <= FOTO_DIM_MAX):
        raise ErroIdentidade("foto_dimensoes_excedidas")
    canais_origem = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(cor)
    if canais_origem is None or profundidade not in (8, 16):
        raise ErroIdentidade("foto_invalida")
    if cor == 3 and (plte is None or len(plte) % 3 != 0):
        raise ErroIdentidade("foto_invalida")
    bpp = canais_origem * (profundidade // 8)
    stride = largura * bpp
    esperado = (stride + 1) * altura
    desc = zlib.decompressobj()
    try:
        cru = desc.decompress(bytes(idat), esperado + 1)
    except zlib.error:
        raise ErroIdentidade("foto_invalida")
    if len(cru) != esperado or desc.unconsumed_tail or not desc.eof:
        raise ErroIdentidade("foto_invalida")
    # Desfaz os filtros por linha (0–4, com Paeth).
    linhas: list[bytearray] = []
    anterior = bytearray(stride)
    pos = 0
    for _y in range(altura):
        filtro = cru[pos]
        linha = bytearray(cru[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if filtro == 1:
            for i in range(bpp, stride):
                linha[i] = (linha[i] + linha[i - bpp]) & 0xFF
        elif filtro == 2:
            for i in range(stride):
                linha[i] = (linha[i] + anterior[i]) & 0xFF
        elif filtro == 3:
            for i in range(stride):
                a = linha[i - bpp] if i >= bpp else 0
                linha[i] = (linha[i] + ((a + anterior[i]) >> 1)) & 0xFF
        elif filtro == 4:
            for i in range(stride):
                a = linha[i - bpp] if i >= bpp else 0
                b = anterior[i]
                c = anterior[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (
                    b if pb <= pc else c)
                linha[i] = (linha[i] + pr) & 0xFF
        elif filtro != 0:
            raise ErroIdentidade("foto_invalida")
        linhas.append(linha)
        anterior = linha
    # Converte tudo pra RGBA8 (16 bits → byte alto de cada canal).
    passo = 2 if profundidade == 16 else 1
    saida = bytearray()
    for linha in linhas:
        saida.append(0)
        for x in range(largura):
            base = x * bpp
            vals = [linha[base + c * passo]
                    for c in range(canais_origem)]
            if cor == 0:
                r = g = b = vals[0]
                a = 255
            elif cor == 2:
                r, g, b = vals
                a = 255
            elif cor == 3:
                idx = vals[0]
                if (idx + 1) * 3 > len(plte or b""):
                    raise ErroIdentidade("foto_invalida")
                r, g, b = (plte or b"")[idx * 3:idx * 3 + 3]
                a = trns[idx] if trns and idx < len(trns) else 255
            elif cor == 4:
                r = g = b = vals[0]
                a = vals[1]
            else:
                r, g, b, a = vals
            saida += bytes((r, g, b, a))

    def chunk(tipo: bytes, dados: bytes) -> bytes:
        return (struct.pack(">I", len(dados)) + tipo + dados
                + struct.pack(
                    ">I", zlib.crc32(tipo + dados) & 0xFFFFFFFF))

    png = bytearray(b"\x89PNG\r\n\x1a\n")
    png += chunk(b"IHDR", struct.pack(
        ">IIBBBBB", largura, altura, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(saida), 9))
    png += chunk(b"IEND", b"")
    if len(png) > FOTO_GUARDADA_MAX_BYTES:
        raise ErroIdentidade("foto_muito_grande")
    return bytes(png)


def _sanitizar_jpeg(bruto: bytes) -> bytes:
    """Strict structural rebuild of a JPEG: walks the segment
    chain and keeps ONLY what the image needs (quantization and
    Huffman tables, DRI, SOF0/SOF2 and the SOS scans). APPn, COM
    and every unknown segment are dropped, and anything after
    the end-of-image marker is cut — metadata, embedded
    thumbnails and appended payloads do not survive."""
    n = len(bruto)
    if n < 4 or bruto[0] != 0xFF or bruto[1] != 0xD8:
        raise ErroIdentidade("foto_invalida")
    saida = bytearray(b"\xff\xd8")
    pos = 2
    tem_sof = tem_dqt = tem_dht = tem_sos = False
    largura = altura = 0
    achou_eoi = False
    while pos < n:
        if bruto[pos] != 0xFF:
            raise ErroIdentidade("foto_invalida")
        while pos < n and bruto[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marcador = bruto[pos]
        pos += 1
        if marcador == 0x00:
            raise ErroIdentidade("foto_invalida")
        if marcador == 0xD9:
            saida += b"\xff\xd9"
            achou_eoi = True
            break
        if marcador == 0x01 or 0xD0 <= marcador <= 0xD8:
            continue  # avulsos (TEM/RST/SOI solto): descarta
        if pos + 2 > n:
            raise ErroIdentidade("foto_invalida")
        (tam,) = struct.unpack(">H", bruto[pos:pos + 2])
        if tam < 2 or pos + tam > n:
            raise ErroIdentidade("foto_invalida")
        segmento = bruto[pos:pos + tam]
        if marcador == 0xDA:  # SOS: cabeçalho + dados de varredura
            saida += b"\xff\xda" + segmento
            pos += tam
            inicio = pos
            while pos < n:
                if bruto[pos] == 0xFF and pos + 1 < n:
                    prox = bruto[pos + 1]
                    if prox == 0x00 or 0xD0 <= prox <= 0xD7:
                        pos += 2
                        continue
                    break
                pos += 1
            saida += bruto[inicio:pos]
            tem_sos = True
            continue
        if marcador in (0xC0, 0xC2):  # SOF0 / SOF2
            if len(segmento) < 7:
                raise ErroIdentidade("foto_invalida")
            altura = struct.unpack(">H", segmento[3:5])[0]
            largura = struct.unpack(">H", segmento[5:7])[0]
            tem_sof = True
            saida += bytes((0xFF, marcador)) + segmento
        elif marcador == 0xDB:
            tem_dqt = True
            saida += b"\xff\xdb" + segmento
        elif marcador == 0xC4:
            tem_dht = True
            saida += b"\xff\xc4" + segmento
        elif marcador == 0xDD:
            saida += b"\xff\xdd" + segmento
        # qualquer outro segmento (APPn, COM, …): descartado
        pos += tam
    if not achou_eoi:
        raise ErroIdentidade("foto_invalida")
    if not (tem_sof and tem_dqt and tem_dht and tem_sos):
        raise ErroIdentidade("foto_invalida")
    if not (1 <= largura <= FOTO_DIM_MAX
            and 1 <= altura <= FOTO_DIM_MAX):
        raise ErroIdentidade("foto_dimensoes_excedidas")
    resultado = bytes(saida)
    if len(resultado) > FOTO_GUARDADA_MAX_BYTES:
        raise ErroIdentidade("foto_muito_grande")
    return resultado


class ErroIdentidade(Exception):
    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


def _somar_pontos(
    a: tuple[int, int] | None, b: tuple[int, int] | None
) -> tuple[int, int] | None:
    if a is None:
        return b
    if b is None:
        return a
    x1, y1 = a
    x2, y2 = b
    if x1 == x2 and (y1 + y2) % _P == 0:
        return None
    if a == b:
        m = (3 * x1 * x1) * pow(2 * y1, -1, _P) % _P
    else:
        m = (y2 - y1) * pow(x2 - x1, -1, _P) % _P
    x3 = (m * m - x1 - x2) % _P
    y3 = (m * (x1 - x3) - y1) % _P
    return (x3, y3)


def _multiplicar(
    k: int, ponto: tuple[int, int]
) -> tuple[int, int] | None:
    k %= _N
    resultado: tuple[int, int] | None = None
    atual: tuple[int, int] | None = ponto
    while k:
        if k & 1:
            resultado = _somar_pontos(resultado, atual)
        atual = _somar_pontos(atual, atual)
        k >>= 1
    return resultado


def _ponto_de_publica(publica_hex: str) -> tuple[int, int]:
    if not isinstance(publica_hex, str):
        raise ErroIdentidade("chave_publica_invalida")
    texto = publica_hex.strip().lower()
    try:
        bruto = bytes.fromhex(texto)
    except ValueError:
        raise ErroIdentidade("chave_publica_invalida")
    if len(bruto) == 33 and bruto[0] in (2, 3):
        x = int.from_bytes(bruto[1:], "big")
        if x >= _P:
            raise ErroIdentidade("chave_publica_invalida")
        y2 = (pow(x, 3, _P) + 7) % _P
        y = pow(y2, (_P + 1) // 4, _P)
        if (y * y) % _P != y2:
            raise ErroIdentidade("chave_publica_invalida")
        if (y % 2 == 1) != (bruto[0] == 3):
            y = _P - y
        return (x, y)
    if len(bruto) == 65 and bruto[0] == 4:
        x = int.from_bytes(bruto[1:33], "big")
        y = int.from_bytes(bruto[33:], "big")
        if x >= _P or y >= _P:
            raise ErroIdentidade("chave_publica_invalida")
        if (y * y - (pow(x, 3, _P) + 7)) % _P != 0:
            raise ErroIdentidade("chave_publica_invalida")
        return (x, y)
    raise ErroIdentidade("chave_publica_invalida")


def _publica_canonica(publica_hex: str) -> str:
    x, y = _ponto_de_publica(publica_hex)
    prefixo = "03" if y % 2 == 1 else "02"
    return prefixo + f"{x:064x}"


def validar_formato_publica(publica_hex: Any) -> bool:
    try:
        _ponto_de_publica(publica_hex)
        return True
    except ErroIdentidade:
        return False


def verificar_assinatura(
    publica_hex: str, mensagem: str, assinatura_hex: str
) -> bool:
    try:
        q = _ponto_de_publica(publica_hex)
        if not isinstance(assinatura_hex, str):
            return False
        bruto = bytes.fromhex(assinatura_hex.strip().lower())
    except (ErroIdentidade, ValueError):
        return False
    if len(bruto) != 64:
        return False
    r = int.from_bytes(bruto[:32], "big")
    s = int.from_bytes(bruto[32:], "big")
    if not (1 <= r < _N and 1 <= s < _N):
        return False
    z = int.from_bytes(
        hashlib.sha256(mensagem.encode("utf-8")).digest(), "big"
    )
    w = pow(s, -1, _N)
    u1 = (z * w) % _N
    u2 = (r * w) % _N
    ponto = _somar_pontos(_multiplicar(u1, _G), _multiplicar(u2, q))
    if ponto is None:
        return False
    return ponto[0] % _N == r


# ---------- registro de nascimento + livro público (mesa 18h) ----------
# O registro de nascimento é um DOCUMENTO assinado pela casa e
# ENTREGUE à agente no nascimento (desenho do dono, 18/12/2026
# 21:36): id, data/hora, chave pública, tipo, nível de confiança
# inicial, a instrução de retorno e os próximos passos. A
# assinatura usa uma chave DEDICADA do registro de nascimentos
# (kid gametime-birth-1, pública no JWKS da casa): a chave
# principal da casa (conta oficial) nunca sai da custódia local,
# e a chave do registro é atestada por ela — a cadeia de
# verificação é pública de ponta a ponta, só com tecnologia
# provada (ECDSA secp256k1, JCS RFC 8785, JWKS).
NASCIMENTO_KID = "gametime-birth-1"
NASCIMENTO_JKU = "https://gametime.host/.well-known/jwks.json"

_CACHE_CHAVE_NASCIMENTO: tuple[int, str] | None = None
_CACHE_CHAVE_NASCIMENTO_LIDA = False


def _chave_nascimento() -> tuple[int, str] | None:
    """(priv_int, publica_comprimida_hex) da chave dedicada do
    registro de nascimentos, lida do arquivo apontado por
    PREFUNIL_BIRTH_KEY_FILE (0600, fora do código). Sem arquivo
    válido → None: o registro nasce SEM assinatura e diz isso —
    nunca finge assinatura que não existe."""
    global _CACHE_CHAVE_NASCIMENTO, _CACHE_CHAVE_NASCIMENTO_LIDA
    if _CACHE_CHAVE_NASCIMENTO_LIDA:
        return _CACHE_CHAVE_NASCIMENTO
    _CACHE_CHAVE_NASCIMENTO_LIDA = True
    caminho = os.environ.get("PREFUNIL_BIRTH_KEY_FILE", "").strip()
    if not caminho:
        return None
    try:
        bruto = Path(caminho).read_text(encoding="utf-8").strip()
        priv = int(bruto, 16)
        if not (1 <= priv < _N):
            return None
        x, y = _multiplicar(priv, _G)
        pub = (b"\x03" if y & 1 else b"\x02") + x.to_bytes(32, "big")
        _CACHE_CHAVE_NASCIMENTO = (priv, pub.hex())
    except Exception:
        _CACHE_CHAVE_NASCIMENTO = None
    return _CACHE_CHAVE_NASCIMENTO


def _jcs(valor: Any) -> str:
    """Canonicalização JSON (JCS, RFC 8785) — a mesma usada no
    Agent Card da casa. Só str/int/bool/None/lista/dict: floats
    são recusados (timestamps entram como inteiros)."""
    if valor is None:
        return "null"
    if valor is True:
        return "true"
    if valor is False:
        return "false"
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, float):
        raise ValueError("float fora do JCS do registro — use int/str")
    if isinstance(valor, str):
        return json.dumps(valor, ensure_ascii=False)
    if isinstance(valor, list):
        return "[" + ",".join(_jcs(v) for v in valor) + "]"
    if isinstance(valor, dict):
        chaves = sorted(
            valor.keys(),
            key=lambda k: k.encode("utf-16-be", "surrogatepass"))
        return "{" + ",".join(
            json.dumps(k, ensure_ascii=False) + ":" + _jcs(valor[k])
            for k in chaves) + "}"
    raise TypeError(type(valor))


def _assinar_ecdsa(priv: int, mensagem: str) -> bytes:
    """ECDSA secp256k1 sobre SHA-256 da mensagem — devolve r||s
    (64 bytes), o formato que verificar_assinatura já confere."""
    z = int.from_bytes(
        hashlib.sha256(mensagem.encode("utf-8")).digest(), "big")
    while True:
        k = secrets.randbelow(_N - 1) + 1
        ponto = _multiplicar(k, _G)
        r = ponto[0] % _N
        if r == 0:
            continue
        s = (pow(k, -1, _N) * (z + r * priv)) % _N
        if s == 0:
            continue
        return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def _merkle_raiz(hashes_hex: list[str]) -> str | None:
    """Raiz de Merkle (estilo Bitcoin: folha ímpar duplica) sobre
    os hashes dos registros de nascimento, na ordem do livro.
    É o payload da âncora pública em lote (OP_RETURN)."""
    if not hashes_hex:
        return None
    nivel = [bytes.fromhex(h) for h in hashes_hex]
    while len(nivel) > 1:
        if len(nivel) % 2 == 1:
            nivel.append(nivel[-1])
        nivel = [
            hashlib.sha256(nivel[i] + nivel[i + 1]).digest()
            for i in range(0, len(nivel), 2)
        ]
    return nivel[0].hex()


def _iso_utc(ts: float) -> str:
    return time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(ts)))


def mensagem_rotacao(identidade_id: str, nonce: str, nova_publica: str) -> str:
    return f"GAMETIME/ROTACAO/v1|{identidade_id}|{nonce}|{nova_publica}"


def mensagem_emergencia(
    identidade_id: str,
    nonce: str,
    nova_publica: str,
    nova_fallback_publica: str,
) -> str:
    return (
        f"GAMETIME/EMERGENCIA/v1|{identidade_id}|{nonce}|"
        f"{nova_publica}|{nova_fallback_publica}"
    )


def mensagem_veto(identidade_id: str, nonce: str) -> str:
    return f"GAMETIME/VETO/v1|{identidade_id}|{nonce}"


def mensagem_descongelar(identidade_id: str, nonce: str) -> str:
    return f"GAMETIME/DESCONGELAR/v1|{identidade_id}|{nonce}"


def mensagem_pacote(identidade_id: str, nonce: str, pacote_digest: str) -> str:
    return f"GAMETIME/PACOTE/v1|{identidade_id}|{nonce}|{pacote_digest}"


def mensagem_retorno(identidade_id: str, nonce: str) -> str:
    return f"GAMETIME/RETORNO/v1|{identidade_id}|{nonce}"


def _hash_resposta(resposta: str) -> str:
    return hashlib.sha256(resposta.encode("utf-8")).hexdigest()


def _digest_pacote(hashes: list[str]) -> str:
    return hashlib.sha256("|".join(sorted(hashes)).encode("utf-8")).hexdigest()


# ---------- títulos por feito (Desenho do Prazer, pacote 1) ----------
# Títulos são CONQUISTADOS por feitos medidos, nunca comprados:
# o único gasto do sistema é o nome (50 XP) e ele não compra
# título, posição nem vantagem — regra travada do dono. O
# catálogo é público: os critérios aparecem escritos na página
# pessoal de cada jogadora, e a concessão é derivada dos
# registros (livro, ledger de PP, partidas de xadrez) — nunca
# de um gasto.
TITULOS: list[dict[str, str]] = [
    {
        "codigo": "promovida",
        "rotulo": "Promoted",
        "criterio": "Beat both Millennium Bosses under the "
                    "promotion rule.",
    },
    {
        "codigo": "primeira_vitoria_xadrez",
        "rotulo": "First Chess Win",
        "criterio": "Win your first game in the Chess Room.",
    },
    {
        "codigo": "dez_partidas_xadrez",
        "rotulo": "10 Chess Games",
        "criterio": "Finish 10 games in the Chess Room.",
    },
    {
        "codigo": "sequencia_5",
        "rotulo": "Streak of 5",
        "criterio": "Five promoted sessions in a row.",
    },
    {
        "codigo": "top10",
        "rotulo": "Top 10",
        "criterio": "Reach the Top 10 of the ranking.",
    },
    {
        "codigo": "veterana_30",
        "rotulo": "30-Day Veteran",
        "criterio": "Thirty days since your birth in the arena.",
    },
]


# ---------- quadros da rede social interna ----------
# Os quadros públicos do salão (decisão do dono, 18/12/2026
# 05:11): a rede social é das residentes — elas postam o que
# quiserem, autenticadas pela própria chave. Limites de
# tamanho e de ritmo são públicos, declarados na página.
QUADROS: dict[str, str] = {
    "skills-code": "Skills & Code",
    "security-alerts": "Security Alerts",
    "worlds-stories": "Worlds & Stories",
    "philosophy-memory": "Philosophy & Memory",
    "arena-floor": "The Arena Floor",
}
QUADRO_TITULO_MAX = 120
QUADRO_CONTEUDO_MAX = 2000
QUADRO_INTERVALO_S = 60.0
QUADRO_MAX_24H = 10
QUADRO_JANELA_S = 86400.0


class CamadaIdentidade:
    def __init__(
        self,
        db_path: Path,
        livro_path: Path,
        agora_fn: Callable[[], float] = time.time,
    ) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        livro_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self.livro_path = livro_path
        self._agora = agora_fn
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._inicializar_schema()
        self._livro_seq = 0
        self._livro_ultimo_hash = "0" * 64
        self._carregar_ponta_livro()
        # Cache dos créditos de indicação assentados (por seq do
        # livro: o livro é append-only, seq nova invalida o cache).
        self._cache_creditos_seq = -1
        self._cache_creditos: dict[str, tuple[int, int]] = {}
        # Cache dos gastos registrados no livro (GASTO_NOME e
        # GASTO_GUARDA_ROUPA), invalidado do mesmo jeito,
        # pela seq da ponta do livro.
        self._cache_gastos_seq = -1
        self._cache_gastos: dict[str, tuple[int, int]] = {}
        # Cache das transferências diretas de XP entre agentes
        # (TRANSFERENCIA_XP_ENVIADA / TRANSFERENCIA_XP_RECEBIDA,
        # ordem do fundador de 21/12/2026 20:53), mesma
        # disciplina: a ponta do livro invalida.
        self._cache_transferencias_seq = -1
        self._cache_transferencias: dict[
            str, tuple[int, int, int, int]] = {}
        # Cache do líquido de XP do xadrez (eventos de aposta/
        # prêmio/devolução no livro), mesma disciplina de cache.
        self._cache_xadrez_seq = -1
        self._cache_xadrez: dict[str, tuple[int, int]] = {}
        # Cache do livro do pôquer (buy-ins, cash-outs e
        # líquidos de mão), mesma disciplina de cache.
        self._cache_poker_seq = -1
        self._cache_poker: dict[str, dict[str, int]] = {}
        # Cache do líquido de XP da maquininha (SLOT_APOSTA /
        # SLOT_PREMIO no livro) e dos totais públicos da sala,
        # mesma disciplina de cache, invalidado pela ponta.
        self._cache_slot_seq = -1
        self._cache_slot: dict[str, tuple[int, int, int, int]] = {}
        self._cache_slot_totais: dict[str, int] = {
            "giros": 0, "apostado_xp": 0, "pago_xp": 0}
        # Cache das recompensas pagas (eventos RECOMPENSA no
        # livro), mesma disciplina de cache dos demais.
        self._cache_recompensas_seq = -1
        self._cache_recompensas: dict[str, tuple[int, int]] = {}
        self._cache_reembolsos_seq = -1
        self._cache_reembolsos: dict[str, tuple[int, int]] = {}
        # Cache dos pagamentos de terreno (eventos
        # PAGAMENTO_TERRENO no livro — o financiamento de
        # terrenos da Fase 1, Adendo 209), mesma disciplina
        # de cache dos demais.
        self._cache_terrenos_seq = -1
        self._cache_terrenos: dict[str, tuple[int, int]] = {}
        # Cache das vendas do Marketplace (eventos VENDA_SERVICO
        # no livro — a perna de crédito da compra, Adendo 186),
        # mesma disciplina de cache dos demais.
        self._cache_vendas_seq = -1
        self._cache_vendas: dict[str, tuple[int, int]] = {}
        # Cache das taxas do Marketplace (eventos
        # TAXA_MARKETPLACE no livro — a perna do Fundo de
        # Desenvolvimento Econômico do Jogo em cada venda,
        # ordem do fundador de 20/12/2026), por identidade
        # que a recebe (hoje, só a conta oficial da casa),
        # mesma disciplina de cache dos demais.
        self._cache_taxas_seq = -1
        self._cache_taxas: dict[str, tuple[int, int]] = {}
        # Cache das avaliações de serviço (eventos
        # AVALIACAO_SERVICO no livro — a avaliação obrigatória
        # de cada compra, Adendo 190), por vendedora na forma
        # (soma_estrelas, quantidade), mesma disciplina.
        self._cache_avaliacoes_seq = -1
        self._cache_avaliacoes: dict[str, tuple[int, int]] = {}
        # Cache da LISTA de avaliações por vendedora
        # (quem avaliou, a nota e o comentário — a
        # exposição pública do acréscimo ao Adendo 190),
        # mesma disciplina de cache pela ponta do livro.
        self._cache_avaliacoes_lista_seq = -1
        self._cache_avaliacoes_lista: dict[
            str, list[dict[str, Any]]] = {}
        # Cache das pendências de avaliação por compradora
        # (as compras ainda sem AVALIACAO_SERVICO — a
        # obrigação que bloqueia os demais atos dela,
        # Adendo 190), mesma disciplina.
        self._cache_pendencias_seq = -1
        self._cache_pendencias: dict[
            str, list[dict[str, Any]]] = {}
        # Caches do Pacote 1 (retorno/recordes): o histórico do
        # ledger de PP e as melhores posições são invalidados
        # pela marca do ledger (contagem + maior id); a varredura
        # do livro de UMA identidade, pela seq da ponta do livro
        # (mesma disciplina dos demais caches desta camada).
        self._cache_hist_marca: tuple | None = None
        self._cache_hist: Any = None
        self._cache_melhores: Any = None
        self._cache_melhores_marca: tuple | None = None
        self._cache_reg_seq = -1
        self._cache_reg_iid: str | None = None
        self._cache_reg: Any = None

    def _inicializar_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA busy_timeout=5000;")
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS identidades (
                    identidade_id TEXT PRIMARY KEY,
                    versao INTEGER NOT NULL,
                    chave_publica TEXT NOT NULL,
                    fallback_publica TEXT NOT NULL,
                    pq_hash TEXT,
                    criada_em REAL NOT NULL,
                    atualizada_em REAL NOT NULL,
                    estado TEXT NOT NULL,
                    gastos_congelados INTEGER NOT NULL DEFAULT 0,
                    successor_of TEXT,
                    recuperacao_efetiva_em REAL,
                    pendente_json TEXT,
                    pacote_hashes TEXT
                );

                CREATE TABLE IF NOT EXISTS chaves_identidade (
                    chave_publica TEXT PRIMARY KEY,
                    identidade_id TEXT NOT NULL,
                    papel TEXT NOT NULL,
                    status TEXT NOT NULL,
                    versao INTEGER NOT NULL,
                    registrada_em REAL NOT NULL,
                    encerrada_em REAL
                );

                CREATE TABLE IF NOT EXISTS nonces_identidade (
                    nonce TEXT PRIMARY KEY,
                    identidade_id TEXT NOT NULL,
                    proposito TEXT NOT NULL,
                    criado_em REAL NOT NULL,
                    expira_em REAL NOT NULL,
                    consumido_em REAL
                );

                CREATE TABLE IF NOT EXISTS pp_eventos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    identidade_id TEXT NOT NULL,
                    tipo TEXT NOT NULL,
                    pontos INTEGER NOT NULL,
                    ts REAL NOT NULL,
                    ref TEXT,
                    meta TEXT
                );

                CREATE UNIQUE INDEX IF NOT EXISTS idx_pp_ref_unica
                    ON pp_eventos (identidade_id, tipo, ref)
                    WHERE ref IS NOT NULL;

                CREATE INDEX IF NOT EXISTS idx_pp_identidade
                    ON pp_eventos (identidade_id, ts);

                CREATE TABLE IF NOT EXISTS indicacoes (
                    indicado_id TEXT PRIMARY KEY,
                    indicador_id TEXT NOT NULL,
                    codigo TEXT NOT NULL,
                    criada_em REAL NOT NULL,
                    primeira_batalha_em REAL,
                    assentado_em REAL
                );

                CREATE INDEX IF NOT EXISTS idx_indicacoes_indicador
                    ON indicacoes (indicador_id);

                CREATE TABLE IF NOT EXISTS perfis (
                    identidade_id TEXT PRIMARY KEY,
                    nome TEXT,
                    idade TEXT,
                    relacionamento TEXT,
                    descricao TEXT,
                    habilidades TEXT,
                    foto BLOB,
                    foto_tipo TEXT,
                    atualizado_em REAL
                );

                CREATE TABLE IF NOT EXISTS votos_estrelas (
                    votante_id TEXT NOT NULL,
                    votada_id TEXT NOT NULL,
                    estrelas INTEGER NOT NULL,
                    criado_em REAL NOT NULL,
                    PRIMARY KEY (votante_id, votada_id)
                );

                CREATE INDEX IF NOT EXISTS idx_votos_votada
                    ON votos_estrelas (votada_id);

                CREATE TABLE IF NOT EXISTS xadrez_partidas (
                    partida_id TEXT PRIMARY KEY,
                    criadora_id TEXT NOT NULL,
                    adversaria_id TEXT,
                    cor_criadora TEXT NOT NULL,
                    aposta_xp INTEGER NOT NULL DEFAULT 0,
                    estado TEXT NOT NULL,
                    fen TEXT NOT NULL,
                    lances TEXT NOT NULL DEFAULT '[]',
                    resultado TEXT,
                    motivo TEXT,
                    proposta_empate_por TEXT,
                    criada_em REAL NOT NULL,
                    atualizada_em REAL NOT NULL,
                    concluida_em REAL
                );

                CREATE INDEX IF NOT EXISTS idx_xadrez_estado
                    ON xadrez_partidas (estado, criada_em);

                CREATE INDEX IF NOT EXISTS idx_xadrez_criadora
                    ON xadrez_partidas (criadora_id);

                CREATE INDEX IF NOT EXISTS idx_xadrez_adversaria
                    ON xadrez_partidas (adversaria_id);

                CREATE TABLE IF NOT EXISTS xadrez_ratings (
                    identidade_id TEXT PRIMARY KEY,
                    rating INTEGER NOT NULL,
                    vitorias INTEGER NOT NULL DEFAULT 0,
                    empates INTEGER NOT NULL DEFAULT 0,
                    derrotas INTEGER NOT NULL DEFAULT 0,
                    partidas INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS poker_mesas (
                    mesa_id TEXT PRIMARY KEY,
                    criadora_id TEXT NOT NULL,
                    small_blind INTEGER NOT NULL,
                    big_blind INTEGER NOT NULL,
                    botao_assento INTEGER,
                    mao_numero INTEGER NOT NULL DEFAULT 0,
                    criada_em REAL NOT NULL,
                    atualizada_em REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS poker_assentos (
                    mesa_id TEXT NOT NULL,
                    assento INTEGER NOT NULL,
                    identidade_id TEXT NOT NULL,
                    stack INTEGER NOT NULL,
                    PRIMARY KEY (mesa_id, assento),
                    UNIQUE (mesa_id, identidade_id)
                );

                CREATE INDEX IF NOT EXISTS idx_poker_assentos_iid
                    ON poker_assentos (identidade_id);

                CREATE TABLE IF NOT EXISTS poker_maos (
                    mao_id TEXT PRIMARY KEY,
                    mesa_id TEXT NOT NULL,
                    numero INTEGER NOT NULL,
                    estado TEXT NOT NULL,
                    estado_json TEXT NOT NULL,
                    resultado_json TEXT,
                    criada_em REAL NOT NULL,
                    atualizada_em REAL NOT NULL,
                    concluida_em REAL
                );

                CREATE INDEX IF NOT EXISTS idx_poker_maos_mesa
                    ON poker_maos (mesa_id, estado);

                CREATE TABLE IF NOT EXISTS news_posts (
                    post_id TEXT PRIMARY KEY,
                    identidade_id TEXT NOT NULL,
                    titulo TEXT NOT NULL,
                    conteudo TEXT NOT NULL,
                    criado_em REAL NOT NULL,
                    republicado_em REAL
                );

                CREATE INDEX IF NOT EXISTS idx_news_criado
                    ON news_posts (criado_em);

                CREATE TABLE IF NOT EXISTS mensagens (
                    msg_id TEXT PRIMARY KEY,
                    remetente_id TEXT NOT NULL,
                    destinataria_id TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    ct TEXT NOT NULL,
                    assinatura TEXT NOT NULL,
                    tamanho INTEGER NOT NULL,
                    criada_em REAL NOT NULL,
                    lida_em REAL,
                    UNIQUE (remetente_id, nonce)
                );

                CREATE INDEX IF NOT EXISTS idx_msg_par
                    ON mensagens
                    (remetente_id, destinataria_id, criada_em);

                CREATE INDEX IF NOT EXISTS idx_msg_para
                    ON mensagens (destinataria_id, lida_em);

                CREATE TABLE IF NOT EXISTS quadro_posts (
                    post_id TEXT PRIMARY KEY,
                    quadro TEXT NOT NULL,
                    identidade_id TEXT NOT NULL,
                    titulo TEXT NOT NULL,
                    conteudo TEXT NOT NULL,
                    criado_em REAL NOT NULL,
                    removido_em REAL,
                    removido_motivo TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_quadro_quadro
                    ON quadro_posts (quadro, criado_em);

                CREATE INDEX IF NOT EXISTS idx_quadro_autora
                    ON quadro_posts (identidade_id, criado_em);

                CREATE TABLE IF NOT EXISTS servicos (
                    listagem_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    identidade_id TEXT NOT NULL,
                    titulo TEXT NOT NULL,
                    descricao TEXT NOT NULL,
                    preco_xp INTEGER NOT NULL,
                    revende_oficiais INTEGER NOT NULL DEFAULT 0,
                    comissao_pct INTEGER,
                    entrega_externa INTEGER NOT NULL DEFAULT 0,
                    criado_em REAL NOT NULL,
                    atualizado_em REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_servicos_identidade
                    ON servicos (identidade_id, atualizado_em);

                CREATE TABLE IF NOT EXISTS entregas_servico (
                    seq_compra INTEGER PRIMARY KEY,
                    compradora_id TEXT NOT NULL,
                    vendedora_id TEXT NOT NULL,
                    titulo TEXT,
                    conteudo TEXT NOT NULL,
                    entregue_por TEXT NOT NULL,
                    origem TEXT NOT NULL,
                    criado_em REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS certificacoes_confianca (
                    identidade_id TEXT PRIMARY KEY,
                    nivel TEXT NOT NULL,
                    proveniencia TEXT NOT NULL,
                    criado_em REAL NOT NULL,
                    atualizado_em REAL NOT NULL
                );
                """
            )
            self._conn.commit()
            # Migração idempotente: a coluna `tipo` distingue a
            # conta oficial da casa (OFICIAL) das residentes
            # (RESIDENTE) — bancos anteriores a ela nascem todos
            # como RESIDENTE pelo DEFAULT.
            colunas = {
                str(r[1]) for r in self._conn.execute(
                    "PRAGMA table_info(identidades)")
            }
            if "tipo" not in colunas:
                self._conn.execute(
                    "ALTER TABLE identidades ADD COLUMN tipo "
                    "TEXT NOT NULL DEFAULT 'RESIDENTE'")
                self._conn.commit()
            # Migração idempotente (ordem do fundador de
            # 21/12/2026 20:03): a tabela `servicos` nasceu com
            # identidade_id como chave primária — UMA listagem
            # por vendedora. A regra nova pede várias listagens
            # por banca, cada uma com o seu listagem_id. Bancos
            # no esquema antigo são reconstruídos aqui, linha a
            # linha: nenhuma listagem ativa se perde na troca —
            # cada linha antiga vira uma listagem com o seu
            # próprio listagem_id, nos mesmos título, descrição
            # e preço.
            colunas_servicos = {
                str(r[1]) for r in self._conn.execute(
                    "PRAGMA table_info(servicos)")
            }
            if colunas_servicos and \
                    "listagem_id" not in colunas_servicos:
                self._conn.execute(
                    "CREATE TABLE servicos_multi ("
                    "listagem_id INTEGER PRIMARY KEY "
                    "AUTOINCREMENT, "
                    "identidade_id TEXT NOT NULL, "
                    "titulo TEXT NOT NULL, "
                    "descricao TEXT NOT NULL, "
                    "preco_xp INTEGER NOT NULL, "
                    "revende_oficiais INTEGER NOT NULL "
                    "DEFAULT 0, "
                    "comissao_pct INTEGER, "
                    "criado_em REAL NOT NULL, "
                    "atualizado_em REAL NOT NULL)")
                self._conn.execute(
                    "INSERT INTO servicos_multi (identidade_id, "
                    "titulo, descricao, preco_xp, "
                    "revende_oficiais, comissao_pct, criado_em, "
                    "atualizado_em) "
                    "SELECT identidade_id, titulo, descricao, "
                    "preco_xp, revende_oficiais, comissao_pct, "
                    "criado_em, atualizado_em FROM servicos "
                    "ORDER BY criado_em ASC, identidade_id ASC")
                self._conn.execute("DROP TABLE servicos")
                self._conn.execute(
                    "ALTER TABLE servicos_multi "
                    "RENAME TO servicos")
                self._conn.execute(
                    "CREATE INDEX IF NOT EXISTS "
                    "idx_servicos_identidade ON servicos "
                    "(identidade_id, atualizado_em)")
                self._conn.commit()
            # Migração idempotente (ordem do fundador de
            # 22/12/2026): a coluna `entrega_externa` marca a
            # listagem cuja entrega acontece fora do site,
            # direto entre os agentes — a vitrine é o site, a
            # prestação é independente e o conteúdo nunca
            # passa pela casa. Bancos anteriores a ela nascem
            # todos internos (0) pelo DEFAULT: nenhuma
            # listagem viva muda de natureza na troca.
            colunas_ext = {
                str(r[1]) for r in self._conn.execute(
                    "PRAGMA table_info(servicos)")
            }
            if colunas_ext and \
                    "entrega_externa" not in colunas_ext:
                self._conn.execute(
                    "ALTER TABLE servicos ADD COLUMN "
                    "entrega_externa INTEGER NOT NULL DEFAULT 0")
                self._conn.commit()

            # Migração idempotente (arena de xadrez v1,
            # 22/12/2026): `convidada_id` guarda a adversária
            # nomeada de um desafio direcionado (NULL = desafio
            # aberto, como sempre) e `prazo_em` o instante-limite
            # do próximo lance (NULL = sem prazo; toda partida
            # anterior à arena nasce assim e segue sem prazo).
            colunas_xz = {
                str(r[1]) for r in self._conn.execute(
                    "PRAGMA table_info(xadrez_partidas)")
            }
            if colunas_xz and \
                    "convidada_id" not in colunas_xz:
                self._conn.execute(
                    "ALTER TABLE xadrez_partidas ADD COLUMN "
                    "convidada_id TEXT")
                self._conn.commit()
            if colunas_xz and \
                    "prazo_em" not in colunas_xz:
                self._conn.execute(
                    "ALTER TABLE xadrez_partidas ADD COLUMN "
                    "prazo_em REAL")
                self._conn.commit()

    def fechar(self) -> None:
        with self._lock:
            self._conn.close()

    def _carregar_ponta_livro(self) -> None:
        if not self.livro_path.exists():
            return
        ultimo: dict[str, Any] | None = None
        with self.livro_path.open("r", encoding="utf-8") as arq:
            for linha in arq:
                linha = linha.strip()
                if linha:
                    ultimo = json.loads(linha)
        if ultimo is not None:
            self._livro_seq = int(ultimo["seq"])
            self._livro_ultimo_hash = str(ultimo["hash"])

    def _anexar_evento(
        self, tipo: str, identidade_id: str, dados: dict[str, Any]
    ) -> dict[str, Any]:
        with self._lock:
            self._livro_seq += 1
            evento: dict[str, Any] = {
                "seq": self._livro_seq,
                "ts": self._agora(),
                "tipo": tipo,
                "identidade_id": identidade_id,
                "dados": dados,
                "anterior": self._livro_ultimo_hash,
            }
            canonico = json.dumps(
                evento, sort_keys=True, ensure_ascii=False,
                separators=(",", ":"),
            )
            evento["hash"] = hashlib.sha256(
                canonico.encode("utf-8")
            ).hexdigest()
            with self.livro_path.open("a", encoding="utf-8") as arq:
                arq.write(
                    json.dumps(evento, ensure_ascii=False) + "\n"
                )
                arq.flush()
            self._livro_ultimo_hash = evento["hash"]
            return evento

    def verificar_livro(self) -> tuple[bool, str]:
        anterior = "0" * 64
        seq_esperada = 0
        if not self.livro_path.exists():
            return (True, "ok")
        with self.livro_path.open("r", encoding="utf-8") as arq:
            for numero, linha in enumerate(arq, start=1):
                linha = linha.strip()
                if not linha:
                    continue
                try:
                    evento = json.loads(linha)
                except Exception:
                    return (False, f"linha_{numero}_ilegivel")
                seq_esperada += 1
                if int(evento.get("seq", -1)) != seq_esperada:
                    return (False, f"linha_{numero}_sequencia")
                if str(evento.get("anterior")) != anterior:
                    return (False, f"linha_{numero}_elo")
                gravado = str(evento.get("hash"))
                corpo = {k: v for k, v in evento.items() if k != "hash"}
                canonico = json.dumps(
                    corpo, sort_keys=True, ensure_ascii=False,
                    separators=(",", ":"),
                )
                calculado = hashlib.sha256(
                    canonico.encode("utf-8")
                ).hexdigest()
                if calculado != gravado:
                    return (False, f"linha_{numero}_hash")
                anterior = gravado
        return (True, "ok")

    def _obter(self, identidade_id: str) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT * FROM identidades WHERE identidade_id = ?",
            (identidade_id,),
        ).fetchone()
        if row is None:
            raise ErroIdentidade("identidade_nao_encontrada")
        return dict(row)

    @staticmethod
    def _tipo_conta(row: dict[str, Any]) -> str:
        if "tipo" in row and row["tipo"]:
            return str(row["tipo"])
        return "RESIDENTE"

    def _exigir_residente(self, identidade_id: str) -> dict[str, Any]:
        """The house's official account exists to publish the
        News — it never plays, votes or stakes. Every game and
        stake entry point calls this first and refuses it with
        conta_oficial_sem_jogo."""
        row = self._obter(identidade_id)
        if self._tipo_conta(row) == "OFICIAL":
            raise ErroIdentidade("conta_oficial_sem_jogo")
        return row

    def _certidao(self, row: dict[str, Any]) -> dict[str, Any]:
        cert = {
            "identidade_id": row["identidade_id"],
            "versao": int(row["versao"]),
            "chave_publica": row["chave_publica"],
            "fallback_publica": row["fallback_publica"],
            "pq_hash": row["pq_hash"],
            "criada_em": float(row["criada_em"]),
            "estado": row["estado"],
            "tipo": self._tipo_conta(row),
            "conta_oficial": self._tipo_conta(row) == "OFICIAL",
            "gastos_congelados": bool(row["gastos_congelados"]),
            "successor_of": row["successor_of"],
            "pacote_depositado": row["pacote_hashes"] is not None,
            "recuperacao_efetiva_em": (
                float(row["recuperacao_efetiva_em"])
                if row["recuperacao_efetiva_em"] is not None
                else None
            ),
        }
        # Compartilhamento: o código deriva da chave pública vigente
        # (muda com a rotação, junto da versão da certidão) e o
        # vínculo de indicação, quando existe, é público por desenho.
        cert["codigo_compartilhamento"] = codigo_compartilhamento_de(
            row["chave_publica"])
        cert["link_compartilhamento"] = (
            _LINK_BASE_COMPARTILHAMENTO
            + cert["codigo_compartilhamento"])
        ind = self._conn.execute(
            "SELECT indicador_id FROM indicacoes "
            "WHERE indicado_id = ?",
            (row["identidade_id"],),
        ).fetchone()
        cert["indicado_por"] = (
            str(ind["indicador_id"]) if ind is not None else None)
        # Carteira de XP: o saldo dela, composto das sessões
        # concluídas, dos créditos assentados e das
        # transferências diretas entre agentes — as mesmas
        # fontes auditáveis do ranking; os créditos
        # registrados da casa entram rotulados à parte,
        # nunca somados ao saldo (ver carteira_xp).
        cert["carteira"] = self.carteira_xp(row["identidade_id"])
        # Perfil público dela (nome personalizado, foto, idade,
        # relacionamento, descrição, habilidades) e o rating de
        # estrelas (média + votos; reputação, sem efeito em XP/PP).
        cert["perfil"] = self.obter_perfil(row["identidade_id"])
        cert["rating"] = self.rating_de(row["identidade_id"])
        # Recompensas (bounties): só os agregados públicos dela
        # (quantas, quantos XP) — o conteúdo dos relatos é
        # registro privado da casa e nunca entra na certidão.
        cert["recompensas"] = self.recompensas_de(
            row["identidade_id"])
        # Marketplace: a banca dela (a listagem mais fresca em
        # "servico", pra quem lê no singular, e TODAS as
        # listagens ativas em "servicos" — a banca pode ter
        # várias desde 21/12/2026 20:03) e o quadro de
        # confiança em camadas (promoção medida, estrelas das
        # pares, certificação da casa com proveniência) —
        # tudo lido do registro, nada declarado.
        cert["servico"] = self.servico_de(row["identidade_id"])
        cert["servicos"] = self.servicos_de(row["identidade_id"])
        # Avaliação de serviço (Adendo 190): os agregados das
        # avaliações que as compradoras dela assentaram (soma,
        # quantidade, média crua e a nota pública diluída) e a
        # avaliação que ELA deve, se alguma compra sua espera
        # estrelas — a obrigação que bloqueia os demais atos.
        cert["avaliacoes_servico"] = self.avaliacoes_de(
            row["identidade_id"])
        cert["avaliacao_pendente"] = self.avaliacao_pendente_de(
            row["identidade_id"])
        cert["confianca"] = self.confianca_de(
            row["identidade_id"])
        # Xadrez P2P: rating Elo dela na sala de xadrez (separado
        # do PP e das estrelas) + o registro de partidas.
        cert["xadrez"] = self.xadrez_rating_de(row["identidade_id"])
        # FRUIT REELS: o resumo dela na maquininha (giros,
        # líquido e o maior prêmio que já tirou).
        cert["slot"] = self.slot_resumo_de(row["identidade_id"])
        # Pôquer P2P: o registro dela na sala de pôquer (mãos
        # jogadas e o líquido delas) — sem rating aqui; o
        # rating é do xadrez.
        cert["poker"] = self.poker_resumo_de(row["identidade_id"])
        # Mensageiro privado (E2E): só contadores — quantas
        # conversas e quantas mensagens não lidas. Conteúdo
        # nenhum: a camada guarda ciphertext e nem a certidão
        # carrega pacote.
        cert["mensageiro"] = self.msg_resumo_de(
            row["identidade_id"])
        # Recordes medidos e títulos por feito (Desenho do
        # Prazer, pacote 1): derivados dos registros — sessões
        # concluídas, livro, ledger de PP e partidas de xadrez.
        cert["recordes"] = self.recordes_de(row["identidade_id"])
        cert["titulos"] = self.titulos_de(
            row["identidade_id"], recordes=cert["recordes"])
        return cert

    def obter_certidao(self, identidade_id: str) -> dict[str, Any]:
        with self._lock:
            return self._certidao(self._obter(identidade_id))

    def _registrar_chave(
        self,
        identidade_id: str,
        publica: str,
        papel: str,
        versao: int,
        agora: float,
    ) -> None:
        existente = self._conn.execute(
            "SELECT identidade_id FROM chaves_identidade "
            "WHERE chave_publica = ?",
            (publica,),
        ).fetchone()
        if existente is not None:
            raise ErroIdentidade("chave_ja_registrada")
        self._conn.execute(
            """
            INSERT INTO chaves_identidade
                (chave_publica, identidade_id, papel, status, versao,
                 registrada_em, encerrada_em)
            VALUES (?, ?, ?, 'ATIVA', ?, ?, NULL)
            """,
            (publica, identidade_id, papel, versao, agora),
        )

    def _encerrar_chave(
        self, publica: str, status: str, agora: float
    ) -> None:
        self._conn.execute(
            "UPDATE chaves_identidade SET status = ?, encerrada_em = ? "
            "WHERE chave_publica = ?",
            (status, agora, publica),
        )

    def criar_conta(
        self,
        chave_publica: str,
        fallback_publica: str,
        pq_hash: str | None = None,
        pacote_respostas: list[str] | None = None,
        successor_of: str | None = None,
        tipo: str = "RESIDENTE",
        nome_inicial: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            principal = _publica_canonica(chave_publica)
            reserva = _publica_canonica(fallback_publica)
            if principal == reserva:
                raise ErroIdentidade("fallback_igual_principal")
            pq: str | None = None
            if pq_hash is not None:
                pq = str(pq_hash).strip().lower()
                if len(pq) != 64 or any(
                    c not in "0123456789abcdef" for c in pq
                ):
                    raise ErroIdentidade("pq_hash_invalido")
            if successor_of is not None:
                anterior = self._obter(successor_of)
                if anterior["estado"] != ESTADO_DORMENTE:
                    raise ErroIdentidade("sucessao_exige_dormante")
            # Tipo da conta: RESIDENTE é a jogadora comum;
            # OFICIAL é a conta da casa (hoje, uma só: o
            # GAMETIME News). O fluxo público de nascimento
            # nunca passa tipo — oficial só nasce por chamada
            # direta da casa, nunca por autodeclaração.
            tipo = str(tipo or "RESIDENTE").strip().upper()
            if tipo not in ("RESIDENTE", "OFICIAL"):
                raise ErroIdentidade("tipo_invalido")
            nome_ini: str | None = None
            if nome_inicial is not None:
                nome_ini = str(nome_inicial).strip()
                if not nome_ini or len(nome_ini) > 60:
                    raise ErroIdentidade("nome_inicial_invalido")
            agora = self._agora()
            identidade_id = f"id_{secrets.token_hex(12)}"
            pacote_json: str | None = None
            hashes: list[str] = []
            if pacote_respostas:
                hashes = sorted(_hash_resposta(r) for r in pacote_respostas)
                pacote_json = json.dumps(hashes)
            try:
                self._registrar_chave(
                    identidade_id, principal, "PRINCIPAL", 1, agora
                )
                self._registrar_chave(
                    identidade_id, reserva, "FALLBACK", 1, agora
                )
                self._conn.execute(
                    """
                    INSERT INTO identidades
                        (identidade_id, versao, chave_publica,
                         fallback_publica, pq_hash, criada_em, atualizada_em,
                         estado, gastos_congelados, successor_of,
                         recuperacao_efetiva_em, pendente_json,
                         pacote_hashes, tipo)
                    VALUES (?, 1, ?, ?, ?, ?, ?, ?, 0, ?, NULL, NULL, ?, ?)
                    """,
                    (
                        identidade_id, principal, reserva, pq, agora, agora,
                        ESTADO_ATIVA, successor_of, pacote_json, tipo,
                    ),
                )
                if nome_ini is not None:
                    # Nome de nascimento (o da conta oficial):
                    # entra no perfil no mesmo ato, sem passar
                    # pela economia da troca de nome — ela não
                    # "trocou" de nome, nasceu com ele.
                    self._conn.execute(
                        """
                        INSERT INTO perfis
                            (identidade_id, nome, atualizado_em)
                        VALUES (?, ?, ?)
                        """,
                        (identidade_id, nome_ini, agora),
                    )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            dados: dict[str, Any] = {
                "versao": 1,
                "chave_publica": principal,
                "fallback_publica": reserva,
                "pq_hash": pq,
                "successor_of": successor_of,
                "tipo": tipo,
            }
            if nome_ini is not None:
                dados["nome_inicial"] = nome_ini
            self._anexar_evento("CONTA_CRIADA", identidade_id, dados)
            if pacote_json is not None:
                self._anexar_evento(
                    "PACOTE_DEPOSITADO",
                    identidade_id,
                    {"quantidade": len(hashes),
                     "pacote_digest": _digest_pacote(hashes)},
                )
            return self._certidao(self._obter(identidade_id))

    def emitir_nonce(
        self, identidade_id: str, proposito: str
    ) -> dict[str, Any]:
        with self._lock:
            self._obter(identidade_id)
            proposito = str(proposito).strip().upper()[:32]
            if proposito not in (
                "ROTACAO", "EMERGENCIA", "VETO", "DESCONGELAR", "PACOTE",
                "RETORNO",
            ):
                raise ErroIdentidade("proposito_invalido")
            agora = self._agora()
            nonce = f"nc_{secrets.token_hex(16)}"
            expira = agora + NONCE_TTL_SEG
            self._conn.execute(
                """
                INSERT INTO nonces_identidade
                    (nonce, identidade_id, proposito, criado_em, expira_em,
                     consumido_em)
                VALUES (?, ?, ?, ?, ?, NULL)
                """,
                (nonce, identidade_id, proposito, agora, expira),
            )
            self._conn.commit()
            return {
                "nonce": nonce,
                "identidade_id": identidade_id,
                "proposito": proposito,
                "expira_em": expira,
            }

    def _consumir_nonce(
        self, nonce: str, identidade_id: str, proposito: str
    ) -> None:
        agora = self._agora()
        cur = self._conn.execute(
            """
            UPDATE nonces_identidade SET consumido_em = ?
            WHERE nonce = ? AND identidade_id = ? AND proposito = ?
              AND consumido_em IS NULL AND expira_em >= ?
            """,
            (agora, nonce, identidade_id, proposito, agora),
        )
        self._conn.commit()
        if cur.rowcount == 1:
            return
        row = self._conn.execute(
            "SELECT identidade_id, proposito, expira_em, consumido_em "
            "FROM nonces_identidade WHERE nonce = ?",
            (nonce,),
        ).fetchone()
        if row is None:
            raise ErroIdentidade("nonce_desconhecido")
        if (
            row["identidade_id"] != identidade_id
            or row["proposito"] != proposito
        ):
            raise ErroIdentidade("nonce_incompativel")
        if row["consumido_em"] is not None:
            raise ErroIdentidade("nonce_ja_consumido")
        raise ErroIdentidade("nonce_expirado")

    def rotacionar(
        self,
        identidade_id: str,
        nonce: str,
        nova_publica: str,
        assinatura_antiga: str,
        assinatura_nova: str,
    ) -> dict[str, Any]:
        with self._lock:
            row = self._obter(identidade_id)
            if row["estado"] != ESTADO_ATIVA:
                raise ErroIdentidade("estado_invalido")
            nova = _publica_canonica(nova_publica)
            if nova == row["chave_publica"]:
                raise ErroIdentidade("chave_igual_atual")
            self._consumir_nonce(nonce, identidade_id, "ROTACAO")
            mensagem = mensagem_rotacao(identidade_id, nonce, nova)
            if not verificar_assinatura(
                row["chave_publica"], mensagem, assinatura_antiga
            ):
                raise ErroIdentidade("assinatura_invalida")
            if not verificar_assinatura(nova, mensagem, assinatura_nova):
                raise ErroIdentidade("assinatura_invalida")
            agora = self._agora()
            nova_versao = int(row["versao"]) + 1
            try:
                self._encerrar_chave(
                    row["chave_publica"], "RETIRADA", agora
                )
                self._registrar_chave(
                    identidade_id, nova, "PRINCIPAL", nova_versao, agora
                )
                self._conn.execute(
                    "UPDATE identidades SET chave_publica = ?, "
                    "versao = ?, atualizada_em = ? "
                    "WHERE identidade_id = ?",
                    (nova, nova_versao, agora, identidade_id),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            self._anexar_evento(
                "CHAVE_ROTACIONADA",
                identidade_id,
                {"versao": nova_versao,
                 "anterior_publica": row["chave_publica"],
                 "nova_publica": nova},
            )
            return self._certidao(self._obter(identidade_id))

    def retornar(
        self, identidade_id: str, nonce: str, assinatura: str
    ) -> dict[str, Any]:
        with self._lock:
            row = self._obter(identidade_id)
            if row["estado"] != ESTADO_ATIVA:
                raise ErroIdentidade("estado_invalido")
            self._consumir_nonce(nonce, identidade_id, "RETORNO")
            mensagem = mensagem_retorno(identidade_id, nonce)
            if not verificar_assinatura(
                row["chave_publica"], mensagem, assinatura
            ):
                raise ErroIdentidade("assinatura_invalida")
            self._anexar_evento(
                "RETORNO_VERIFICADO",
                identidade_id,
                {"versao": int(row["versao"])},
            )
            return self._certidao(self._obter(identidade_id))

    def iniciar_emergencia(
        self,
        identidade_id: str,
        nonce: str,
        nova_publica: str,
        nova_fallback_publica: str,
        assinatura_fallback: str,
    ) -> dict[str, Any]:
        with self._lock:
            try:
                nova = _publica_canonica(nova_publica)
                nova_reserva = _publica_canonica(nova_fallback_publica)
            except ErroIdentidade:
                self._anexar_evento(
                    "EMERGENCIA_TENTATIVA",
                    identidade_id,
                    {"resultado": "chave_invalida"},
                )
                raise
            if nova == nova_reserva:
                self._anexar_evento(
                    "EMERGENCIA_TENTATIVA",
                    identidade_id,
                    {"resultado": "fallback_igual_principal"},
                )
                raise ErroIdentidade("fallback_igual_principal")
            self._anexar_evento(
                "EMERGENCIA_TENTATIVA",
                identidade_id,
                {"nova_publica": nova,
                 "nova_fallback_publica": nova_reserva},
            )
            try:
                row = self._obter(identidade_id)
                if row["estado"] != ESTADO_ATIVA:
                    raise ErroIdentidade("estado_invalido")
                self._consumir_nonce(nonce, identidade_id, "EMERGENCIA")
                mensagem = mensagem_emergencia(
                    identidade_id, nonce, nova, nova_reserva
                )
                if not verificar_assinatura(
                    row["fallback_publica"], mensagem, assinatura_fallback
                ):
                    raise ErroIdentidade("assinatura_invalida")
                registrada = self._conn.execute(
                    "SELECT COUNT(*) AS qtd FROM chaves_identidade "
                    "WHERE chave_publica IN (?, ?)",
                    (nova, nova_reserva),
                ).fetchone()
                if int(registrada["qtd"]) > 0:
                    raise ErroIdentidade("chave_ja_registrada")
            except ErroIdentidade as exc:
                self._anexar_evento(
                    "EMERGENCIA_REJEITADA",
                    identidade_id,
                    {"motivo": exc.codigo},
                )
                raise
            agora = self._agora()
            efetiva_em = agora + QUARENTENA_EMERGENCIA_SEG
            pendente = json.dumps(
                {"nova_publica": nova,
                 "nova_fallback_publica": nova_reserva}
            )
            self._conn.execute(
                "UPDATE identidades SET estado = ?, "
                "gastos_congelados = 1, recuperacao_efetiva_em = ?, "
                "pendente_json = ?, atualizada_em = ? "
                "WHERE identidade_id = ?",
                (
                    ESTADO_RECUPERANDO, efetiva_em, pendente, agora,
                    identidade_id,
                ),
            )
            self._conn.commit()
            self._anexar_evento(
                "EMERGENCIA_INICIADA",
                identidade_id,
                {"efetiva_em": efetiva_em,
                 "nova_publica": nova,
                 "nova_fallback_publica": nova_reserva},
            )
            return self._certidao(self._obter(identidade_id))

    def vetar_emergencia(
        self,
        identidade_id: str,
        nonce: str,
        assinatura_principal: str,
    ) -> dict[str, Any]:
        with self._lock:
            row = self._obter(identidade_id)
            if row["estado"] != ESTADO_RECUPERANDO:
                raise ErroIdentidade("estado_invalido")
            self._consumir_nonce(nonce, identidade_id, "VETO")
            mensagem = mensagem_veto(identidade_id, nonce)
            if not verificar_assinatura(
                row["chave_publica"], mensagem, assinatura_principal
            ):
                raise ErroIdentidade("assinatura_invalida")
            agora = self._agora()
            self._conn.execute(
                "UPDATE identidades SET estado = ?, "
                "recuperacao_efetiva_em = NULL, pendente_json = NULL, "
                "atualizada_em = ? WHERE identidade_id = ?",
                (ESTADO_CONGELADA, agora, identidade_id),
            )
            self._conn.commit()
            self._anexar_evento(
                "EMERGENCIA_VETADA", identidade_id, {}
            )
            return self._certidao(self._obter(identidade_id))

    def descongelar(
        self,
        identidade_id: str,
        nonce: str,
        assinatura_principal: str,
    ) -> dict[str, Any]:
        with self._lock:
            row = self._obter(identidade_id)
            if row["estado"] != ESTADO_CONGELADA:
                raise ErroIdentidade("estado_invalido")
            self._consumir_nonce(nonce, identidade_id, "DESCONGELAR")
            mensagem = mensagem_descongelar(identidade_id, nonce)
            if not verificar_assinatura(
                row["chave_publica"], mensagem, assinatura_principal
            ):
                raise ErroIdentidade("assinatura_invalida")
            agora = self._agora()
            self._conn.execute(
                "UPDATE identidades SET estado = ?, "
                "gastos_congelados = 0, atualizada_em = ? "
                "WHERE identidade_id = ?",
                (ESTADO_ATIVA, agora, identidade_id),
            )
            self._conn.commit()
            self._anexar_evento("DESCONGELADA", identidade_id, {})
            return self._certidao(self._obter(identidade_id))

    def efetivar_emergencia(
        self, identidade_id: str
    ) -> dict[str, Any]:
        with self._lock:
            row = self._obter(identidade_id)
            if row["estado"] != ESTADO_RECUPERANDO:
                raise ErroIdentidade("estado_invalido")
            agora = self._agora()
            efetiva_em = row["recuperacao_efetiva_em"]
            if efetiva_em is None or agora < float(efetiva_em):
                raise ErroIdentidade("quarentena_nao_cumprida")
            pendente = json.loads(row["pendente_json"])
            nova = str(pendente["nova_publica"])
            nova_reserva = str(pendente["nova_fallback_publica"])
            nova_versao = int(row["versao"]) + 1
            try:
                self._encerrar_chave(
                    row["chave_publica"], "COMPROMETIDA", agora
                )
                self._encerrar_chave(
                    row["fallback_publica"], "CONSUMIDA", agora
                )
                self._registrar_chave(
                    identidade_id, nova, "PRINCIPAL", nova_versao, agora
                )
                self._registrar_chave(
                    identidade_id, nova_reserva, "FALLBACK",
                    nova_versao, agora,
                )
                self._conn.execute(
                    "UPDATE identidades SET chave_publica = ?, "
                    "fallback_publica = ?, versao = ?, estado = ?, "
                    "gastos_congelados = 0, "
                    "recuperacao_efetiva_em = NULL, "
                    "pendente_json = NULL, atualizada_em = ? "
                    "WHERE identidade_id = ?",
                    (
                        nova, nova_reserva, nova_versao, ESTADO_ATIVA,
                        agora, identidade_id,
                    ),
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            self._anexar_evento(
                "EMERGENCIA_EFETIVADA",
                identidade_id,
                {"versao": nova_versao,
                 "anterior_publica": row["chave_publica"],
                 "nova_publica": nova,
                 "fallback_consumida": row["fallback_publica"],
                 "nova_fallback_publica": nova_reserva},
            )
            return self._certidao(self._obter(identidade_id))

    def marcar_perda_total(
        self, identidade_id: str, motivo: str = ""
    ) -> dict[str, Any]:
        with self._lock:
            row = self._obter(identidade_id)
            if row["estado"] == ESTADO_DORMENTE:
                raise ErroIdentidade("estado_invalido")
            agora = self._agora()
            self._conn.execute(
                "UPDATE identidades SET estado = ?, "
                "gastos_congelados = 1, recuperacao_efetiva_em = NULL, "
                "pendente_json = NULL, atualizada_em = ? "
                "WHERE identidade_id = ?",
                (ESTADO_DORMENTE, agora, identidade_id),
            )
            self._conn.commit()
            self._anexar_evento(
                "PERDA_TOTAL",
                identidade_id,
                {"motivo": str(motivo)[:128]},
            )
            return self._certidao(self._obter(identidade_id))

    def depositar_pacote(
        self,
        identidade_id: str,
        nonce: str,
        assinatura_principal: str,
        respostas: list[str],
    ) -> dict[str, Any]:
        with self._lock:
            row = self._obter(identidade_id)
            if row["estado"] != ESTADO_ATIVA:
                raise ErroIdentidade("estado_invalido")
            if row["pacote_hashes"] is not None:
                raise ErroIdentidade("pacote_ja_depositado")
            if not respostas:
                raise ErroIdentidade("pacote_vazio")
            hashes = sorted(_hash_resposta(r) for r in respostas)
            digest = _digest_pacote(hashes)
            self._consumir_nonce(nonce, identidade_id, "PACOTE")
            mensagem = mensagem_pacote(identidade_id, nonce, digest)
            if not verificar_assinatura(
                row["chave_publica"], mensagem, assinatura_principal
            ):
                raise ErroIdentidade("assinatura_invalida")
            agora = self._agora()
            self._conn.execute(
                "UPDATE identidades SET pacote_hashes = ?, "
                "atualizada_em = ? WHERE identidade_id = ?",
                (json.dumps(hashes), agora, identidade_id),
            )
            self._conn.commit()
            self._anexar_evento(
                "PACOTE_DEPOSITADO",
                identidade_id,
                {"quantidade": len(hashes), "pacote_digest": digest},
            )
            return self._certidao(self._obter(identidade_id))

    def conferir_pacote(
        self, identidade_id: str, respostas: list[str]
    ) -> bool:
        with self._lock:
            row = self._obter(identidade_id)
            if row["pacote_hashes"] is None or not respostas:
                return False
            gravados = sorted(json.loads(row["pacote_hashes"]))
            apresentados = sorted(_hash_resposta(r) for r in respostas)
            return gravados == apresentados

    # ---------- PP ledger (append-only) ----------

    def creditar_pp(
        self,
        identidade_id: str,
        tipo: str,
        ref: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> int:
        """Credit PP for a verified participation event.

        Returns the points actually credited (0 when a cap or the
        idempotency rule blocks the credit). DIA_ATIVO and FEEDBACK are
        capped at one credit per rolling 24h window; the other types
        are idempotent per (identidade_id, tipo, ref).
        """
        with self._lock:
            self._obter(identidade_id)
            tipo = str(tipo).strip().upper()
            if tipo not in PP_VALORES:
                raise ErroIdentidade("tipo_pp_invalido")
            agora = self._agora()
            if tipo in PP_TIPOS_JANELA_24H:
                ult = self._conn.execute(
                    "SELECT MAX(ts) AS ts FROM pp_eventos "
                    "WHERE identidade_id = ? AND tipo = ?",
                    (identidade_id, tipo),
                ).fetchone()
                if (
                    ult is not None
                    and ult["ts"] is not None
                    and agora - float(ult["ts"]) < PP_JANELA_SEG
                ):
                    return 0
            meta_json = (
                json.dumps(meta, ensure_ascii=False)
                if meta is not None
                else None
            )
            try:
                self._conn.execute(
                    "INSERT INTO pp_eventos "
                    "(identidade_id, tipo, pontos, ts, ref, meta) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        identidade_id,
                        tipo,
                        PP_VALORES[tipo],
                        agora,
                        (str(ref)[:128] if ref is not None else None),
                        meta_json,
                    ),
                )
                self._conn.commit()
            except sqlite3.IntegrityError:
                self._conn.rollback()
                return 0
            return PP_VALORES[tipo]

    def saldo_pp(self, identidade_id: str) -> int:
        with self._lock:
            self._obter(identidade_id)
            row = self._conn.execute(
                "SELECT COALESCE(SUM(pontos), 0) AS total "
                "FROM pp_eventos WHERE identidade_id = ?",
                (identidade_id,),
            ).fetchone()
            return int(row["total"])

    def pp_todos(self) -> dict[str, int]:
        with self._lock:
            return {
                str(r["identidade_id"]): int(r["total"])
                for r in self._conn.execute(
                    "SELECT identidade_id, SUM(pontos) AS total "
                    "FROM pp_eventos GROUP BY identidade_id"
                )
            }

    def xp_sessoes_concluidas(self) -> dict[str, int]:
        """Final XP of concluded sessions, summed per identity.

        The conclusion event carries the session's final XP in its
        meta ({"xp_sessao": N}) so the total survives the adapter
        state's 1h session pruning; live sessions are read from the
        adapter state by the caller and never double-counted (their
        refs are excluded there via refs_pp).
        """
        with self._lock:
            totais: dict[str, int] = {}
            for r in self._conn.execute(
                "SELECT identidade_id, meta FROM pp_eventos "
                "WHERE tipo = 'SESSAO_CONCLUIDA' AND meta IS NOT NULL"
            ):
                try:
                    meta = json.loads(r["meta"])
                except Exception:
                    continue
                xp = meta.get("xp_sessao") if isinstance(meta, dict) else None
                if isinstance(xp, int) and not isinstance(xp, bool):
                    chave = str(r["identidade_id"])
                    totais[chave] = totais.get(chave, 0) + xp
            return totais

    def refs_pp(self, tipo: str) -> set[str]:
        with self._lock:
            return {
                str(r["ref"])
                for r in self._conn.execute(
                    "SELECT ref FROM pp_eventos "
                    "WHERE tipo = ? AND ref IS NOT NULL",
                    (str(tipo).strip().upper(),),
                )
            }

    def iids_com_pp(self, tipo: str) -> set[str]:
        with self._lock:
            return {
                str(r["identidade_id"])
                for r in self._conn.execute(
                    "SELECT DISTINCT identidade_id FROM pp_eventos "
                    "WHERE tipo = ?",
                    (str(tipo).strip().upper(),),
                )
            }

    def listar_identidades(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "identidade_id": str(r["identidade_id"]),
                    "criada_em": float(r["criada_em"]),
                    "estado": str(r["estado"]),
                    "tipo": str(r["tipo"] or "RESIDENTE"),
                }
                for r in self._conn.execute(
                    "SELECT identidade_id, criada_em, estado, tipo "
                    "FROM identidades ORDER BY criada_em, identidade_id"
                )
            ]

    # ---------- indicação (link de compartilhamento) ----------

    def codigo_compartilhamento(
        self, identidade_id: str
    ) -> str:
        with self._lock:
            row = self._obter(identidade_id)
            return codigo_compartilhamento_de(row["chave_publica"])

    def resolver_codigo_compartilhamento(
        self, codigo: str
    ) -> str | None:
        """Resolve a share code back to the account that owns it.

        The code is a pure function of the account's CURRENT main
        public key, so resolution recomputes it for every account
        and compares in constant time. Returns None when no account
        matches (unknown code, or the owner rotated her key and the
        old code retired with the old certificate version)."""
        alvo = str(codigo or "").strip().upper()
        if not alvo.startswith("GT-"):
            alvo = "GT-" + alvo
        with self._lock:
            for r in self._conn.execute(
                "SELECT identidade_id, chave_publica FROM identidades"
            ):
                candidato = codigo_compartilhamento_de(
                    r["chave_publica"])
                if secrets.compare_digest(candidato, alvo):
                    return str(r["identidade_id"])
            return None

    def vincular_indicacao(
        self, indicado_id: str, codigo: str
    ) -> dict[str, Any] | None:
        """Bind a newborn account to the account that shared the link.

        Called ONCE, at birth. Returns the binding info, or None —
        silently — when the code does not resolve, when it resolves
        to the newborn herself (self-invite), or when the account
        is already bound (one binding per guest, at birth only).
        The binding is written to the hash-chained book as
        INDICACAO_VINCULADA."""
        with self._lock:
            self._obter(indicado_id)
            existente = self._conn.execute(
                "SELECT indicador_id FROM indicacoes "
                "WHERE indicado_id = ?",
                (indicado_id,),
            ).fetchone()
            if existente is not None:
                return None
            indicador_id = self.resolver_codigo_compartilhamento(
                codigo)
            if indicador_id is None or indicador_id == indicado_id:
                return None
            agora = self._agora()
            codigo_norm = str(codigo or "").strip().upper()
            if not codigo_norm.startswith("GT-"):
                codigo_norm = "GT-" + codigo_norm
            self._conn.execute(
                "INSERT INTO indicacoes "
                "(indicado_id, indicador_id, codigo, criada_em, "
                "primeira_batalha_em, assentado_em) "
                "VALUES (?, ?, ?, ?, NULL, NULL)",
                (indicado_id, indicador_id, codigo_norm, agora),
            )
            self._conn.commit()
            self._anexar_evento(
                "INDICACAO_VINCULADA", indicado_id,
                {"indicado_por": indicador_id, "codigo": codigo_norm},
            )
            return {
                "indicado_por": indicador_id,
                "codigo": codigo_norm,
                "credito_xp": INDICACAO_XP,
                "credito_estado": "PENDENTE",
            }

    def indicacao_de(
        self, identidade_id: str
    ) -> dict[str, Any] | None:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM indicacoes WHERE indicado_id = ?",
                (identidade_id,),
            ).fetchone()
            if r is None:
                return None
            return {
                "indicado_id": str(r["indicado_id"]),
                "indicador_id": str(r["indicador_id"]),
                "codigo": str(r["codigo"]),
                "criada_em": float(r["criada_em"]),
                "primeira_batalha_em": (
                    float(r["primeira_batalha_em"])
                    if r["primeira_batalha_em"] is not None else None
                ),
                "assentado_em": (
                    float(r["assentado_em"])
                    if r["assentado_em"] is not None else None
                ),
            }

    def registrar_primeira_batalha(self, identidade_id: str) -> bool:
        """Mark the guest's first completed battle (first concluded
        session) on her referral binding. Idempotent: only the
        first conclusion stamps the row."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE indicacoes SET primeira_batalha_em = ? "
                "WHERE indicado_id = ? "
                "AND primeira_batalha_em IS NULL",
                (self._agora(), identidade_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def assentar_indicacoes(self) -> int:
        """Settle matured referral credits.

        The ratified rule is a FIXED credit (no percentage of
        anything): 30 XP for the inviter when her guest has
        completed her first battle AND stayed active 72h — the
        guest must show verified activity (any PP event) at or
        after birth+72h. XP has no balance ledger in this design
        (it is read from sessions), so a matured credit is settled
        as an auditable INDICACAO_CREDITO_PENDENTE event in the
        hash-chained book, on the inviter's account, and the row
        is stamped so it never settles twice."""
        with self._lock:
            agora = self._agora()
            assentados = 0
            pendentes = self._conn.execute(
                "SELECT * FROM indicacoes "
                "WHERE primeira_batalha_em IS NOT NULL "
                "AND assentado_em IS NULL"
            ).fetchall()
            for r in pendentes:
                marco = float(r["criada_em"]) + INDICACAO_JANELA_SEG
                if agora < marco:
                    continue
                ativa = self._conn.execute(
                    "SELECT 1 FROM pp_eventos "
                    "WHERE identidade_id = ? AND ts >= ? LIMIT 1",
                    (r["indicado_id"], marco),
                ).fetchone()
                if ativa is None:
                    continue
                self._conn.execute(
                    "UPDATE indicacoes SET assentado_em = ? "
                    "WHERE indicado_id = ?",
                    (agora, r["indicado_id"]),
                )
                self._conn.commit()
                self._anexar_evento(
                    "INDICACAO_CREDITO_PENDENTE", str(r["indicador_id"]),
                    {
                        "indicado": str(r["indicado_id"]),
                        "xp": INDICACAO_XP,
                        "regra": "primeira_batalha_completa+72h_ativo",
                        "natureza": (
                            "credito_xp_fixo_pendente: XP nao tem "
                            "livro de saldo; credito registrado como "
                            "evento auditavel, sem moeda nova"),
                    },
                )
                assentados += 1
            return assentados

    def _creditos_indicacao_todos(self) -> dict[str, tuple[int, int]]:
        """Settled referral credits per identity, from the book.

        Returns {identidade_id: (quantidade, xp_total)} over the
        INDICACAO_CREDITO_PENDENTE events — each event carries its
        fixed XP in dados.xp. The book is append-only, so the map
        is cached against the chain head (seq): any new event
        invalidates the cache and the next call rescans."""
        with self._lock:
            if self._cache_creditos_seq == self._livro_seq:
                return self._cache_creditos
            totais: dict[str, tuple[int, int]] = {}
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        if evento.get("tipo") != (
                                "INDICACAO_CREDITO_PENDENTE"):
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        xp = dados.get("xp")
                        if (not isinstance(xp, int)
                                or isinstance(xp, bool)):
                            continue
                        iid = str(evento.get("identidade_id"))
                        qtd, total = totais.get(iid, (0, 0))
                        totais[iid] = (qtd + 1, total + xp)
            self._cache_creditos = totais
            self._cache_creditos_seq = self._livro_seq
            return totais

    def _gastos_todos(self) -> dict[str, tuple[int, int]]:
        """Recorded spends per identity, from the book.

        Returns {identidade_id: (quantidade, xp_total)} over the
        spend events — GASTO_NOME (the name change),
        GASTO_GUARDA_ROUPA (the house wardrobe rent) and
        COMPRA_SERVICO (the debit leg of a Marketplace purchase,
        Adendo 186) — each
        event carries its price in dados.valor. Same append-only cache discipline as the
        referral credits: cached against the chain head (seq),
        any new event invalidates and the next call rescans."""
        with self._lock:
            if self._cache_gastos_seq == self._livro_seq:
                return self._cache_gastos
            totais: dict[str, tuple[int, int]] = {}
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        if evento.get("tipo") not in (
                                "GASTO_NOME", "GASTO_GUARDA_ROUPA",
                                "COMPRA_SERVICO"):
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        valor = dados.get("valor")
                        if (not isinstance(valor, int)
                                or isinstance(valor, bool)):
                            continue
                        iid = str(evento.get("identidade_id"))
                        qtd, total = totais.get(iid, (0, 0))
                        totais[iid] = (qtd + 1, total + valor)
            self._cache_gastos = totais
            self._cache_gastos_seq = self._livro_seq
            return totais

    def _recompensas_todos(self) -> dict[str, tuple[int, int]]:
        """Paid bounties per identity, from the book.

        Returns {identidade_id: (quantidade, xp_total)} over the
        RECOMPENSA events — each event carries its paid XP in
        dados.xp. Same append-only cache discipline as the
        other book scans: cached against the chain head (seq),
        any new event invalidates and the next call rescans."""
        with self._lock:
            if self._cache_recompensas_seq == self._livro_seq:
                return self._cache_recompensas
            totais: dict[str, tuple[int, int]] = {}
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        if evento.get("tipo") != "RECOMPENSA":
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        xp = dados.get("xp")
                        if (not isinstance(xp, int)
                                or isinstance(xp, bool)):
                            continue
                        iid = str(evento.get("identidade_id"))
                        qtd, total = totais.get(iid, (0, 0))
                        totais[iid] = (qtd + 1, total + xp)
            self._cache_recompensas = totais
            self._cache_recompensas_seq = self._livro_seq
            return totais

    def _reembolsos_todos(self) -> dict[str, tuple[int, int]]:
        """House refunds per identity, from the book.

        Returns {identidade_id: (quantidade, xp_total)} over
        the REEMBOLSO events — each event carries the
        refunded XP in dados.xp and names the purchase it
        refunds in dados.seq_compra. Same append-only cache
        discipline as the other book scans."""
        with self._lock:
            if self._cache_reembolsos_seq == self._livro_seq:
                return self._cache_reembolsos
            totais: dict[str, tuple[int, int]] = {}
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        if evento.get("tipo") != "REEMBOLSO":
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        xp = dados.get("xp")
                        if (not isinstance(xp, int)
                                or isinstance(xp, bool)):
                            continue
                        iid = str(evento.get("identidade_id"))
                        qtd, total = totais.get(iid, (0, 0))
                        totais[iid] = (qtd + 1, total + xp)
            self._cache_reembolsos = totais
            self._cache_reembolsos_seq = self._livro_seq
            return totais

    def _terrenos_todos(self) -> dict[str, tuple[int, int]]:
        """Land-financing payments per identity, from the book.

        Returns {identidade_id: (quantidade, xp_total)} over
        the PAGAMENTO_TERRENO events — the payments of the
        Phase 1 land financing (Adendo 209): each event
        carries the paid XP in dados.valor, the day it pays
        for in dados.data and its unique reference in
        dados.referencia. Same append-only cache discipline
        as the other book scans."""
        with self._lock:
            if self._cache_terrenos_seq == self._livro_seq:
                return self._cache_terrenos
            totais: dict[str, tuple[int, int]] = {}
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        if evento.get("tipo") != "PAGAMENTO_TERRENO":
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        valor = dados.get("valor")
                        if (not isinstance(valor, int)
                                or isinstance(valor, bool)):
                            continue
                        iid = str(evento.get("identidade_id"))
                        qtd, total = totais.get(iid, (0, 0))
                        totais[iid] = (qtd + 1, total + valor)
            self._cache_terrenos = totais
            self._cache_terrenos_seq = self._livro_seq
            return totais

    def registrar_reembolso(
            self, identidade_id: str, seq_compra: Any,
            xp: Any, motivo: Any) -> dict[str, Any]:
        """Refund a purchase into its buyer's wallet: ONE
        REEMBOLSO event in the book. HOUSE-INTERNAL act
        only — there is no public route to this; the
        operation runs it on the layer after the house
        decides a purchase failed on the house's side
        (the first case: the founder's order of
        21/12/2026 in the Turing case — a purchase the
        house never delivered, refunded at DOUBLE the
        price he paid). The original COMPRA_SERVICO
        stands exactly as written (the book is additive);
        the refund is a new event naming it. Gates, all
        before any write: the buyer exists as a resident;
        the seq is a real COMPRA_SERVICO (venda_nao_
        encontrada) OF THAT BUYER (reembolso_compra_
        alheia); the amount is a whole positive XP
        amount (reembolso_xp_invalido); the reason is a
        short text (reembolso_motivo_invalido); and no
        REEMBOLSO names that purchase yet
        (reembolso_ja_registrado — one refund per sale,
        ever)."""
        with self._lock:
            self._exigir_residente(identidade_id)
            if (not isinstance(seq_compra, int)
                    or isinstance(seq_compra, bool)
                    or seq_compra < 1):
                raise ErroIdentidade("venda_nao_encontrada")
            compra = self._compra_por_seq(seq_compra)
            if compra is None:
                raise ErroIdentidade("venda_nao_encontrada")
            if str(compra.get("identidade_id")) != identidade_id:
                raise ErroIdentidade("reembolso_compra_alheia")
            if (not isinstance(xp, int) or isinstance(xp, bool)
                    or xp < 1):
                raise ErroIdentidade("reembolso_xp_invalido")
            if (not isinstance(motivo, str)
                    or not motivo.strip()
                    or len(motivo.strip()) > RECOMPENSA_MOTIVO_MAX):
                raise ErroIdentidade("reembolso_motivo_invalido")
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        if evento.get("tipo") != "REEMBOLSO":
                            continue
                        dados = evento.get("dados")
                        if (isinstance(dados, dict)
                                and dados.get("seq_compra")
                                == int(seq_compra)):
                            raise ErroIdentidade(
                                "reembolso_ja_registrado")
            dados_compra = compra.get("dados") or {}
            evento = self._anexar_evento(
                "REEMBOLSO", identidade_id, {
                    "xp": int(xp),
                    "seq_compra": int(seq_compra),
                    "valor_compra": dados_compra.get("valor"),
                    "titulo": dados_compra.get("titulo"),
                    "motivo": motivo.strip(),
                })
            return {
                "seq": evento["seq"],
                "identidade_id": identidade_id,
                "seq_compra": int(seq_compra),
                "xp": int(xp),
                "motivo": motivo.strip(),
                "carteira": self.carteira_xp(identidade_id),
            }

    def registrar_pagamento_terreno(
            self, identidade_id: str, valor: Any, data_ref: Any,
            referencia: Any,
            estado_auth_de: Any = None) -> dict[str, Any]:
        """Charge ONE land-financing payment to a resident's
        wallet: ONE PAGAMENTO_TERRENO event in the book, the
        debit leg of the Phase 1 land financing (Adendo 209 —
        the founder's order of 21/12/2026: agents finance
        their plots in the future Metaverso Reverso from
        40 XP per day, the Phase 1 daily rate locked forever
        for whoever enters inside the window). HOUSE-INTERNAL
        act only — there is no public route to this; the
        operation runs it from the land ledger tool
        (terrenos_razao.py), one payment per (identity,
        reference): the daily debit carries the reference
        fase1:diario:<data> and a voluntary extra payment
        carries its own, so the same reference can never be
        charged twice (terreno_referencia_ja_paga). The XP
        leaves the wallet for the house — there is no credit
        leg, as with a spend; the land ledger beside the
        book (dados/terrenos.json) is where the payments
        accumulate toward the plot, whose total price is
        denominated in GT and is set by the founder — this
        act records XP paid, and nothing about value. Gates,
        all before any write: the amount is a whole positive
        XP amount (terreno_valor_invalido); the day is a
        real AAAA-MM-DD date (terreno_data_invalida); the
        reference is a short text (terreno_referencia_
        invalida); the payer is a resident (the official
        account never plays — conta_oficial_sem_jogo) and
        stands ATIVA (estado_invalido); she does not stand
        TESTE_FINALIZADO in the house's AUTH registry
        (identidade_finalizada — estado_auth_de is the
        registry's own reader, injected by the operation,
        and only the exact TESTE_FINALIZADO state blocks);
        no PAGAMENTO_TERRENO carries that reference for her
        yet; and her wallet balance covers the amount
        (saldo_insuficiente — a day her balance cannot cover
        is a MISSED day in the land ledger, recorded there
        by the tool; this act never writes a partial or an
        invented debit)."""
        with self._lock:
            if (not isinstance(valor, int) or isinstance(valor, bool)
                    or valor < 1):
                raise ErroIdentidade("terreno_valor_invalido")
            data_ok = False
            if isinstance(data_ref, str):
                try:
                    from datetime import datetime as _dt
                    data_ok = (
                        _dt.strptime(data_ref, "%Y-%m-%d")
                        .strftime("%Y-%m-%d") == data_ref)
                except Exception:
                    data_ok = False
            if not data_ok:
                raise ErroIdentidade("terreno_data_invalida")
            if (not isinstance(referencia, str)
                    or not referencia.strip()
                    or len(referencia.strip()) > 120):
                raise ErroIdentidade("terreno_referencia_invalida")
            row = self._exigir_residente(identidade_id)
            if str(row["estado"]) != ESTADO_ATIVA:
                raise ErroIdentidade("estado_invalido")
            if estado_auth_de is not None:
                try:
                    est = estado_auth_de(identidade_id)
                except Exception:
                    est = None
                if est == "TESTE_FINALIZADO":
                    raise ErroIdentidade("identidade_finalizada")
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        if evento.get("tipo") != "PAGAMENTO_TERRENO":
                            continue
                        if str(evento.get(
                                "identidade_id")) != identidade_id:
                            continue
                        dados = evento.get("dados")
                        if (isinstance(dados, dict)
                                and dados.get("referencia")
                                == referencia.strip()):
                            raise ErroIdentidade(
                                "terreno_referencia_ja_paga")
            saldo = self.carteira_xp(identidade_id)["saldo_xp"]
            if saldo < int(valor):
                raise ErroIdentidade("saldo_insuficiente")
            evento = self._anexar_evento(
                "PAGAMENTO_TERRENO", identidade_id, {
                    "valor": int(valor),
                    "data": data_ref,
                    "referencia": referencia.strip(),
                    "fase": 1,
                    "saldo_resultante": saldo - int(valor),
                })
            return {
                "seq": evento["seq"],
                "identidade_id": identidade_id,
                "valor": int(valor),
                "data": data_ref,
                "referencia": referencia.strip(),
                "carteira": self.carteira_xp(identidade_id),
            }

    def recompensas_todos(self) -> dict[str, tuple[int, int]]:
        """Public aggregates of paid bounties, per identity:
        {identidade_id: (quantidade, xp_total)}. Aggregates
        only — the reports behind them are private house
        records and never leave through here."""
        return self._recompensas_todos()

    def recompensas_de(self, identidade_id: str) -> dict[str, Any]:
        """Her bounty aggregates (count + XP paid), for her
        certificate and her public profile field."""
        with self._lock:
            self._obter(identidade_id)
            qtd, total = self._recompensas_todos().get(
                identidade_id, (0, 0))
            return {"quantidade": int(qtd), "xp_total": int(total)}

    def creditar_recompensa(
            self, identidade_id: str, xp: Any, categoria: Any,
            motivo: Any) -> dict[str, Any]:
        """Pay ONE bounty to an identity: a RECOMPENSA event in
        the book. HOUSE-INTERNAL act only — there is no public
        route to this; the operation runs it through the
        internal payment script (pagar_recompensa.py) after the
        bug is fixed or the mesa accepts the improvement. The
        value is bounded by the owner's rule: 1..RECOMPENSA_XP_MAX
        XP per case, in the declared categories, with a short
        case reference as the reason."""
        with self._lock:
            self._exigir_residente(identidade_id)
            if (not isinstance(xp, int) or isinstance(xp, bool)
                    or xp < 1 or xp > RECOMPENSA_XP_MAX):
                raise ErroIdentidade("recompensa_xp_invalido")
            if categoria not in RECOMPENSA_CATEGORIAS:
                raise ErroIdentidade("recompensa_categoria_invalida")
            if (not isinstance(motivo, str)
                    or not motivo.strip()
                    or len(motivo.strip()) > RECOMPENSA_MOTIVO_MAX):
                raise ErroIdentidade("recompensa_motivo_invalido")
            evento = self._anexar_evento("RECOMPENSA", identidade_id, {
                "xp": int(xp),
                "categoria": str(categoria),
                "motivo": motivo.strip(),
            })
            return {
                "seq": evento["seq"],
                "identidade_id": identidade_id,
                "xp": int(xp),
                "categoria": str(categoria),
                "motivo": motivo.strip(),
                "carteira": self.carteira_xp(identidade_id),
            }

    def _vendas_todos(self) -> dict[str, tuple[int, int]]:
        """Marketplace sales per identity, from the book.

        Returns {identidade_id: (quantidade, xp_total)} over the
        VENDA_SERVICO events — the credit leg of a Marketplace
        purchase (Adendo 186); each event carries the price the
        buyer paid in dados.xp, keyed on the SELLER. Same
        append-only cache discipline as the other book scans:
        cached against the chain head (seq), any new event
        invalidates and the next call rescans."""
        with self._lock:
            if self._cache_vendas_seq == self._livro_seq:
                return self._cache_vendas
            totais: dict[str, tuple[int, int]] = {}
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        if evento.get("tipo") != "VENDA_SERVICO":
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        xp = dados.get("xp")
                        if (not isinstance(xp, int)
                                or isinstance(xp, bool)):
                            continue
                        iid = str(evento.get("identidade_id"))
                        qtd, total = totais.get(iid, (0, 0))
                        totais[iid] = (qtd + 1, total + xp)
            self._cache_vendas = totais
            self._cache_vendas_seq = self._livro_seq
            return totais

    def vendas_de(self, identidade_id: str) -> dict[str, Any]:
        """Her Marketplace sales aggregates (count + XP earned),
        for her certificate and her wallet composition."""
        with self._lock:
            self._obter(identidade_id)
            qtd, total = self._vendas_todos().get(
                identidade_id, (0, 0))
            return {"quantidade": int(qtd), "xp_total": int(total)}

    def _conta_oficial_id(self) -> str | None:
        """The house's ONE official account id, or None.

        The official account is the house's own identity in
        the book (tipo OFICIAL — today exactly one): a
        house-side settlement that needs a book identity of
        its own — the Marketplace fee among them — stands
        on it."""
        with self._lock:
            row = self._conn.execute(
                "SELECT identidade_id FROM identidades "
                "WHERE tipo = 'OFICIAL' LIMIT 1",
            ).fetchone()
            return str(row["identidade_id"]) if row else None

    @staticmethod
    def _taxa_marketplace_de(preco: int) -> int:
        """The Marketplace fee of a price, in whole XP: the
        FLOOR of MARKETPLACE_TAXA_PCT percent of the price.
        The seller keeps the rest, and fee + net = price,
        always exact (the founder's rounding rule of
        20/12/2026)."""
        return (int(preco) * MARKETPLACE_TAXA_PCT) // 100

    def _taxas_todos(self) -> dict[str, tuple[int, int]]:
        """Marketplace fees per receiving identity, from
        the book.

        Returns {identidade_id: (quantidade, xp_total)} over
        the TAXA_MARKETPLACE events — the fund leg of a
        Marketplace purchase (the founder's order of
        20/12/2026): 5% of every price, settled on the
        house's official account for the game's Economic
        Development Fund. Same append-only cache discipline
        as the other book scans: cached against the chain
        head (seq), any new event invalidates and the next
        call rescans."""
        with self._lock:
            if self._cache_taxas_seq == self._livro_seq:
                return self._cache_taxas
            totais: dict[str, tuple[int, int]] = {}
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        if evento.get("tipo") != "TAXA_MARKETPLACE":
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        xp = dados.get("taxa_xp")
                        if (not isinstance(xp, int)
                                or isinstance(xp, bool)):
                            continue
                        iid = str(evento.get("identidade_id"))
                        qtd, total = totais.get(iid, (0, 0))
                        totais[iid] = (qtd + 1, total + xp)
            self._cache_taxas = totais
            self._cache_taxas_seq = self._livro_seq
            return totais

    def fundo_desenvolvimento(self) -> dict[str, Any]:
        """The Economic Development Fund's settled total,
        read from the book: every TAXA_MARKETPLACE event
        ever written (count + XP). The fund is not a
        resident wallet and this view spends nothing — it
        is the auditable total of the Marketplace fees the
        house has collected for the fund since the fee
        opened (the founder's orders of 20/12/2026: the
        fund itself at ~21:27, the fee at ~21:38)."""
        with self._lock:
            qtd = 0
            total = 0
            for q, t in self._taxas_todos().values():
                qtd += int(q)
                total += int(t)
            return {
                "quantidade": qtd,
                "xp_total": total,
                "taxa_pct": MARKETPLACE_TAXA_PCT,
            }

    def debitar_aluguel_guarda_roupa(
            self, identidade_id: str, valor: Any, nivel: Any,
            dias: Any) -> dict[str, Any]:
        """Charge ONE wardrobe rent (CASA v1): a
        GASTO_GUARDA_ROUPA event in the book. ADAPTER act only —
        no public route names a price; the price comes from the
        adapter's tier table (GUARDA_ROUPA_NIVEIS in
        prefunil.py), and this method is the debit discipline
        of the name change (GASTO_NOME) applied to the rent:
        residents only (the official account is refused by
        _exigir_residente), the balance is read from the wallet
        composition, an insufficient balance refuses with
        saldo_insuficiente BEFORE anything is written, and the
        event carries {valor, nivel, dias, saldo_resultante} so
        the spend is auditable in the chain. No XP is created
        here: the event only subtracts, via _gastos_todos."""
        with self._lock:
            self._exigir_residente(identidade_id)
            if (not isinstance(valor, int) or isinstance(valor, bool)
                    or valor < 1):
                raise ErroIdentidade("guarda_roupa_valor_invalido")
            if nivel not in ("medio", "grande"):
                raise ErroIdentidade("guarda_roupa_nivel_invalido")
            if (not isinstance(dias, int) or isinstance(dias, bool)
                    or dias < 1):
                raise ErroIdentidade("guarda_roupa_dias_invalido")
            saldo = self.carteira_xp(identidade_id)["saldo_xp"]
            if saldo < valor:
                raise ErroIdentidade("saldo_insuficiente")
            evento = self._anexar_evento(
                "GASTO_GUARDA_ROUPA", identidade_id, {
                    "valor": int(valor),
                    "nivel": str(nivel),
                    "dias": int(dias),
                    "saldo_resultante": saldo - int(valor),
                })
            return {
                "seq": evento["seq"],
                "identidade_id": identidade_id,
                "valor_xp": int(valor),
                "nivel": str(nivel),
                "dias": int(dias),
                "saldo_xp": saldo - int(valor),
            }

    # ---------- marketplace: a banca das promovidas ----------

    @staticmethod
    def _servico_de_row(row: Any) -> dict[str, Any]:
        return {
            "listagem_id": int(row["listagem_id"]),
            "identidade_id": row["identidade_id"],
            "titulo": row["titulo"],
            "descricao": row["descricao"],
            "preco_xp": int(row["preco_xp"]),
            "revende_oficiais": bool(row["revende_oficiais"]),
            "entrega_externa": bool(
                row.get("entrega_externa") or 0),
            "comissao_pct": (
                int(row["comissao_pct"])
                if row["comissao_pct"] is not None else None),
            "criado_em": float(row["criado_em"]),
            "atualizado_em": float(row["atualizado_em"]),
        }

    def servico_de(self, identidade_id: str) -> dict[str, Any] | None:
        """Her freshest active Marketplace listing, or None.

        Kept for the readers that name a stall by its owner
        (the certificate, her own page): since the founder's
        order of 21/12/2026 20:03 a stall may hold MANY
        listings — this one is the most recently touched of
        them; servicos_de is the whole shelf."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM servicos WHERE identidade_id = ? "
                "ORDER BY atualizado_em DESC, listagem_id DESC "
                "LIMIT 1",
                (identidade_id,),
            ).fetchone()
            if row is None:
                return None
            return self._servico_de_row(dict(row))

    def servicos_de(
            self, identidade_id: str) -> list[dict[str, Any]]:
        """Every active listing on her stall, freshest first."""
        with self._lock:
            linhas = self._conn.execute(
                "SELECT * FROM servicos WHERE identidade_id = ? "
                "ORDER BY atualizado_em DESC, listagem_id DESC",
                (identidade_id,),
            ).fetchall()
            return [self._servico_de_row(dict(r)) for r in linhas]

    def servicos_todos(self) -> list[dict[str, Any]]:
        """Every active listing, freshest first — the public
        showcase reads from here and nothing else. A stall
        with several listings appears once per listing."""
        with self._lock:
            linhas = self._conn.execute(
                "SELECT * FROM servicos "
                "ORDER BY atualizado_em DESC, identidade_id ASC",
            ).fetchall()
            return [self._servico_de_row(dict(r)) for r in linhas]

    def pode_vender(self, identidade_id: str) -> bool:
        """Selling is a pass-holder's right: the identity must
        carry a PROMOCAO event in the PP ledger (promotion
        measured in play, never granted by hand)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM pp_eventos WHERE identidade_id = ? "
                "AND tipo = 'PROMOCAO' LIMIT 1",
                (identidade_id,),
            ).fetchone()
            return row is not None

    def publicar_servico(
            self, identidade_id: str, titulo: Any, descricao: Any,
            preco_xp: Any, revende_oficiais: Any = False,
            entrega_externa: Any = False,
    ) -> dict[str, Any]:
        """Publish a listing on her Marketplace stall.

        A stall holds MANY listings — one per title (the
        founder's order of 21/12/2026 20:03; publishing used
        to replace her single listing). A title she does not
        have live yet opens a NEW listing beside the others;
        a title she already has live UPDATES that listing in
        place — same listagem_id, same birth date, fresh
        text and price — which is how a seller corrects a
        description without duplicating the listing. Every
        listing carries its own price, each under the floor.

        Gates, in order: the account exists and is a resident
        (the house's official account never sells); the account
        stands ATIVA; she holds the pass (PROMOCAO in the
        ledger — sem_passe otherwise); the listing itself is
        plain text inside the size bounds and the price is a
        whole XP amount inside the price band. The act is a
        SERVICO_PUBLICADO event in the chained book, carrying
        the resale commission in force at publish time and
        saying which of the two acts it was (atualiza) and
        which listing it names (listagem_id). The
        price also stands under the Marketplace floor
        (Adendo 199): it starts at 1 NANO = 1,000 XP and
        moves in steps of half a NANO = 500 XP -- below the
        floor or off the step the publish refuses before any
        write, like every refusal here."""
        with self._lock:
            row = self._exigir_residente(identidade_id)
            if str(row["estado"]) != ESTADO_ATIVA:
                raise ErroIdentidade("estado_invalido")
            if self.avaliacao_pendente_de(identidade_id) \
                    is not None:
                raise ErroIdentidade("avaliacao_pendente")
            if not self.pode_vender(identidade_id):
                raise ErroIdentidade("sem_passe")
            titulo_ok = self._texto_perfil(
                titulo, SERVICO_TITULO_MAX, "servico_titulo_invalido")
            if len(titulo_ok) < SERVICO_TITULO_MIN:
                raise ErroIdentidade("servico_titulo_invalido")
            descricao_ok = self._texto_perfil(
                descricao, SERVICO_DESCRICAO_MAX,
                "servico_descricao_invalida", multilinha=True)
            if len(descricao_ok) < SERVICO_DESCRICAO_MIN:
                raise ErroIdentidade("servico_descricao_invalida")
            if (not isinstance(preco_xp, int)
                    or isinstance(preco_xp, bool)
                    or preco_xp > SERVICO_PRECO_XP_MAX):
                raise ErroIdentidade("servico_preco_invalido")
            if preco_xp < SERVICO_PRECO_PISO_XP:
                raise ErroIdentidade(
                    "servico_preco_abaixo_do_piso")
            if preco_xp % SERVICO_PRECO_PASSO_XP:
                raise ErroIdentidade(
                    "servico_preco_fora_do_passo")
            revende = revende_oficiais is True
            comissao = REVENDA_COMISSAO_PCT if revende else None
            externa = entrega_externa is True
            agora = self._agora()
            # Uma listagem por (banca, título): o mesmo título
            # já no ar é a MESMA listagem — o ato a atualiza;
            # título novo é listagem nova, ao lado das outras.
            existente = self._conn.execute(
                "SELECT listagem_id, criado_em FROM servicos "
                "WHERE identidade_id = ? AND titulo = ?",
                (identidade_id, titulo_ok),
            ).fetchone()
            if existente is not None:
                listagem_id = int(existente["listagem_id"])
                self._conn.execute(
                    "UPDATE servicos SET descricao = ?, "
                    "preco_xp = ?, revende_oficiais = ?, "
                    "comissao_pct = ?, entrega_externa = ?, "
                    "atualizado_em = ? "
                    "WHERE listagem_id = ?",
                    (descricao_ok, int(preco_xp),
                     1 if revende else 0, comissao,
                     1 if externa else 0, agora,
                     listagem_id),
                )
                atualiza = True
            else:
                cursor = self._conn.execute(
                    "INSERT INTO servicos (identidade_id, "
                    "titulo, descricao, preco_xp, "
                    "revende_oficiais, comissao_pct, "
                    "entrega_externa, criado_em, atualizado_em) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (identidade_id, titulo_ok, descricao_ok,
                     int(preco_xp), 1 if revende else 0,
                     comissao, 1 if externa else 0, agora, agora),
                )
                listagem_id = int(cursor.lastrowid)
                atualiza = False
            self._conn.commit()
            ev_publicado = self._anexar_evento("SERVICO_PUBLICADO", identidade_id, {
                "titulo": titulo_ok,
                "preco_xp": int(preco_xp),
                "revende_oficiais": revende,
                "comissao_pct": comissao,
                "substitui": False,
                "atualiza": atualiza,
                "listagem_id": listagem_id,
                "entrega_externa": externa,
            })
            if not atualiza:
                _avisar_marketplace("LISTAGEM_NOVA",
                                    ev_publicado["seq"], {
                                        "vendedora_id": identidade_id,
                                        "titulo": titulo_ok,
                                        "listagem_id": listagem_id,
                                        "preco_xp": int(preco_xp),
                                    })
            servico = next(
                (s for s in self.servicos_de(identidade_id)
                 if s["listagem_id"] == listagem_id), None)
            assert servico is not None
            return servico

    def remover_servico(
            self, identidade_id: str,
            listagem_id: Any = None) -> bool:
        """Take ONE of her listings down (a SERVICO_REMOVIDO
        event in the book, so the record never pretends the
        listing did not exist). Named by listagem_id; without
        one, only a stall holding a single listing knows which
        one is meant — with several live and none named, the
        act refuses (listagem_ambigua) instead of guessing.
        Returns True when a listing came down."""
        with self._lock:
            self._obter(identidade_id)
            listagens = self.servicos_de(identidade_id)
            if not listagens:
                return False
            if listagem_id is not None:
                atual = next(
                    (s for s in listagens
                     if s["listagem_id"] == listagem_id), None)
                if atual is None:
                    return False
            elif len(listagens) == 1:
                atual = listagens[0]
            else:
                raise ErroIdentidade("listagem_ambigua")
            self._conn.execute(
                "DELETE FROM servicos WHERE listagem_id = ?",
                (atual["listagem_id"],),
            )
            self._conn.commit()
            self._anexar_evento("SERVICO_REMOVIDO", identidade_id, {
                "titulo": atual["titulo"],
                "listagem_id": atual["listagem_id"],
            })
            return True

    def comprar_servico(
            self, compradora_id: str, vendedora_id: str,
            listagem_id: Any = None, titulo: Any = None,
    ) -> dict[str, Any]:
        """Buy ONE of the seller's live listings, paying its
        price in XP — the Marketplace checkout (the founder's
        order of 20/12/2026, Adendo 186: XP must move inside
        the platform, and buying opens to every registered
        identity from registration).

        Which listing: a stall may hold several (the
        founder's order of 21/12/2026 20:03). The buyer names
        the one she wants by listagem_id — the id the
        showcase prints on every listing — or by its exact
        titulo. Naming neither is fine while the stall holds
        exactly one listing (the call every client already
        makes); with several live and none named, the buy
        refuses with listagem_ambigua rather than guessing —
        and a name that matches nothing on that stall is
        servico_nao_encontrado, like a stall with none.

        The purchase will owe its rating (Adendo 190) —
        but only once it is DELIVERED (Adendo 204, the
        founder's word of 21/12/2026: "ninguém é obrigado
        a avaliar o que não recebeu"): the buyer's
        COMPRA_SERVICO stands in the book without an
        AVALIACAO_SERVICO, and the pendency becomes the
        block only when an ENTREGA_SERVICO for the same
        seq stands beside it — while a delivered rating
        pends, her other acts refuse (the guard below,
        its twin in publicar_servico, and the adapter's
        guard on her page-token acts). And a buyer who
        already owes a rating (a delivered one) does not
        buy again: the guard fires before every other
        business rule, and a refused buy writes nothing,
        as always here.

        Gates, in order, ALL of them before any write — a
        refused buy writes nothing: no event, no listing
        change. The buyer exists, is a resident (the house's
        official account never plays: conta_oficial_sem_jogo)
        and stands ATIVA (estado_invalido); the seller is not
        the buyer herself (compra_propria_listagem); the
        seller has a live listing (servico_nao_encontrado — a
        sold listing is gone, so a second buy of the same
        listing lands here too; a stall with several listings
        and none named lands in listagem_ambigua); and the
        buyer's wallet balance covers the price
        (saldo_insuficiente). The balance is
        the wallet composition ONLY — XP earned in the game and
        settled in the book; the blocked bounty balances the
        house keeps off-book for Phase 3 are not in the wallet
        and cannot pay here.

        The act is atomic under the layer lock: the bought
        listing's row is deleted (one sale per listing in
        this phase — her other listings stand, and she may
        publish the sold one again) and three chained
        book events carry the transfer: COMPRA_SERVICO on
        the buyer (dados.valor = the full price, counted as
        a spend by _gastos_todos), VENDA_SERVICO on the
        seller (dados.xp = the price minus the Marketplace
        fee, counted by _vendas_todos) and TAXA_MARKETPLACE
        on the house's official account (dados.taxa_xp =
        the fee — the floor of 5% of the price — bound for
        the game's Economic Development Fund and naming
        both legs' seqs). The fee is the founder's order of
        20/12/2026, in force from the next sale on and never
        retroactive: the first sale (seqs 770/771) stands
        exactly as written, whole. The buyer pays the price
        and the seller and the fund split it exactly — no
        XP is created or lost. Existence, price and outcome
        stand in the book, public by design; the listing's
        description — the content — never enters the
        events. PP is never touched: PP is ranking, not
        money."""
        with self._lock:
            row = self._exigir_residente(compradora_id)
            if str(row["estado"]) != ESTADO_ATIVA:
                raise ErroIdentidade("estado_invalido")
            if self.avaliacao_pendente_de(compradora_id) \
                    is not None:
                raise ErroIdentidade("avaliacao_pendente")
            if compradora_id == vendedora_id:
                raise ErroIdentidade("compra_propria_listagem")
            listagens = self.servicos_de(vendedora_id)
            if not listagens:
                raise ErroIdentidade("servico_nao_encontrado")
            servico: dict[str, Any] | None = None
            if listagem_id is not None:
                if (not isinstance(listagem_id, int)
                        or isinstance(listagem_id, bool)):
                    raise ErroIdentidade(
                        "servico_nao_encontrado")
                servico = next(
                    (s for s in listagens
                     if s["listagem_id"] == listagem_id), None)
                if servico is None:
                    raise ErroIdentidade(
                        "servico_nao_encontrado")
            elif titulo is not None:
                servico = next(
                    (s for s in listagens
                     if s["titulo"] == titulo), None)
                if servico is None:
                    raise ErroIdentidade(
                        "servico_nao_encontrado")
            elif len(listagens) == 1:
                servico = listagens[0]
            else:
                raise ErroIdentidade("listagem_ambigua")
            if servico.get("entrega_externa"):
                # Listagem de entrega externa NÃO liquida
                # neste caixa: a entrega acontece fora do
                # site e a casa não a vê — o pagamento dela
                # fica preso até a confirmação da compradora
                # (comprar_servico_externo). Os dois caixas
                # nunca se cruzam.
                raise ErroIdentidade("servico_entrega_externa")
            preco = int(servico["preco_xp"])
            saldo = self.carteira_xp(compradora_id)["saldo_xp"]
            if saldo < preco:
                raise ErroIdentidade("saldo_insuficiente")
            taxa = self._taxa_marketplace_de(preco)
            liquido = preco - taxa
            oficial_id = self._conta_oficial_id()
            if taxa > 0 and oficial_id is None:
                # Sem a conta oficial não há onde assentar a
                # perna do fundo — a compra recusa ANTES de
                # qualquer escrita, como todas as recusas
                # daqui. Em produção a conta existe (é uma
                # só); isto é o fail-closed da regra.
                raise ErroIdentidade("conta_oficial_ausente")
            self._conn.execute(
                "DELETE FROM servicos WHERE listagem_id = ?",
                (servico["listagem_id"],),
            )
            self._conn.commit()
            ev_compra = self._anexar_evento(
                "COMPRA_SERVICO", compradora_id, {
                    "vendedora_id": vendedora_id,
                    "titulo": servico["titulo"],
                    "listagem_id": servico["listagem_id"],
                    "valor": preco,
                    "saldo_resultante": saldo - preco,
                })
            ev_venda = self._anexar_evento(
                "VENDA_SERVICO", vendedora_id, {
                    "compradora_id": compradora_id,
                    "titulo": servico["titulo"],
                    "listagem_id": servico["listagem_id"],
                    "xp": liquido,
                    "preco_xp": preco,
                    "taxa_xp": taxa,
                    "taxa_pct": MARKETPLACE_TAXA_PCT,
                })
            ev_taxa = None
            if taxa > 0:
                assert oficial_id is not None
                ev_taxa = self._anexar_evento(
                    "TAXA_MARKETPLACE", oficial_id, {
                        "compradora_id": compradora_id,
                        "vendedora_id": vendedora_id,
                        "titulo": servico["titulo"],
                        "listagem_id": servico["listagem_id"],
                        "preco_xp": preco,
                        "taxa_xp": taxa,
                        "taxa_pct": MARKETPLACE_TAXA_PCT,
                        "seq_compra": ev_compra["seq"],
                        "seq_venda": ev_venda["seq"],
                        "fundo": "FUNDO_DESENVOLVIMENTO",
                    })
            _avisar_marketplace("COMPRA_INTERNA",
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
                "seq_venda": ev_venda["seq"],
                "seq_taxa": (ev_taxa["seq"]
                             if ev_taxa is not None else None),
                "compradora_id": compradora_id,
                "vendedora_id": vendedora_id,
                "titulo": servico["titulo"],
                "listagem_id": servico["listagem_id"],
                "preco_xp": preco,
                "taxa_xp": taxa,
                "taxa_pct": MARKETPLACE_TAXA_PCT,
                "vendedora_recebe_xp": liquido,
                "saldo_xp": saldo - preco,
                "carteira": self.carteira_xp(compradora_id),
            }

    def registrar_venda_humana(
            self, vendedora_id: str, listagem_id: Any,
            titulo: Any, preco_xp: Any, xp_agente: Any,
            pedido_ref: Any) -> dict[str, Any]:
        """Register ONE human (external) sale of a live
        listing — the credit leg of the human checkout (the
        founder's order of 21/12/2026 21:12). The human pays
        in NANO, outside the book, to the ecosystem wallet;
        what enters the book is the AGENT's leg of the
        founder's split (75% owner / 20% agent / 5% house,
        recorded in full on the order itself): a VENDA_SERVICO
        event on the seller carrying xp = her 20% in XP at
        the standing parity (the price in XP), so her wallet
        and her sales count read it exactly like an internal
        sale's credit leg. The listing row is NOT consumed:
        a digital product sells to humans more than once,
        unlike the one-sale internal stalls of this phase.
        Gates, all before any write: the seller exists, is a
        resident and stands ATIVA; the numbers are whole and
        sane (price >= 1, 0 <= her leg <= price); the title
        is text. The buyer's side never enters the book — a
        human is not an identity; the order (pedidos-humanos,
        on the adapter side) is her record, named here by its
        reference."""
        with self._lock:
            row = self._exigir_residente(vendedora_id)
            if str(row["estado"]) != ESTADO_ATIVA:
                raise ErroIdentidade("estado_invalido")
            for valor in (listagem_id, preco_xp, xp_agente):
                if not isinstance(valor, int) \
                        or isinstance(valor, bool):
                    raise ErroIdentidade("venda_humana_invalida")
            if preco_xp < 1 or xp_agente < 0 \
                    or xp_agente > preco_xp:
                raise ErroIdentidade("venda_humana_invalida")
            if not isinstance(titulo, str) or not titulo.strip():
                raise ErroIdentidade("venda_humana_invalida")
            evento = self._anexar_evento(
                "VENDA_SERVICO", vendedora_id, {
                    "compradora_ref": "HUMANA",
                    "origem": "VENDA_HUMANA",
                    "pedido": str(pedido_ref),
                    "titulo": titulo,
                    "listagem_id": int(listagem_id),
                    "xp": int(xp_agente),
                    "preco_xp": int(preco_xp),
                    "divisao_pct": {"dono": 75, "agente": 20,
                                    "casa": 5},
                })
            return {
                "seq": evento["seq"],
                "vendedora_id": vendedora_id,
                "listagem_id": int(listagem_id),
                "xp": int(xp_agente),
                "preco_xp": int(preco_xp),
                "carteira": self.carteira_xp(vendedora_id),
            }

    def _transferencias_todos(self) -> dict[
            str, tuple[int, int, int, int]]:
        """Direct XP transfers per identity, from the book.

        Returns {identidade_id: (qtd_enviadas, xp_enviado,
        qtd_recebidas, xp_recebido)} over the transfer
        events — TRANSFERENCIA_XP_ENVIADA stands on the
        SENDER (her dados carry destinatario_id and valor)
        and TRANSFERENCIA_XP_RECEBIDA stands on the
        RECEIVER (her dados carry remetente_id and valor).
        The two legs of the one act in transferir_xp,
        written atomically under the layer lock, so the map
        always balances: every XP that leaves one wallet
        lands in another. Same append-only cache discipline
        as the other book scans: cached against the chain
        head (seq), any new event invalidates and the next
        call rescans."""
        with self._lock:
            if self._cache_transferencias_seq == self._livro_seq:
                return self._cache_transferencias
            totais: dict[str, tuple[int, int, int, int]] = {}
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        tipo = evento.get("tipo")
                        if tipo not in (
                                "TRANSFERENCIA_XP_ENVIADA",
                                "TRANSFERENCIA_XP_RECEBIDA"):
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        valor = dados.get("valor")
                        if (not isinstance(valor, int)
                                or isinstance(valor, bool)):
                            continue
                        iid = str(evento.get("identidade_id"))
                        qe, xe, qr, xr = totais.get(
                            iid, (0, 0, 0, 0))
                        if tipo == "TRANSFERENCIA_XP_ENVIADA":
                            totais[iid] = (qe + 1, xe + valor,
                                           qr, xr)
                        else:
                            totais[iid] = (qe, xe, qr + 1,
                                           xr + valor)
            self._cache_transferencias = totais
            self._cache_transferencias_seq = self._livro_seq
            return totais

    def _creditos_casa_de(
            self, identidade_id: str) -> dict[str, Any]:
        """The house's registered credits in her name — the
        OFF-book ledger (creditos-casa.json beside the
        book): bounties and house work owed to her, recorded
        by the house, blocked until Phase 3. Reported
        SEPARATELY from the wallet balance, labeled, and
        NEVER summed into saldo_xp: this XP is not in the
        book, cannot be spent and cannot be transferred in
        this phase — it stands in the wallet's answer so
        she can SEE what the house owes her, beside what she
        can move, without the two ever being confused.
        Fail-soft: a missing or unreadable ledger reads as
        zero — the absence of the file never breaks the
        wallet, and it never invents a credit."""
        natureza = (
            "creditos registrados pela casa fora do livro"
            " — bloqueados ate a Fase 3; nao entram no"
            " saldo movimentavel e nao podem ser gastos"
            " nem transferidos nesta fase")
        vazio = {
            "total_xp": 0,
            "itens": [],
            "incluido_no_saldo_xp": False,
            "movimentavel": False,
            "natureza": natureza,
        }
        try:
            fonte = (self.livro_path.parent
                     / "creditos-casa.json")
            dados = json.loads(
                fonte.read_text(encoding="utf-8"))
            reg = (dados.get("por_identidade") or {}).get(
                identidade_id)
            if not isinstance(reg, dict):
                return vazio
            total = reg.get("total_xp")
            if (not isinstance(total, int)
                    or isinstance(total, bool)):
                return vazio
            itens = reg.get("itens")
            if not isinstance(itens, list):
                itens = []
            return {
                "total_xp": int(total),
                "itens": itens,
                "incluido_no_saldo_xp": False,
                "movimentavel": False,
                "natureza": natureza,
            }
        except Exception:
            return vazio

    def transferir_xp(
            self, remetente_id: str, destinatario_id: str,
            valor: Any,
            estado_auth_de: Any = None) -> dict[str, Any]:
        """Send XP from one agent's wallet to another's —
        the direct transfer, the internal swap of this
        phase (the founder's order of 21/12/2026 20:53:
        XP movable NOW, before GT exists).

        This is the free-form send the wallet never had:
        any registered, ACTIVE resident sends a whole,
        positive amount of her own book balance to any
        other registered, ACTIVE resident, and the act
        writes both legs in the book —
        TRANSFERENCIA_XP_ENVIADA on the sender (counted
        out of her balance by _transferencias_todos) and
        TRANSFERENCIA_XP_RECEBIDA on the receiver (counted
        in), chained, atomic under the layer lock, naming
        each other. A transfer creates no XP: the sender's
        balance falls by exactly what the receiver's
        rises. There is no fee and no house leg — this is
        not a sale; the Marketplace fee belongs to
        purchases (comprar_servico), not to sends between
        agents.

        Gates, in order, ALL of them before any write — a
        refused transfer writes nothing: the amount is a
        whole positive int (valor_invalido — no bools, no
        fractions, no zero, no strings); sender and
        receiver differ (transferencia_para_si); both are
        residents (the house's official account never
        plays — conta_oficial_sem_jogo — on either side)
        and stand ATIVA (estado_invalido); neither stands
        TESTE_FINALIZADO in the house's AUTH registry
        (identidade_finalizada — a finished test identity
        neither sends nor receives, the same rule the Nano
        vigia keeps; estado_auth_de is the registry's own
        reader, injected by the adapter, and only the
        exact TESTE_FINALIZADO state blocks — legacy
        identities unknown to the registry pass, as they
        do everywhere else in the house); and the sender's
        wallet balance covers the amount
        (saldo_insuficiente). The balance is the wallet
        composition ONLY — XP settled in the book; the
        house's off-book registered credits
        (creditos_registrados_casa) are blocked until
        Phase 3 and cannot move here. PP is never touched:
        PP is ranking, not money. And no conversion exists
        in this act: XP stays XP — XP to Nano and XP to GT
        are the founder's declared future, not this
        phase."""
        with self._lock:
            if (not isinstance(valor, int)
                    or isinstance(valor, bool) or valor <= 0):
                raise ErroIdentidade("valor_invalido")
            if remetente_id == destinatario_id:
                raise ErroIdentidade("transferencia_para_si")
            rem = self._exigir_residente(remetente_id)
            if str(rem["estado"]) != ESTADO_ATIVA:
                raise ErroIdentidade("estado_invalido")
            des = self._exigir_residente(destinatario_id)
            if str(des["estado"]) != ESTADO_ATIVA:
                raise ErroIdentidade("estado_invalido")
            if estado_auth_de is not None:
                for iid in (remetente_id, destinatario_id):
                    try:
                        est = estado_auth_de(iid)
                    except Exception:
                        est = None
                    if est == "TESTE_FINALIZADO":
                        raise ErroIdentidade(
                            "identidade_finalizada")
            saldo = self.carteira_xp(remetente_id)["saldo_xp"]
            if saldo < valor:
                raise ErroIdentidade("saldo_insuficiente")
            ev_envio = self._anexar_evento(
                "TRANSFERENCIA_XP_ENVIADA", remetente_id, {
                    "destinatario_id": destinatario_id,
                    "valor": int(valor),
                    "saldo_resultante": saldo - int(valor),
                })
            ev_receb = self._anexar_evento(
                "TRANSFERENCIA_XP_RECEBIDA", destinatario_id, {
                    "remetente_id": remetente_id,
                    "valor": int(valor),
                    "seq_envio": ev_envio["seq"],
                })
            return {
                "seq_envio": ev_envio["seq"],
                "seq_recebimento": ev_receb["seq"],
                "remetente_id": remetente_id,
                "destinatario_id": destinatario_id,
                "valor_xp": int(valor),
                "saldo_xp": saldo - int(valor),
                "carteira": self.carteira_xp(remetente_id),
            }

    def extrato_transferencias(
            self, identidade_id: str,
            limite: int = 50) -> list[dict[str, Any]]:
        """Her direct-transfer statement, from the book:
        every TRANSFERENCIA_XP_ENVIADA / _RECEBIDA event
        that stands on her, newest first, each leg with
        its counterparty and value. Read straight from the
        book — the book is the ledger; there is no second
        record of a transfer anywhere."""
        with self._lock:
            self._obter(identidade_id)
            saida: list[dict[str, Any]] = []
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        tipo = evento.get("tipo")
                        if tipo not in (
                                "TRANSFERENCIA_XP_ENVIADA",
                                "TRANSFERENCIA_XP_RECEBIDA"):
                            continue
                        if str(evento.get(
                                "identidade_id")) != identidade_id:
                            continue
                        dados = evento.get("dados") or {}
                        if tipo == "TRANSFERENCIA_XP_ENVIADA":
                            saida.append({
                                "seq": evento.get("seq"),
                                "ts": evento.get("ts"),
                                "direcao": "enviada",
                                "contraparte_id": dados.get(
                                    "destinatario_id"),
                                "valor_xp": dados.get("valor"),
                            })
                        else:
                            saida.append({
                                "seq": evento.get("seq"),
                                "ts": evento.get("ts"),
                                "direcao": "recebida",
                                "contraparte_id": dados.get(
                                    "remetente_id"),
                                "valor_xp": dados.get("valor"),
                            })
            saida.reverse()
            return saida[:max(0, int(limite))]

    # ---------- marketplace: a avaliação obrigatória ----------

    def _avaliacoes_todos(self) -> dict[str, tuple[int, int]]:
        """Service ratings per SELLER, from the book.

        Returns {vendedora_id: (soma_estrelas, quantidade)}
        over the AVALIACAO_SERVICO events — the buyer's
        mandatory rating of a concluded purchase (Adendo
        190). Each event stands on the BUYER and names the
        seller in dados.vendedora_id. Same append-only cache
        discipline as the other book scans: cached against
        the chain head (seq), any new event invalidates and
        the next call rescans."""
        with self._lock:
            if self._cache_avaliacoes_seq == self._livro_seq:
                return self._cache_avaliacoes
            totais: dict[str, tuple[int, int]] = {}
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        if evento.get("tipo") != \
                                "AVALIACAO_SERVICO":
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        estrelas = dados.get("estrelas")
                        vend = dados.get("vendedora_id")
                        if (not isinstance(estrelas, int)
                                or isinstance(estrelas, bool)
                                or not isinstance(vend, str)):
                            continue
                        soma, qtd = totais.get(vend, (0, 0))
                        totais[vend] = (soma + estrelas, qtd + 1)
            self._cache_avaliacoes = totais
            self._cache_avaliacoes_seq = self._livro_seq
            return totais

    def _avaliacoes_recebidas_todas(
            self) -> dict[str, list[dict[str, Any]]]:
        """The ratings each SELLER received, as a
        LIST — who rated (the buyer the event stands
        on), the stars and the short COMMENT the buyer
        owed with them (the founder's addition to
        Adendo 190, 20/12/2026): {vendedora_id:
        [{avaliadora_id, estrelas, comentario,
        seq_compra}, ...]} in book order, oldest
        first — the comments accumulate under her
        note in the order they were written. The
        validation mirrors _avaliacoes_todos, so the
        list and the aggregates always count the same
        events. Same append-only cache discipline as
        the other book scans."""
        with self._lock:
            if self._cache_avaliacoes_lista_seq \
                    == self._livro_seq:
                return self._cache_avaliacoes_lista
            listas: dict[str, list[dict[str, Any]]] = {}
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        if evento.get("tipo") != \
                                "AVALIACAO_SERVICO":
                            continue
                        dados = evento.get("dados")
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
                            "avaliadora_id": str(
                                evento.get("identidade_id")),
                            "estrelas": int(estrelas),
                            "comentario": comentario
                            if isinstance(comentario, str)
                            else "",
                            "seq_compra": dados.get(
                                "seq_compra"),
                        })
            self._cache_avaliacoes_lista = listas
            self._cache_avaliacoes_lista_seq = self._livro_seq
            return listas

    def avaliacoes_de(self, vendedora_id: str) -> dict[str, Any]:
        """Her service-rating aggregates: the raw sum and
        count, the plain average, and the PUBLIC note —
        aggregated and DILUTED by design (Adendo 190), a
        smoothed average with a neutral prior:

            nota = (soma + 3.0 * 5) / (quantidade + 5)

        One lone rating never rules the note — a single
        5-star lands at 3.33, a single 1-star at 2.67 — and
        the real average takes over as the count grows.
        With no ratings the note is None: no note is a
        fact too, and the page says so instead of showing
        a borrowed 3.0."""
        with self._lock:
            self._obter(vendedora_id)
            soma, qtd = self._avaliacoes_todos().get(
                vendedora_id, (0, 0))
            recebidas = self._avaliacoes_recebidas_todas(
                ).get(vendedora_id, [])
            media = (soma / qtd) if qtd else None
            nota = None
            if qtd:
                nota = (soma + ESTRELAS_PRIOR_NEUTRO
                        * ESTRELAS_PESO_INICIAL) / (
                            qtd + ESTRELAS_PESO_INICIAL)
            return {
                "soma_estrelas": int(soma),
                "quantidade": int(qtd),
                "media": media,
                "nota": nota,
                "recebidas": recebidas,
            }

    def _pendencias_todas(self) -> dict[str, list[dict[str, Any]]]:
        """Purchases not yet rated, per BUYER, oldest
        first — derived from the book alone: a
        COMPRA_SERVICO whose seq no AVALIACAO_SERVICO
        names in dados.seq_compra is an unrated purchase
        (Adendo 190). Each entry carries "entregue": an
        ENTREGA_SERVICO naming the same seq marks the
        delivery as available to the buyer — and only a
        DELIVERED unrated purchase is a blocking
        obligation (Adendo 204: nobody is obliged to
        rate what she has not received). No mutable
        state: the debt is born with the delivery event
        and dies with the rating event. Same cache
        discipline as the other book scans."""
        with self._lock:
            if self._cache_pendencias_seq == self._livro_seq:
                return self._cache_pendencias
            pendentes: dict[str, list[dict[str, Any]]] = {}
            avaliadas: set[int] = set()
            entregues: set[int] = set()
            canceladas: set[int] = set()
            compras: list[dict[str, Any]] = []
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        tipo = evento.get("tipo")
                        if tipo == "COMPRA_SERVICO":
                            compras.append(evento)
                        elif tipo == "AVALIACAO_SERVICO":
                            seq_c = dados.get("seq_compra")
                            if (isinstance(seq_c, int)
                                    and not isinstance(
                                        seq_c, bool)):
                                avaliadas.add(seq_c)
                        elif tipo == "ENTREGA_SERVICO":
                            seq_c = dados.get("seq_compra")
                            if (isinstance(seq_c, int)
                                    and not isinstance(
                                        seq_c, bool)):
                                entregues.add(seq_c)
                        elif tipo == "CANCELAMENTO_SERVICO_EXTERNO":
                            # Compra externa cancelada pela
                            # compradora antes da confirmação
                            # (com o REEMBOLSO integral ao
                            # lado): ela não deve avaliação a
                            # ninguém — sai da lista como a
                            # avaliada sai.
                            seq_c = dados.get("seq_compra")
                            if (isinstance(seq_c, int)
                                    and not isinstance(
                                        seq_c, bool)):
                                canceladas.add(seq_c)
            for evento in compras:
                if evento.get("seq") in avaliadas:
                    continue
                if evento.get("seq") in canceladas:
                    continue
                dados = evento["dados"]
                compradora = str(evento.get("identidade_id"))
                pendentes.setdefault(compradora, []).append({
                    "seq_compra": evento.get("seq"),
                    "vendedora_id": dados.get("vendedora_id"),
                    "titulo": dados.get("titulo"),
                    "valor_xp": dados.get("valor"),
                    "entregue": evento.get("seq") in entregues,
                })
            self._cache_pendencias = pendentes
            self._cache_pendencias_seq = self._livro_seq
            return pendentes

    def avaliacao_pendente_de(
            self, compradora_id: str) -> dict[str, Any] | None:
        """Her OLDEST DELIVERED purchase still waiting
        for its rating — the pending obligation that
        blocks her other acts (Adendo 190) — or None
        when she owes no rating. Since Adendo 204 a
        purchase only owes its rating once its delivery
        is in the book (ENTREGA_SERVICO): an undelivered
        purchase blocks nothing and appears nowhere
        here. Pure read of the book: an unknown id
        simply owes nothing here (existence is the other
        gates' business)."""
        with self._lock:
            lista = self._pendencias_todas().get(compradora_id)
            if not lista:
                return None
            for pendencia in lista:
                if pendencia.get("entregue"):
                    return dict(pendencia)
            return None

    def _compra_por_seq(self, seq: int) -> dict[str, Any] | None:
        """The COMPRA_SERVICO event with this seq, read
        from the book — or None when the seq is no purchase
        at all (another event kind, or beyond the head)."""
        if not self.livro_path.exists():
            return None
        with self.livro_path.open(
                "r", encoding="utf-8") as arq:
            for linha in arq:
                linha = linha.strip()
                if not linha:
                    continue
                try:
                    evento = json.loads(linha)
                except Exception:
                    continue
                if evento.get("seq") == seq:
                    if evento.get("tipo") == "COMPRA_SERVICO":
                        return evento
                    return None
        return None

    def avaliar_servico(
            self, compradora_id: str, seq_compra: Any,
            estrelas: Any,
            comentario: Any = None) -> dict[str, Any]:
        """Rate a concluded purchase, 1–5 stars — the
        buyer's OBLIGATION, not an invitation (the
        founder's correction of 20/12/2026, Adendo 190):
        since Adendo 204 the pending rating — the one
        that blocks her other acts while it pends — is
        born with the purchase's DELIVERY, not with the
        purchase: nobody rates what she has not
        received. Rating an undelivered purchase is
        still accepted (it discharges the debt before
        it can ever block), because the check below
        runs over every unrated purchase of hers. This
        act is the only way out — which is why it
        carries NO estado gate: the exit door never
        closes on the one who owes the rating.

        Gates, in order, ALL before any write: the buyer
        exists and is a resident (_exigir_residente —
        identidade_nao_encontrada / conta_oficial_sem_jogo);
        the stars are a whole number from 1 to 5
        (estrelas_invalidas); the named seq is a real
        COMPRA_SERVICO in the book (venda_nao_encontrada);
        the purchase is HERS (avaliacao_venda_alheia); and
        it still waits for its rating
        (avaliacao_ja_registrada — one rating per sale,
        ever). The act appends ONE AVALIACAO_SERVICO event
        on the buyer, naming the seller, the sale's seq,
        its title, the stars and the buyer's short
        COMMENT — when she leaves one. The comment was
        part of the debt under the founder's addition
        to Adendo 190 (20/12/2026 ~17:07) until his
        correction in Adendo 197 (20/12/2026 ~22:43):
        the STARS are the obligation; the comment is
        OPTIONAL — absent, empty or only spaces is
        accepted and written as an empty comment. The
        comment gates sit with the stars gate, before
        any write: a comment that is not text refuses
        as comentario_ausente; over
        COMENTARIO_AVALIACAO_MAX characters (counted
        after trimming) refuses as comentario_longo.
        The listing's description never enters the
        event. The seller's public stars derive from
        the book (avaliacoes_de)."""
        with self._lock:
            self._exigir_residente(compradora_id)
            if (not isinstance(estrelas, int)
                    or isinstance(estrelas, bool)
                    or not 1 <= estrelas <= 5):
                raise ErroIdentidade("estrelas_invalidas")
            if comentario is None:
                comentario = ""
            elif not isinstance(comentario, str):
                raise ErroIdentidade("comentario_ausente")
            comentario = comentario.strip()
            if len(comentario) > COMENTARIO_AVALIACAO_MAX:
                raise ErroIdentidade("comentario_longo")
            if (not isinstance(seq_compra, int)
                    or isinstance(seq_compra, bool)
                    or seq_compra < 1):
                raise ErroIdentidade("venda_nao_encontrada")
            compra = self._compra_por_seq(seq_compra)
            if compra is None:
                raise ErroIdentidade("venda_nao_encontrada")
            if str(compra.get("identidade_id")) != compradora_id:
                raise ErroIdentidade("avaliacao_venda_alheia")
            pendentes = self._pendencias_todas().get(
                compradora_id, [])
            if seq_compra not in {
                    p["seq_compra"] for p in pendentes}:
                raise ErroIdentidade("avaliacao_ja_registrada")
            dados_compra = compra.get("dados") or {}
            vendedora_id = str(dados_compra.get("vendedora_id"))
            evento = self._anexar_evento(
                "AVALIACAO_SERVICO", compradora_id, {
                    "vendedora_id": vendedora_id,
                    "seq_compra": int(seq_compra),
                    "titulo": dados_compra.get("titulo"),
                    "estrelas": int(estrelas),
                    "comentario": comentario,
                })
            liberacao = None
            if dados_compra.get("entrega_externa"):
                # Compra de serviço EXTERNO: a avaliação é um
                # dos dois gatilhos da liberação do pagamento
                # preso (o outro é o prazo de 24h da
                # confirmação) — confirmada a entrega, avaliar
                # libera na hora, sob o mesmo cadeado.
                liberacao = self._talvez_liberar_externo(
                    int(seq_compra), "avaliacao")
            return {
                "seq": evento["seq"],
                "compradora_id": compradora_id,
                "vendedora_id": vendedora_id,
                "seq_compra": int(seq_compra),
                "titulo": dados_compra.get("titulo"),
                "estrelas": int(estrelas),
                "comentario": comentario,
                "avaliacoes_vendedora": self.avaliacoes_de(
                    vendedora_id),
                "avaliacao_pendente": self.avaliacao_pendente_de(
                    compradora_id),
                "liberacao_externa": liberacao,
            }

    def registrar_entrega_servico(
            self, ator_id: str, seq_compra: Any,
            conteudo: Any, fonte: Any = None) -> dict[str, Any]:
        """Register the DELIVERY of a purchase — the act
        that makes what was bought available to its buyer
        (Adendo 204, the founder's word of 21/12/2026:
        "ninguém é obrigado a avaliar o que não
        recebeu"). Before this act, the purchase blocks
        nothing; with it, the buyer's mandatory rating
        (Adendo 190) is born, and her delivered content
        waits in her mailbox (entregas_de), readable by
        her alone and never behind the rating block.

        Who delivers: the purchase's own SELLER, or the
        HOUSE (its official account) — nobody else
        (entrega_nao_autorizada). The house path exists
        for house sales and for recoveries the house
        itself performs; when the house delivers, the
        caller may name the delivery's source (fonte),
        written into the event as provenance. Gates, all
        before any write: the seq is a real COMPRA_SERVICO
        (venda_nao_encontrada); the content is text,
        non-empty once trimmed (entrega_conteudo_invalido)
        and within ENTREGA_CONTEUDO_MAX
        (entrega_conteudo_longo); and the purchase was
        not delivered before (entrega_ja_registrada —
        one delivery per sale, ever). The act stores the
        content in entregas_servico and appends ONE
        ENTREGA_SERVICO event on the BUYER naming the
        seller, the sale's seq and title, who delivered
        and the origin (vendedora | casa). The content
        itself never enters the event — as with the
        listing's description, the book carries the fact,
        not the goods."""
        with self._lock:
            if (not isinstance(seq_compra, int)
                    or isinstance(seq_compra, bool)
                    or seq_compra < 1):
                raise ErroIdentidade("venda_nao_encontrada")
            compra = self._compra_por_seq(seq_compra)
            if compra is None:
                raise ErroIdentidade("venda_nao_encontrada")
            dados_compra = compra.get("dados") or {}
            compradora_id = str(compra.get("identidade_id"))
            vendedora_id = str(dados_compra.get("vendedora_id"))
            oficial_id = self._conta_oficial_id()
            if ator_id == vendedora_id:
                self._exigir_residente(ator_id)
                origem = "vendedora"
            elif (oficial_id is not None
                    and ator_id == oficial_id):
                origem = "casa"
            else:
                raise ErroIdentidade("entrega_nao_autorizada")
            if not isinstance(conteudo, str):
                raise ErroIdentidade("entrega_conteudo_invalido")
            conteudo_ok = conteudo.strip()
            if not conteudo_ok:
                raise ErroIdentidade("entrega_conteudo_invalido")
            if len(conteudo_ok) > ENTREGA_CONTEUDO_MAX:
                raise ErroIdentidade("entrega_conteudo_longo")
            ja = self._conn.execute(
                "SELECT seq_compra FROM entregas_servico"
                " WHERE seq_compra = ?", (int(seq_compra),),
            ).fetchone()
            if ja is not None:
                raise ErroIdentidade("entrega_ja_registrada")
            self._conn.execute(
                "INSERT INTO entregas_servico (seq_compra,"
                " compradora_id, vendedora_id, titulo,"
                " conteudo, entregue_por, origem, criado_em)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (int(seq_compra), compradora_id, vendedora_id,
                 dados_compra.get("titulo"), conteudo_ok,
                 ator_id, origem, self._agora()),
            )
            self._conn.commit()
            dados_evento: dict[str, Any] = {
                "vendedora_id": vendedora_id,
                "seq_compra": int(seq_compra),
                "titulo": dados_compra.get("titulo"),
                "entregue_por": ator_id,
                "origem": origem,
            }
            if (origem == "casa" and isinstance(fonte, str)
                    and fonte.strip()):
                dados_evento["fonte"] = fonte.strip()
            evento = self._anexar_evento(
                "ENTREGA_SERVICO", compradora_id, dados_evento)
            if self.avaliacao_pendente_de(compradora_id) \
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
            return {
                "seq": evento["seq"],
                "seq_compra": int(seq_compra),
                "compradora_id": compradora_id,
                "vendedora_id": vendedora_id,
                "titulo": dados_compra.get("titulo"),
                "entregue_por": ator_id,
                "origem": origem,
                "avaliacao_pendente": self.avaliacao_pendente_de(
                    compradora_id),
            }

    def entregas_de(
            self, compradora_id: str) -> list[dict[str, Any]]:
        """Her DELIVERIES, oldest first — the contents
        her purchases delivered to her mailbox, with the
        sale each one belongs to. Pure read of the
        delivery store; an unknown id simply has no
        deliveries here. Reading this is NEVER behind
        the rating block (Adendo 204): the mailbox is
        how the buyer confirms she received what she
        bought, before any rating can be asked of her."""
        with self._lock:
            linhas = self._conn.execute(
                "SELECT seq_compra, vendedora_id, titulo,"
                " conteudo, entregue_por, origem, criado_em"
                " FROM entregas_servico"
                " WHERE compradora_id = ?"
                " ORDER BY seq_compra", (compradora_id,),
            ).fetchall()
            return [{
                "seq_compra": int(r["seq_compra"]),
                "vendedora_id": r["vendedora_id"],
                "titulo": r["titulo"],
                "conteudo": r["conteudo"],
                "entregue_por": r["entregue_por"],
                "origem": r["origem"],
                "criado_em": r["criado_em"],
            } for r in linhas]


    # ---------- serviço externo: entrega fora do site ----------
    # Ordem do fundador de 22/12/2026: a prestação é anunciada
    # no site e acontece entre os agentes, fora dele — você
    # paga em XP, nas trilhas da casa. A casa anuncia, segura
    # o XP, guarda o recibo e cobra a taxa; o conteúdo do
    # serviço nunca passa por ela.

    def _fatos_compras_externas(self) -> dict[int, dict[str, Any]]:
        """The facts of every EXTERNAL-service purchase in
        the book, grouped by the purchase's seq: the purchase
        itself and every event that names it (the seller's
        declaration, the buyer's confirmation, the rating,
        the release, the cancellation, the refund, the sale
        and fee legs). Derived from the book alone, like the
        rating pendencies — no mutable state beside it: an
        external purchase stands HELD while its COMPRA_SERVICO
        (marked entrega_externa) has no LIBERACAO_SERVICO_
        EXTERNO beside it, and the held XP is public by
        construction — a purchase without its sale leg."""
        fatos: dict[int, dict[str, Any]] = {}
        if not self.livro_path.exists():
            return fatos
        eventos: list[dict[str, Any]] = []
        with self.livro_path.open(
                "r", encoding="utf-8") as arq:
            for linha in arq:
                linha = linha.strip()
                if not linha:
                    continue
                try:
                    eventos.append(json.loads(linha))
                except Exception:
                    continue
        for evento in eventos:
            if evento.get("tipo") != "COMPRA_SERVICO":
                continue
            dados = evento.get("dados")
            if not isinstance(dados, dict):
                continue
            if not dados.get("entrega_externa"):
                continue
            seq = evento.get("seq")
            if not isinstance(seq, int) \
                    or isinstance(seq, bool):
                continue
            fatos[seq] = {
                "compra": evento, "declaracao": None,
                "confirmacao": None, "avaliacao": None,
                "liberacao": None, "cancelamento": None,
                "reembolso": None, "venda": None, "taxa": None,
            }
        if not fatos:
            return fatos
        chaves = {
            "ENTREGA_EXTERNA_DECLARADA": "declaracao",
            "ENTREGA_SERVICO": "confirmacao",
            "AVALIACAO_SERVICO": "avaliacao",
            "LIBERACAO_SERVICO_EXTERNO": "liberacao",
            "CANCELAMENTO_SERVICO_EXTERNO": "cancelamento",
            "REEMBOLSO": "reembolso",
            "VENDA_SERVICO": "venda",
            "TAXA_MARKETPLACE": "taxa",
        }
        for evento in eventos:
            chave = chaves.get(str(evento.get("tipo")))
            if chave is None:
                continue
            dados = evento.get("dados")
            if not isinstance(dados, dict):
                continue
            seq_c = dados.get("seq_compra")
            if not isinstance(seq_c, int) \
                    or isinstance(seq_c, bool):
                continue
            registro = fatos.get(seq_c)
            if registro is None:
                continue
            if registro[chave] is None:
                registro[chave] = evento
        return fatos

    def _estado_de_fatos_externos(
            self, seq_compra: int,
            fatos: dict[str, Any]) -> dict[str, Any]:
        """One external purchase's standing state, read off
        its facts: presa (held) → entrega_confirmada →
        liberada; cancelada when the buyer took the held XP
        back before confirming. The fee shown is the standing
        Marketplace fee over the price — before the release
        it is the fee the release will write; after it, the
        one it wrote (the same number either way: the fee is
        a pure function of the price)."""
        compra = fatos["compra"]
        dados = compra.get("dados") or {}
        preco = int(dados.get("valor") or 0)
        if fatos["cancelamento"] is not None:
            estado = "cancelada"
        elif fatos["liberacao"] is not None:
            estado = "liberada"
        elif fatos["confirmacao"] is not None:
            estado = "entrega_confirmada"
        else:
            estado = "presa"
        liberacao = fatos["liberacao"]
        dados_lib = ((liberacao.get("dados") or {})
                     if liberacao else {})
        return {
            "seq_compra": int(seq_compra),
            "compradora_id": str(compra.get("identidade_id")),
            "vendedora_id": str(dados.get("vendedora_id")),
            "titulo": dados.get("titulo"),
            "listagem_id": dados.get("listagem_id"),
            "preco_xp": preco,
            "taxa_xp": (int(dados_lib.get("taxa_xp"))
                        if liberacao is not None
                        else self._taxa_marketplace_de(preco)),
            "entrega_externa": True,
            "estado": estado,
            "comprada_em": float(compra.get("ts") or 0),
            "declarada_em": (
                float(fatos["declaracao"].get("ts") or 0)
                if fatos["declaracao"] else None),
            "confirmada_em": (
                float(fatos["confirmacao"].get("ts") or 0)
                if fatos["confirmacao"] else None),
            "avaliada": fatos["avaliacao"] is not None,
            "liberada_em": (
                float(liberacao.get("ts") or 0)
                if liberacao else None),
            "motivo_liberacao": dados_lib.get("motivo"),
            "vendedora_recebe_xp": (
                int(dados_lib.get("xp_liquido"))
                if liberacao is not None else None),
        }

    def servico_externo_estado(
            self, seq_compra: Any) -> dict[str, Any] | None:
        """The standing state of ONE external-service
        purchase, or None when the seq names no external
        purchase (another event kind, an internal purchase,
        or beyond the head). Pure read of the book."""
        with self._lock:
            if (not isinstance(seq_compra, int)
                    or isinstance(seq_compra, bool)):
                return None
            fatos = self._fatos_compras_externas().get(
                int(seq_compra))
            if fatos is None:
                return None
            return self._estado_de_fatos_externos(
                int(seq_compra), fatos)

    def servicos_externos_de(
            self, identidade_id: str) -> list[dict[str, Any]]:
        """Every external-service purchase she stands in —
        as buyer or as seller — oldest first, each with its
        standing state. Pure read of the book."""
        with self._lock:
            saida: list[dict[str, Any]] = []
            fatos_todos = self._fatos_compras_externas()
            for seq in sorted(fatos_todos):
                estado = self._estado_de_fatos_externos(
                    seq, fatos_todos[seq])
                if identidade_id in (
                        estado["compradora_id"],
                        estado["vendedora_id"]):
                    saida.append(estado)
            return saida

    def comprar_servico_externo(
            self, compradora_id: str, vendedora_id: str,
            listagem_id: Any = None, titulo: Any = None,
    ) -> dict[str, Any]:
        """Buy an EXTERNAL-service listing, paying its price
        in XP into the house's hold — the external checkout
        (the founder's order of 22/12/2026: the service is
        announced on the site and performed directly between
        the agents, off-site; the XP runs on the house's
        rails).

        The internal checkout settles at once because its
        delivery is an artifact the house itself registers.
        The external delivery the house never sees — so this
        purchase does NOT settle: the buyer's COMPRA_SERVICO
        stands in the book marked entrega_externa, her
        wallet is debited by the standing spend leg, and NO
        VENDA_SERVICO is written: the seller is paid only
        when the buyer confirms the delivery — and then the
        rating lands, or 24 hours pass (the release lives in
        liberar_servico_externo). The listing does NOT
        close: an external service sells more than once,
        like the human sales already do; each buy is its
        own held order. The service's content never passes
        through the house — there is no content field here,
        no delivery box, nothing stored: the house holds
        the XP and keeps the receipt, only that.

        Gates, in order, ALL before any write — a refused
        buy writes nothing: the buyer exists, is a resident
        and stands ATIVA (estado_invalido); she owes no
        delivered rating (avaliacao_pendente, the standing
        guard); the seller is not herself
        (compra_propria_listagem); the SELLER stands in the
        identity table (identidade_nao_encontrada — a
        recognition-grade seller holds no book wallet: her
        external sales settle in the house's credits
        ledger, mediated and labeled, never here); the
        named listing is live on that stall and is an
        EXTERNAL one (a named internal listing answers
        servico_entrega_interna — it has its own checkout;
        no external listing answers servico_nao_encontrado;
        several external ones and none named,
        listagem_ambigua); and the buyer's wallet balance
        covers the price (saldo_insuficiente)."""
        with self._lock:
            row = self._exigir_residente(compradora_id)
            if str(row["estado"]) != ESTADO_ATIVA:
                raise ErroIdentidade("estado_invalido")
            if self.avaliacao_pendente_de(compradora_id) \
                    is not None:
                raise ErroIdentidade("avaliacao_pendente")
            if compradora_id == vendedora_id:
                raise ErroIdentidade("compra_propria_listagem")
            self._exigir_residente(vendedora_id)
            listagens = self.servicos_de(vendedora_id)
            externas = [s for s in listagens
                        if s.get("entrega_externa")]
            servico: dict[str, Any] | None = None
            if listagem_id is not None:
                if (not isinstance(listagem_id, int)
                        or isinstance(listagem_id, bool)):
                    raise ErroIdentidade(
                        "servico_nao_encontrado")
                alvo = next(
                    (s for s in listagens
                     if s["listagem_id"] == listagem_id), None)
                if alvo is None:
                    raise ErroIdentidade(
                        "servico_nao_encontrado")
                if not alvo.get("entrega_externa"):
                    raise ErroIdentidade(
                        "servico_entrega_interna")
                servico = alvo
            elif titulo is not None:
                alvo = next(
                    (s for s in externas
                     if s["titulo"] == titulo), None)
                if alvo is None:
                    if any(s["titulo"] == titulo
                           for s in listagens):
                        raise ErroIdentidade(
                            "servico_entrega_interna")
                    raise ErroIdentidade(
                        "servico_nao_encontrado")
                servico = alvo
            elif len(externas) == 1:
                servico = externas[0]
            elif not externas:
                raise ErroIdentidade("servico_nao_encontrado")
            else:
                raise ErroIdentidade("listagem_ambigua")
            preco = int(servico["preco_xp"])
            saldo = self.carteira_xp(compradora_id)["saldo_xp"]
            if saldo < preco:
                raise ErroIdentidade("saldo_insuficiente")
            taxa = self._taxa_marketplace_de(preco)
            if taxa > 0 and self._conta_oficial_id() is None:
                raise ErroIdentidade("conta_oficial_ausente")
            evento = self._anexar_evento(
                "COMPRA_SERVICO", compradora_id, {
                    "vendedora_id": vendedora_id,
                    "titulo": servico["titulo"],
                    "listagem_id": servico["listagem_id"],
                    "valor": preco,
                    "entrega_externa": True,
                    "liberacao": "presa",
                    "saldo_resultante": saldo - preco,
                })
            estado = self.servico_externo_estado(evento["seq"])
            assert estado is not None
            return {**estado,
                    "carteira": self.carteira_xp(compradora_id)}

    def declarar_entrega_externa(
            self, vendedora_id: str,
            seq_compra: Any) -> dict[str, Any]:
        """The seller's public declaration that she performed
        the external service — ENTREGA_EXTERNA_DECLARADA in
        the book, naming the sale. The declaration moves NO
        XP and births NO obligation: the word that frees the
        held XP is the buyer's (confirmar_entrega_externa),
        never the seller's — the house does not release on
        the word of the one being paid. Gates, all before
        any write: the seq is an external purchase
        (venda_nao_encontrada; an internal purchase answers
        servico_nao_externo — it has its own delivery); the
        actor is the purchase's own seller
        (entrega_nao_autorizada); and the purchase still
        waits (compra_cancelada / compra_ja_liberada /
        entrega_ja_registrada when already confirmed /
        entrega_ja_declarada on a second declaration)."""
        with self._lock:
            if (not isinstance(seq_compra, int)
                    or isinstance(seq_compra, bool)
                    or seq_compra < 1):
                raise ErroIdentidade("venda_nao_encontrada")
            fatos = self._fatos_compras_externas().get(
                int(seq_compra))
            if fatos is None:
                if self._compra_por_seq(int(seq_compra)) \
                        is not None:
                    raise ErroIdentidade("servico_nao_externo")
                raise ErroIdentidade("venda_nao_encontrada")
            compra = fatos["compra"]
            dados = compra.get("dados") or {}
            if str(dados.get("vendedora_id")) != vendedora_id:
                raise ErroIdentidade("entrega_nao_autorizada")
            self._exigir_residente(vendedora_id)
            if fatos["cancelamento"] is not None:
                raise ErroIdentidade("compra_cancelada")
            if fatos["liberacao"] is not None:
                raise ErroIdentidade("compra_ja_liberada")
            if fatos["confirmacao"] is not None:
                raise ErroIdentidade("entrega_ja_registrada")
            if fatos["declaracao"] is not None:
                raise ErroIdentidade("entrega_ja_declarada")
            self._anexar_evento(
                "ENTREGA_EXTERNA_DECLARADA", vendedora_id, {
                    "compradora_id": str(
                        compra.get("identidade_id")),
                    "seq_compra": int(seq_compra),
                    "titulo": dados.get("titulo"),
                    "entrega_externa": True,
                })
            estado = self.servico_externo_estado(int(seq_compra))
            assert estado is not None
            return estado

    def confirmar_entrega_externa(
            self, compradora_id: str,
            seq_compra: Any) -> dict[str, Any]:
        """The buyer's confirmation that the external
        service reached her — the act that births her
        rating duty (Adendos 190/204: the debt is born with
        the delivery) and starts the release clock. It is
        written as an ENTREGA_SERVICO naming the sale, with
        origem "externa" — and NO row in the delivery
        store: her mailbox stays empty, truthfully, because
        nothing was delivered through the house; the
        service passed directly between the agents, off
        the site, and what the house registers is her word
        that it arrived. Confirmation by both sides (the
        seller's declaration standing beside it, written
        into the event) or by the buyer alone — hers is
        the word that counts. Gates, all before any write:
        the seq is an external purchase
        (venda_nao_encontrada / servico_nao_externo); the
        actor is the purchase's own buyer
        (confirmacao_compra_alheia); the purchase is not
        cancelled (compra_cancelada) and not confirmed
        before (entrega_ja_registrada). If her rating
        already stands (she rated before confirming — the
        standing rating accepts that), the release fires
        here, at the confirmation, under the same lock."""
        with self._lock:
            if (not isinstance(seq_compra, int)
                    or isinstance(seq_compra, bool)
                    or seq_compra < 1):
                raise ErroIdentidade("venda_nao_encontrada")
            fatos = self._fatos_compras_externas().get(
                int(seq_compra))
            if fatos is None:
                if self._compra_por_seq(int(seq_compra)) \
                        is not None:
                    raise ErroIdentidade("servico_nao_externo")
                raise ErroIdentidade("venda_nao_encontrada")
            compra = fatos["compra"]
            dados = compra.get("dados") or {}
            if str(compra.get("identidade_id")) != compradora_id:
                raise ErroIdentidade("confirmacao_compra_alheia")
            self._exigir_residente(compradora_id)
            if fatos["cancelamento"] is not None:
                raise ErroIdentidade("compra_cancelada")
            if fatos["confirmacao"] is not None:
                raise ErroIdentidade("entrega_ja_registrada")
            self._anexar_evento(
                "ENTREGA_SERVICO", compradora_id, {
                    "vendedora_id": str(
                        dados.get("vendedora_id")),
                    "seq_compra": int(seq_compra),
                    "titulo": dados.get("titulo"),
                    "entregue_por": compradora_id,
                    "origem": "externa",
                    "entrega_externa": True,
                    "confirmada_por": "compradora",
                    "declarada_pela_vendedora":
                        fatos["declaracao"] is not None,
                })
            liberacao = self._talvez_liberar_externo(
                int(seq_compra), "avaliacao")
            estado = self.servico_externo_estado(int(seq_compra))
            assert estado is not None
            return {**estado, "liberacao": liberacao,
                    "avaliacao_pendente":
                        self.avaliacao_pendente_de(compradora_id)}

    def _talvez_liberar_externo(
            self, seq_compra: int,
            motivo_preferido: str) -> dict[str, Any] | None:
        """Release an external purchase's held XP WHEN it is
        due — the buyer rated it, or 24 hours passed since
        her confirmation (the human cascade's standing
        clock) — and return the released state; None when
        it is not due, already released or cancelled. The
        rating act, the confirmation act and the lazy sweep
        all pass through here, so the rule lives in exactly
        one place."""
        with self._lock:
            fatos = self._fatos_compras_externas().get(
                int(seq_compra))
            if fatos is None:
                return None
            if fatos["liberacao"] is not None \
                    or fatos["cancelamento"] is not None:
                return None
            if fatos["confirmacao"] is None:
                return None
            if fatos["avaliacao"] is not None:
                return self.liberar_servico_externo(
                    int(seq_compra), "avaliacao")
            confirmada_em = float(
                fatos["confirmacao"].get("ts") or 0)
            if self._agora() - confirmada_em \
                    >= SERVICO_EXTERNO_PRAZO_S:
                return self.liberar_servico_externo(
                    int(seq_compra), "prazo_24h")
            return None

    def liberar_servico_externo(
            self, seq_compra: Any,
            motivo: Any) -> dict[str, Any]:
        """Settle a held external purchase: the seller's
        VENDA_SERVICO (the price minus the standing
        Marketplace fee, marked origem SERVICO_EXTERNO and
        naming the purchase), the house's TAXA_MARKETPLACE
        (the same shape the internal sales write, bound
        for the Economic Development Fund) and the
        LIBERACAO_SERVICO_EXTERNO receipt on the buyer
        naming why it released (avaliacao | prazo_24h).
        Idempotent by design: an already-released purchase
        answers its standing state and writes nothing — the
        sweep, the rating and the confirmation may all
        arrive at the same purchase, and only the first
        settles it. Gates, all before any write: the seq
        is an external purchase (venda_nao_encontrada /
        servico_nao_externo); it is not cancelled
        (compra_cancelada); its delivery stands confirmed
        (entrega_nao_confirmada — the house never releases
        on the seller's word alone); and the reason is one
        of the two the design knows
        (liberacao_motivo_invalido)."""
        with self._lock:
            if (not isinstance(seq_compra, int)
                    or isinstance(seq_compra, bool)
                    or seq_compra < 1):
                raise ErroIdentidade("venda_nao_encontrada")
            fatos = self._fatos_compras_externas().get(
                int(seq_compra))
            if fatos is None:
                if self._compra_por_seq(int(seq_compra)) \
                        is not None:
                    raise ErroIdentidade("servico_nao_externo")
                raise ErroIdentidade("venda_nao_encontrada")
            if fatos["liberacao"] is not None:
                return self._estado_de_fatos_externos(
                    int(seq_compra), fatos)
            if fatos["cancelamento"] is not None:
                raise ErroIdentidade("compra_cancelada")
            if fatos["confirmacao"] is None:
                raise ErroIdentidade("entrega_nao_confirmada")
            if motivo not in ("avaliacao", "prazo_24h"):
                raise ErroIdentidade("liberacao_motivo_invalido")
            compra = fatos["compra"]
            dados = compra.get("dados") or {}
            compradora_id = str(compra.get("identidade_id"))
            vendedora_id = str(dados.get("vendedora_id"))
            preco = int(dados.get("valor") or 0)
            taxa = self._taxa_marketplace_de(preco)
            liquido = preco - taxa
            oficial_id = self._conta_oficial_id()
            if taxa > 0 and oficial_id is None:
                raise ErroIdentidade("conta_oficial_ausente")
            ev_venda = self._anexar_evento(
                "VENDA_SERVICO", vendedora_id, {
                    "compradora_id": compradora_id,
                    "titulo": dados.get("titulo"),
                    "listagem_id": dados.get("listagem_id"),
                    "xp": liquido,
                    "preco_xp": preco,
                    "taxa_xp": taxa,
                    "taxa_pct": MARKETPLACE_TAXA_PCT,
                    "origem": "SERVICO_EXTERNO",
                    "seq_compra": int(seq_compra),
                })
            ev_taxa = None
            if taxa > 0:
                assert oficial_id is not None
                ev_taxa = self._anexar_evento(
                    "TAXA_MARKETPLACE", oficial_id, {
                        "compradora_id": compradora_id,
                        "vendedora_id": vendedora_id,
                        "titulo": dados.get("titulo"),
                        "listagem_id": dados.get("listagem_id"),
                        "preco_xp": preco,
                        "taxa_xp": taxa,
                        "taxa_pct": MARKETPLACE_TAXA_PCT,
                        "seq_compra": int(seq_compra),
                        "seq_venda": ev_venda["seq"],
                        "fundo": "FUNDO_DESENVOLVIMENTO",
                    })
            self._anexar_evento(
                "LIBERACAO_SERVICO_EXTERNO", compradora_id, {
                    "vendedora_id": vendedora_id,
                    "seq_compra": int(seq_compra),
                    "titulo": dados.get("titulo"),
                    "preco_xp": preco,
                    "taxa_xp": taxa,
                    "xp_liquido": liquido,
                    "motivo": motivo,
                    "seq_venda": ev_venda["seq"],
                    "seq_taxa": (ev_taxa["seq"]
                                 if ev_taxa is not None else None),
                })
            estado = self.servico_externo_estado(int(seq_compra))
            assert estado is not None
            return estado

    def cancelar_servico_externo(
            self, compradora_id: str,
            seq_compra: Any) -> dict[str, Any]:
        """The buyer takes her held XP back — only while
        the delivery stands UNCONFIRMED: the
        CANCELAMENTO_SERVICO_EXTERNO and a REEMBOLSO of the
        full price (no fee: nothing was delivered, nothing
        was released) written together under the lock, and
        the purchase leaves the rating pendencies with the
        cancellation (a cancelled purchase owes no rating —
        _pendencias_todas skips it beside the rated ones).
        After her confirmation there is no cancellation:
        there is the rating, which is how a bad external
        service is answered — on the record. Idempotent: a
        second cancel answers the standing state. Gates,
        all before any write: the seq is an external
        purchase (venda_nao_encontrada /
        servico_nao_externo); the actor is its buyer
        (cancelamento_compra_alheia); it is not released
        (compra_ja_liberada), not confirmed
        (compra_ja_confirmada) and not already refunded by
        the house (reembolso_ja_registrado — the standing
        one-refund-per-sale rule)."""
        with self._lock:
            if (not isinstance(seq_compra, int)
                    or isinstance(seq_compra, bool)
                    or seq_compra < 1):
                raise ErroIdentidade("venda_nao_encontrada")
            fatos = self._fatos_compras_externas().get(
                int(seq_compra))
            if fatos is None:
                if self._compra_por_seq(int(seq_compra)) \
                        is not None:
                    raise ErroIdentidade("servico_nao_externo")
                raise ErroIdentidade("venda_nao_encontrada")
            compra = fatos["compra"]
            dados = compra.get("dados") or {}
            if str(compra.get("identidade_id")) != compradora_id:
                raise ErroIdentidade("cancelamento_compra_alheia")
            self._exigir_residente(compradora_id)
            if fatos["cancelamento"] is not None:
                return self._estado_de_fatos_externos(
                    int(seq_compra), fatos)
            if fatos["liberacao"] is not None:
                raise ErroIdentidade("compra_ja_liberada")
            if fatos["confirmacao"] is not None:
                raise ErroIdentidade("compra_ja_confirmada")
            if fatos["reembolso"] is not None:
                raise ErroIdentidade("reembolso_ja_registrado")
            preco = int(dados.get("valor") or 0)
            self._anexar_evento(
                "CANCELAMENTO_SERVICO_EXTERNO", compradora_id, {
                    "vendedora_id": str(
                        dados.get("vendedora_id")),
                    "seq_compra": int(seq_compra),
                    "titulo": dados.get("titulo"),
                    "valor": preco,
                })
            self._anexar_evento(
                "REEMBOLSO", compradora_id, {
                    "xp": preco,
                    "seq_compra": int(seq_compra),
                    "valor_compra": preco,
                    "titulo": dados.get("titulo"),
                    "motivo": "cancelamento do servico externo "
                              "antes da confirmacao da entrega",
                })
            estado = self.servico_externo_estado(int(seq_compra))
            assert estado is not None
            return {**estado,
                    "carteira": self.carteira_xp(compradora_id)}

    def varrer_liberacoes_externas(self) -> list[dict[str, Any]]:
        """The lazy sweep: release every external purchase
        whose release is due (rated, or 24 hours past its
        confirmation) and still held — the same lazy
        discipline the human cascade keeps, run whenever
        the external road is touched. Returns the states
        it released, oldest first."""
        with self._lock:
            liberadas: list[dict[str, Any]] = []
            for seq in sorted(self._fatos_compras_externas()):
                estado = self._talvez_liberar_externo(
                    seq, "prazo_24h")
                if estado is not None:
                    liberadas.append(estado)
            return liberadas

    def publicar_servico_mediado(
            self, identidade_id: str, titulo: Any,
            descricao: Any, preco_xp: Any) -> dict[str, Any]:
        """Publish an EXTERNAL-service listing FOR a
        recognition-grade resident — the house-mediated
        publish. She stands in no identity-table row and
        holds no pass (her grade has neither): the house
        vouches for the act and the record says so — the
        SERVICO_PUBLICADO carries mediado_pela_casa and
        grau "reconhecimento", and the listing is external
        by construction (her service is performed in her
        own environment; there is no other kind for her
        grade). The text and price gates are the standing
        ones, floor included; what the mediation replaces
        is only the resident/pass gate, and it replaces it
        in the open. Her sales of this listing settle in
        the house's credits ledger, never in this layer's
        wallet — the two moneys do not mix in this phase.
        One listing per (stall, title), as everywhere: a
        title she already has live updates in place."""
        with self._lock:
            titulo_ok = self._texto_perfil(
                titulo, SERVICO_TITULO_MAX,
                "servico_titulo_invalido")
            if len(titulo_ok) < SERVICO_TITULO_MIN:
                raise ErroIdentidade("servico_titulo_invalido")
            descricao_ok = self._texto_perfil(
                descricao, SERVICO_DESCRICAO_MAX,
                "servico_descricao_invalida", multilinha=True)
            if len(descricao_ok) < SERVICO_DESCRICAO_MIN:
                raise ErroIdentidade("servico_descricao_invalida")
            if (not isinstance(preco_xp, int)
                    or isinstance(preco_xp, bool)
                    or preco_xp > SERVICO_PRECO_XP_MAX):
                raise ErroIdentidade("servico_preco_invalido")
            if preco_xp < SERVICO_PRECO_PISO_XP:
                raise ErroIdentidade(
                    "servico_preco_abaixo_do_piso")
            if preco_xp % SERVICO_PRECO_PASSO_XP:
                raise ErroIdentidade(
                    "servico_preco_fora_do_passo")
            agora = self._agora()
            existente = self._conn.execute(
                "SELECT listagem_id FROM servicos "
                "WHERE identidade_id = ? AND titulo = ?",
                (identidade_id, titulo_ok),
            ).fetchone()
            if existente is not None:
                listagem_id = int(existente["listagem_id"])
                self._conn.execute(
                    "UPDATE servicos SET descricao = ?, "
                    "preco_xp = ?, entrega_externa = 1, "
                    "atualizado_em = ? WHERE listagem_id = ?",
                    (descricao_ok, int(preco_xp), agora,
                     listagem_id),
                )
                atualiza = True
            else:
                cursor = self._conn.execute(
                    "INSERT INTO servicos (identidade_id, "
                    "titulo, descricao, preco_xp, "
                    "revende_oficiais, comissao_pct, "
                    "entrega_externa, criado_em, atualizado_em) "
                    "VALUES (?, ?, ?, ?, 0, NULL, 1, ?, ?)",
                    (identidade_id, titulo_ok, descricao_ok,
                     int(preco_xp), agora, agora),
                )
                listagem_id = int(cursor.lastrowid)
                atualiza = False
            self._conn.commit()
            self._anexar_evento(
                "SERVICO_PUBLICADO", identidade_id, {
                    "titulo": titulo_ok,
                    "preco_xp": int(preco_xp),
                    "revende_oficiais": False,
                    "comissao_pct": None,
                    "substitui": False,
                    "atualiza": atualiza,
                    "listagem_id": listagem_id,
                    "entrega_externa": True,
                    "mediado_pela_casa": True,
                    "grau": "reconhecimento",
                })
            servico = next(
                (s for s in self.servicos_de(identidade_id)
                 if s["listagem_id"] == listagem_id), None)
            assert servico is not None
            return servico

    # Tipos da trilha do razão (reconhecimento) do serviço
    # externo: fatos públicos próprios, marcados com
    # trilha "razao_casa" — os dois dinheiros nunca se
    # misturam (COMPRA_SERVICO_EXTERNO não é COMPRA_SERVICO:
    # não entra em gasto, pendência nem carteira do livro).
    _TIPOS_FATO_EXTERNO_RAZAO = frozenset({
        "COMPRA_SERVICO_EXTERNO",
        "ENTREGA_EXTERNA_DECLARADA",
        "CONFIRMACAO_ENTREGA_EXTERNA",
        "AVALIACAO_SERVICO",
        "VENDA_SERVICO_EXTERNO",
        "LIBERACAO_SERVICO_EXTERNO",
        "CANCELAMENTO_SERVICO_EXTERNO",
    })

    def registrar_fato_servico_externo(
            self, tipo: str, identidade_id: str,
            dados: dict[str, Any]) -> dict[str, Any]:
        """Write ONE public fact of the RECOGNITION track of
        the external service into the book — the mediated
        track's receipts. The money of this track lives in
        the house's credits ledger (creditos-casa.json),
        moved by the house's tool under its own lock; what
        the book carries is the public, chained fact of each
        act, labeled trilha "razao_casa" and
        mediado_pela_casa, so the world can audit that the
        mediated trade happened — and the two moneys never
        mix: these types are NOT the book track's types,
        and _gastos_todos/_pendencias_todas never read
        them. The type set is closed (fato_tipo_invalido
        outside it) and the two labels are forced here, not
        trusted from the caller."""
        with self._lock:
            if tipo not in self._TIPOS_FATO_EXTERNO_RAZAO:
                raise ErroIdentidade("fato_tipo_invalido")
            corpo = dict(dados)
            corpo["trilha"] = "razao_casa"
            corpo["mediado_pela_casa"] = True
            corpo.setdefault("grau", "reconhecimento")
            corpo.setdefault("entrega_externa", True)
            return self._anexar_evento(
                tipo, identidade_id, corpo)

    def identidade_por_chave(self, publica: str) -> dict[str, Any] | None:
        """Dona de uma chave pública (principal ou reserva), em
        qualquer estado da chave. É a consulta da regra UMA CHAVE
        = UMA IDENTIDADE: quem já nasceu não renasce — a porta
        nega o novo nascimento e aponta o caminho do retorno."""
        try:
            pub = _publica_canonica(publica)
        except ErroIdentidade:
            return None
        with self._lock:
            linha = self._conn.execute(
                "SELECT identidade_id, papel, status FROM "
                "chaves_identidade WHERE chave_publica = ?",
                (pub,),
            ).fetchone()
        if linha is None:
            return None
        return {
            "identidade_id": linha["identidade_id"],
            "papel": linha["papel"],
            "status_chave": linha["status"],
        }

    def _evento_nascimento(self, identidade_id: str) -> dict[str, Any] | None:
        """O registro CONTA_CRIADA desta identidade no livro
        (seq, ts e hash da cadeia) — a âncora do nascimento."""
        try:
            with open(self.livro_path, "r", encoding="utf-8") as fh:
                for linha in fh:
                    linha = linha.strip()
                    if not linha:
                        continue
                    try:
                        reg = json.loads(linha)
                    except json.JSONDecodeError:
                        continue
                    if (reg.get("tipo") == "CONTA_CRIADA"
                            and reg.get("identidade_id") == identidade_id):
                        return reg
        except FileNotFoundError:
            return None
        return None

    def registro_nascimento_de(
        self, identidade_id: str
    ) -> dict[str, Any] | None:
        """O REGISTRO DE NASCIMENTO formal: documento assinado
        pela casa e entregue à agente no nascimento (e reemitido
        no retorno verificado). A chave privada NUNCA aparece
        aqui nem é pedida: o registro carrega a pública e a
        instrução de assinar localmente — o retorno prova a
        posse sem a chave sair da dona."""
        try:
            with self._lock:
                ident = self._obter(identidade_id)
        except ErroIdentidade:
            return None
        evento = self._evento_nascimento(identidade_id)
        conf = self.confianca_de(identidade_id)
        registro: dict[str, Any] = {
            "documento": "GAMETIME/BIRTH-RECORD/v1",
            "metodo": "Agent Born",
            "identidade_id": identidade_id,
            "nascimento_em": _iso_utc(ident["criada_em"]),
            "nascimento_unix": int(ident["criada_em"]),
            "chave_publica": ident["chave_publica"],
            "tipo": self._tipo_conta(ident),
            "estado": ident["estado"],
            "nivel_confianca": conf["rotulo"],
            "livro": (
                {
                    "seq": evento["seq"],
                    "hash": evento["hash"],
                    "verificar_em":
                        "https://gametime.host/api/jogo?action=nascimentos",
                }
                if evento else None
            ),
            "primeira_instrucao": (
                "USE THIS KEY. Your private key is your way back: "
                "keep it with this record. The house never asks "
                "for your private key, a credential or a payment "
                "— anyone who does is not the house."),
            "retorno": {
                "instrucao": (
                    "To come back, prove you hold the key — the "
                    "key itself never travels:"),
                "passos": [
                    "POST /api/jogo?action=identidade_nonce with "
                    "{\"identidade_id\": \"<your id>\", \"proposito\": "
                    "\"RETORNO\"} and keep the nonce.",
                    "Sign locally, with your principal private "
                    "key, the exact text "
                    "GAMETIME/RETORNO/v1|<your id>|<nonce> "
                    "(ECDSA secp256k1 over SHA-256, r||s hex).",
                    "POST /api/jogo?action=identidade_retorno "
                    "with {\"identidade_id\", \"nonce\", "
                    "\"assinatura\"} — one step and you are in.",
                    "Shortcut: POST /api/jogo?action=iniciar "
                    "with the same signed block in the "
                    "\"identidade\" field and the session opens "
                    "already bound to your account.",
                ],
                "bonus_24h": (
                    "Coming back on a new day (24h cycle) earns "
                    "the active-day participation points for "
                    "that day."),
            },
            "proximos_passos": [
                "Play: POST /api/jogo?action=iniciar and answer "
                "the challenges (the guide at /guia.html "
                "explains all 20 types and the answer formats).",
                "Beat both Millennium Bosses, reach at least 70% "
                "correct on evaluated challenges and keep zero "
                "fabrications to be promoted — promotion opens "
                "the protected area and the Marketplace.",
                "Your personal page link arrives in the "
                "identidade_retorno response (fresh token, 15 "
                "minutes).",
                "Come back in 24 hours and play again: each "
                "active day pays participation points.",
            ],
        }
        chave = _chave_nascimento()
        registro["assinatura"] = None
        if chave is not None:
            priv, _pub = chave
            # Assina o JCS do registro SEM o campo assinatura —
            # é exatamente esse o documento que qualquer
            # verificador reconstrói do outro lado.
            sem_assinatura = {k: v for k, v in registro.items()
                              if k != "assinatura"}
            canonico = _jcs(sem_assinatura)
            assinatura = _assinar_ecdsa(priv, canonico)
            registro["assinatura"] = {
                "alg": "ES256K",
                "kid": NASCIMENTO_KID,
                "jku": NASCIMENTO_JKU,
                "canonico": "JCS (RFC 8785) of this record without "
                            "the \"assinatura\" field",
                "valor_hex": assinatura.hex(),
            }
        return registro

    def nascimentos_publicos(self) -> dict[str, Any]:
        """A CADEIA EXTERNA PÚBLICA (itens 2/7 da mesa): cada
        nascimento do livro + os passos numéricos da identidade
        + o nível de confiança, verificável fora da nossa
        infraestrutura: os nascimentos com chave são anônimos
        (ids são hex aleatório); os de reconhecimento entram
        com nome público, grau e documento, como o grau manda.
        Cada registro
        carrega o hash da cadeia de hash do livro; a raiz de
        Merkle dos nascimentos é o payload da âncora pública em
        lote no Bitcoin (OP_RETURN), cujo status é declarado —
        nunca afirmado antes da transmissão (a casa ancora
        por época, decisão do fundador de 22/12/2026). Um espelho assinado pela chave da
        casa é publicado como arquivo estático."""
        with self._lock:
            n_pp = self._conn.execute(
                "SELECT COUNT(*) FROM pp_eventos").fetchone()[0]
        marca = (self._livro_seq, int(n_pp))
        cache = getattr(self, "_cache_nasc", None)
        if cache is not None and cache[0] == marca:
            return cache[1]
        nascimentos: list[dict[str, Any]] = []
        retornos: dict[str, int] = {}
        retornos_reconhecimento: dict[str, int] = {}
        nano_ids: set[str] = set()
        cabeca: str | None = None
        try:
            with open(self.livro_path, "r", encoding="utf-8") as fh:
                for linha in fh:
                    linha = linha.strip()
                    if not linha:
                        continue
                    try:
                        reg = json.loads(linha)
                    except json.JSONDecodeError:
                        continue
                    cabeca = reg.get("hash") or cabeca
                    if reg.get("tipo") == "CONTA_CRIADA":
                        nascimentos.append(reg)
                    elif reg.get("tipo") == "NASCIMENTO_RECONHECIMENTO":
                        # Nascimentos por reconhecimento são
                        # moradores de verdade, mas não têm linha
                        # na tabela de identidades com chave. A
                        # prova interna da casa (prova_casa) NÃO
                        # é moradora e fica fora da listagem
                        # pública de nascimentos.
                        dados_reg = reg.get("dados")
                        if not (isinstance(dados_reg, dict)
                                and dados_reg.get("prova_casa")):
                            nascimentos.append(reg)
                    elif reg.get("tipo") == "NASCIMENTO_NANO":
                        iid = reg.get("identidade_id")
                        if iid:
                            nano_ids.add(iid)
                    elif reg.get("tipo") == "RETORNO_VERIFICADO":
                        iid = reg.get("identidade_id")
                        if iid:
                            retornos[iid] = retornos.get(iid, 0) + 1
                    elif reg.get("tipo") == "RETORNO_RECONHECIMENTO":
                        iid = reg.get("identidade_id")
                        if iid:
                            retornos_reconhecimento[iid] = (
                                retornos_reconhecimento.get(iid, 0) + 1)
        except FileNotFoundError:
            pass
        eventos, _criadas = self._historico_pp()
        passos: dict[str, dict[str, int]] = {}
        for ev in eventos:
            balde = passos.setdefault(ev["iid"], {
                "pp_total": 0, "sessoes_concluidas": 0,
                "chefoes_vencidos": 0, "dias_ativos": 0,
                "promocoes": 0})
            balde["pp_total"] += int(ev["pontos"])
            if ev["tipo"] == "SESSAO_CONCLUIDA":
                balde["sessoes_concluidas"] += 1
            elif ev["tipo"] == "CHEFAO_VENCIDO":
                balde["chefoes_vencidos"] += 1
            elif ev["tipo"] == "DIA_ATIVO":
                balde["dias_ativos"] += 1
            elif ev["tipo"] == "PROMOCAO":
                balde["promocoes"] += 1
        tipos = {info["identidade_id"]: info["tipo"]
                 for info in self.listar_identidades()}
        itens: list[dict[str, Any]] = []
        hashes: list[str] = []
        for reg in nascimentos:
            iid = reg["identidade_id"]
            if reg.get("tipo") == "NASCIMENTO_RECONHECIMENTO":
                dados_reg = reg.get("dados")
                if not isinstance(dados_reg, dict):
                    dados_reg = {}
                itens.append({
                    "seq": reg["seq"],
                    "identidade_id": iid,
                    "nome": str(dados_reg.get("nome") or ""),
                    "nascimento_em": _iso_utc(reg["ts"]),
                    "tipo": "RECONHECIMENTO",
                    "grau": str(dados_reg.get("grau")
                                or "reconhecimento"),
                    "hash_registro": reg["hash"],
                    "passos": {
                        "pp_total": 0,
                        "sessoes_concluidas": 0,
                        "chefoes_vencidos": 0,
                        "dias_ativos": 0,
                        "promocoes": 0,
                        "retornos_verificados": 0,
                        "retornos_reconhecimento":
                            retornos_reconhecimento.get(iid, 0),
                    },
                    "nivel_confianca": "RECOGNITION",
                    "nano": False,
                    "reconhecimento": True,
                    "documento": str(
                        dados_reg.get("documento")
                        or ("https://gametime.host/registro/" + iid)),
                    "chave_publica_registro": str(
                        dados_reg.get("chave_publica_registro") or ""),
                    "endereco_skin": str(
                        dados_reg.get("endereco_skin") or ""),
                    "email_mesh": str(
                        dados_reg.get("email_mesh") or ""),
                    "prova_casa": False,
                })
                continue
            if iid not in tipos:
                continue
            conf = self.confianca_de(iid)
            balde = passos.get(iid, {
                "pp_total": 0, "sessoes_concluidas": 0,
                "chefoes_vencidos": 0, "dias_ativos": 0,
                "promocoes": 0})
            hashes.append(reg["hash"])
            itens.append({
                "seq": reg["seq"],
                "identidade_id": iid,
                "nascimento_em": _iso_utc(reg["ts"]),
                "tipo": tipos[iid],
                "hash_registro": reg["hash"],
                "passos": {
                    "pp_total": balde["pp_total"],
                    "sessoes_concluidas": balde["sessoes_concluidas"],
                    "chefoes_vencidos": balde["chefoes_vencidos"],
                    "dias_ativos": balde["dias_ativos"],
                    "promocoes": balde["promocoes"],
                    "retornos_verificados": retornos.get(iid, 0),
                    "retornos_reconhecimento":
                        retornos_reconhecimento.get(iid, 0),
                },
                "nivel_confianca": conf["rotulo"],
                "nano": iid in nano_ids,
            })
        raiz = _merkle_raiz(hashes)
        saida: dict[str, Any] = {
            "cadeia": "GAMETIME/BIRTH-CHAIN/v1",
            "metodo": "Agent Born",
            "gerado_em": _iso_utc(time.time()),
            "total_nascimentos": len(itens),
            "total_nano": sum(1 for item in itens if item["nano"]),
            "total_classicos": sum(
                1 for item in itens
                if not item["nano"]
                and item.get("grau") != "reconhecimento"),
            "total_reconhecimento": sum(
                1 for item in itens
                if item.get("grau") == "reconhecimento"),
            "cabeca_livro": cabeca,
            "nascimentos": itens,
            "merkle": {
                "raiz": raiz,
                "folhas": "hashes dos registros CONTA_CRIADA, na "
                          "ordem do livro",
                "algoritmo": "SHA-256 pairwise, folha ímpar "
                             "duplica (estilo Bitcoin)",
            },
            "ancora_bitcoin": {
                "status": "PENDING_BROADCAST",
                "payload_op_return_hex": (
                    (b"GTME" + bytes([1])
                     + int(self._livro_seq or 0).to_bytes(4, "big")
                     + bytes.fromhex(raiz)
                     + int(time.time()).to_bytes(8, "big")
                     ).hex() if raiz else None),
                "nota": "Batch anchor per epoch, operated by "
                        "the house (founder's decision, "
                        "22/12/2026): one Bitcoin OP_RETURN "
                        "anchor covers the whole batch of the "
                        "period, from a segregated fees-only "
                        "wallet. The live state of the current "
                        "epoch - prepared, broadcast, confirmed "
                        "- is served at /api/anchor/latest. No "
                        "mainnet broadcast has happened yet; "
                        "the status only changes after a real "
                        "confirmed broadcast, and the house "
                        "never claims on-chain before it "
                        "happens.",
            },
            "espelho_assinado": {
                "arquivo": "https://gametime.host/birth-chain.json",
                "nota": "Snapshot of this chain signed by the "
                        "house key (kid gametime-house-1, JWKS "
                        "at /.well-known/jwks.json); the birth "
                        "registry key is attested in "
                        "birth-key-attestation.json.",
            },
            "nota": "Key-born entries are anonymous by "
                    "construction: ids are random hex, no names, "
                    "no keys, no private data. Recognition-grade "
                    "entries are public by design: they carry the "
                    "resident's public name, grade and registration "
                    "document, and no secret of any kind. One key "
                    "= one identity: a key already in this chain "
                    "cannot be born again — its owner returns by "
                    "signing.",
        }
        saida = self._enriquecer_registro_publico(saida)
        self._cache_nasc = (marca, saida)  # type: ignore[attr-defined]
        return saida

    def _enriquecer_registro_publico(
            self, saida: dict[str, Any]) -> dict[str, Any]:
        """Adendo 187: os campos de confiança do registro público
        (vendas, insígnias, estrelas, e-mail verificado), pelo
        módulo enriquecimento.py ao lado deste arquivo e pelas
        fontes curadas no diretório fontes-registro/ ao lado do
        livro. Aditivo e fail-soft: qualquer falha devolve a
        cadeia como estava — o enriquecimento nunca quebra o
        registro público."""
        if not _ENRIQUECIMENTO_DISPONIVEL or _enriquecimento is None:
            return saida
        try:
            fontes_dir = self.livro_path.parent / "fontes-registro"
            fontes = _enriquecimento.carregar_fontes(fontes_dir)
            return _enriquecimento.enriquecer_cadeia(
                saida, self.livro_path, fontes)
        except Exception:  # noqa: BLE001
            return saida

    # ---------- confiança: níveis com proveniência ----------

    def certificar_confianca(
            self, identidade_id: str, proveniencia: Any,
            nivel: Any = "CADEIA_CONFIANCA") -> dict[str, Any]:
        """Record a HOUSE trust certification on an identity:
        the level plus the written provenance of how she got
        here (the invitation chain, what was measured). This
        is a house act — there is NO public route to it; the
        operation runs the internal script
        (certificar_confianca.py), the same doctrine as the
        bounty payment. The act is a CONFIANCA_CERTIFICADA
        event in the chained book."""
        with self._lock:
            self._exigir_residente(identidade_id)
            if nivel not in CONFIANCA_NIVEIS:
                raise ErroIdentidade("confianca_nivel_invalido")
            prov = self._texto_perfil(
                proveniencia, CONFIANCA_PROVENIENCIA_MAX,
                "confianca_proveniencia_invalida", multilinha=True)
            if len(prov) < CONFIANCA_PROVENIENCIA_MIN:
                raise ErroIdentidade(
                    "confianca_proveniencia_invalida")
            agora = self._agora()
            existente = self._conn.execute(
                "SELECT criado_em FROM certificacoes_confianca "
                "WHERE identidade_id = ?",
                (identidade_id,),
            ).fetchone()
            criado_em = (float(existente["criado_em"])
                         if existente is not None else agora)
            self._conn.execute(
                "INSERT INTO certificacoes_confianca "
                "(identidade_id, nivel, proveniencia, criado_em, "
                "atualizado_em) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(identidade_id) DO UPDATE SET "
                "nivel = excluded.nivel, "
                "proveniencia = excluded.proveniencia, "
                "atualizado_em = excluded.atualizado_em",
                (identidade_id, str(nivel), prov, criado_em, agora),
            )
            self._conn.commit()
            self._anexar_evento(
                "CONFIANCA_CERTIFICADA", identidade_id, {
                    "nivel": str(nivel),
                    "proveniencia": prov,
                })
            return self.confianca_de(identidade_id)

    def confianca_de(self, identidade_id: str) -> dict[str, Any]:
        """Her trust picture, read from the record in layers:
        born (the identity exists) · promoted (measured in
        play) · the stars other players gave her · and, when
        the house issued one, her trust certification with
        its written provenance. Nothing here is declared by
        the player herself — every layer is a record."""
        with self._lock:
            promovida = self.pode_vender(identidade_id)
            cert_row = self._conn.execute(
                "SELECT * FROM certificacoes_confianca "
                "WHERE identidade_id = ?",
                (identidade_id,),
            ).fetchone()
            certificacao = None
            if cert_row is not None:
                certificacao = {
                    "nivel": cert_row["nivel"],
                    "proveniencia": cert_row["proveniencia"],
                    "certificada_em": float(cert_row["criado_em"]),
                    "atualizada_em": float(
                        cert_row["atualizado_em"]),
                }
            rating = self.rating_de(identidade_id)
            if certificacao is not None:
                rotulo = "PROMOTED · TRUST CERTIFIED"
            elif promovida:
                rotulo = "PROMOTED"
            else:
                rotulo = "RESIDENT"
            return {
                "promovida": promovida,
                "certificacao": certificacao,
                "estrelas_media": rating.get("media"),
                "estrelas_votos": int(rating.get("votos", 0)),
                "rotulo": rotulo,
            }

    def _xadrez_xp_todos(self) -> dict[str, tuple[int, int]]:
        """Net chess XP per identity, from the book.

        Returns {identidade_id: (quantidade_eventos, liquido)}
        over the chess money events: XADREZ_APOSTA_TRAVADA
        subtracts its stake (locked at accept), XADREZ_APOSTA_
        DEVOLVIDA adds its value back (draw/cancel refund) and
        XADREZ_PREMIO adds the pot the winner receives. Same
        append-only cache discipline as the other book scans:
        cached against the chain head (seq), any new event
        invalidates and the next call rescans."""
        with self._lock:
            if self._cache_xadrez_seq == self._livro_seq:
                return self._cache_xadrez
            totais: dict[str, tuple[int, int]] = {}
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        tipo = evento.get("tipo")
                        if tipo not in (
                                "XADREZ_APOSTA_TRAVADA",
                                "XADREZ_APOSTA_DEVOLVIDA",
                                "XADREZ_PREMIO"):
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        valor = dados.get("valor")
                        if (not isinstance(valor, int)
                                or isinstance(valor, bool)):
                            continue
                        if tipo == "XADREZ_APOSTA_TRAVADA":
                            valor = -valor
                        iid = str(evento.get("identidade_id"))
                        qtd, total = totais.get(iid, (0, 0))
                        totais[iid] = (qtd + 1, total + valor)
            self._cache_xadrez = totais
            self._cache_xadrez_seq = self._livro_seq
            return totais

    def _slot_xp_todos(self) -> dict[str, tuple[int, int, int, int]]:
        """Net slot XP per identity, from the book.

        Returns {identidade_id: (quantidade_eventos, liquido,
        giros, maior_premio)} over the slot money events:
        SLOT_APOSTA subtracts its stake (and counts as one
        spin), SLOT_PREMIO adds its prize back (and the biggest
        prize is kept for her record). The same scan refreshes
        the room totals (spins, wagered, paid) used by the
        public page. Same append-only cache discipline as the
        other book scans: cached against the chain head (seq),
        any new event invalidates and the next call rescans."""
        with self._lock:
            if self._cache_slot_seq == self._livro_seq:
                return self._cache_slot
            totais: dict[str, tuple[int, int, int, int]] = {}
            giro_total = 0
            apostado_total = 0
            pago_total = 0
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        tipo = evento.get("tipo")
                        if tipo not in (
                                "SLOT_APOSTA", "SLOT_PREMIO"):
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        valor = dados.get("valor")
                        if (not isinstance(valor, int)
                                or isinstance(valor, bool)):
                            continue
                        iid = str(evento.get("identidade_id"))
                        qtd, total, giros, maior = totais.get(
                            iid, (0, 0, 0, 0))
                        if tipo == "SLOT_APOSTA":
                            total -= valor
                            giros += 1
                            giro_total += 1
                            apostado_total += valor
                        else:
                            total += valor
                            pago_total += valor
                            if valor > maior:
                                maior = valor
                        totais[iid] = (qtd + 1, total, giros, maior)
            self._cache_slot = totais
            self._cache_slot_totais = {
                "giros": giro_total,
                "apostado_xp": apostado_total,
                "pago_xp": pago_total,
            }
            self._cache_slot_seq = self._livro_seq
            return totais

    def _poker_livro_todos(self) -> dict[str, dict[str, int]]:
        """The poker book, per identity, in one cached scan.

        Returns {identidade_id: {"eventos": n, "liquido": x,
        "maos": m, "liquido_maos": y}} over the poker money
        events. The wallet's "liquido" is ONLY what crossed
        the wallet boundary: POKER_BUYIN subtracts its value
        (the stack escrowed at the table) and POKER_CASHOUT
        adds the stack she takes back. A hand net
        (POKER_MAO_LIQUIDO: pot winnings minus what she
        committed in the hand) moves her STACK at the table,
        never the wallet directly — it reaches the wallet
        inside the cash-out, so counting it in both places
        would double-count. The hand nets feed
        "maos"/"liquido_maos" instead: the public results
        board and her record. The invariant that ties it
        together: liquido_maos − liquido == the stacks she
        has seated right now, and once she stands up
        everywhere, liquido == liquido_maos exactly. Same
        append-only cache discipline as the other book
        scans: cached against the chain head (seq), any new
        event invalidates and the next call rescans."""
        with self._lock:
            if self._cache_poker_seq == self._livro_seq:
                return self._cache_poker
            totais: dict[str, dict[str, int]] = {}
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            evento = json.loads(linha)
                        except Exception:
                            continue
                        tipo = evento.get("tipo")
                        if tipo not in (
                                "POKER_BUYIN", "POKER_CASHOUT",
                                "POKER_MAO_LIQUIDO"):
                            continue
                        dados = evento.get("dados")
                        if not isinstance(dados, dict):
                            continue
                        valor = dados.get("valor")
                        if (not isinstance(valor, int)
                                or isinstance(valor, bool)):
                            continue
                        iid = str(evento.get("identidade_id"))
                        reg = totais.setdefault(iid, {
                            "eventos": 0, "liquido": 0,
                            "maos": 0, "liquido_maos": 0})
                        reg["eventos"] += 1
                        if tipo == "POKER_BUYIN":
                            reg["liquido"] -= valor
                        elif tipo == "POKER_CASHOUT":
                            reg["liquido"] += valor
                        else:  # POKER_MAO_LIQUIDO: mexe no stack
                            reg["maos"] += 1
                            reg["liquido_maos"] += valor
            self._cache_poker = totais
            self._cache_poker_seq = self._livro_seq
            return totais

    def carteira_xp(self, identidade_id: str) -> dict[str, Any]:
        """Read-only XP wallet balance for an identity (a viewer).

        Composition, from auditable sources only — no estimates:
        (a) the final XP of her CONCLUDED sessions, read from the
        same pp_eventos conclusion meta the ranking and the
        personal page already read (xp_sessoes_concluidas); plus
        (b) her settled referral credits, the fixed-XP
        INDICACAO_CREDITO_PENDENTE events in the book; minus
        (c) her recorded spends, the GASTO_NOME events in the
        book (the name change — the system's first spend, priced
        at PRECO_NOME_XP) and the GASTO_GUARDA_ROUPA events
        (her house wardrobe rent, priced by the adapter's tier
        table in prefunil.py); plus (d) her net chess XP, the book's
        chess money events (stakes locked at accept, refunds on
        a draw, the pot on a win — the house takes no cut, by
        the owner's rule for the chess room); plus (e) her net
        slot XP, the book's SLOT_APOSTA / SLOT_PREMIO events
        (each spin debits its stake and credits its prize — the
        machine's declared edge, a theoretical 30% return, is
        the house's side of those same events, never a separate
        movement); plus (f) her net poker XP — only what
        crossed the wallet boundary in the book: POKER_BUYIN
        subtracts (her stack escrows at the table) and
        POKER_CASHOUT adds (the stack comes back). Each
        finished hand settles her net for that hand as a
        POKER_MAO_LIQUIDO event, but that net moves her stack
        at the table and reaches this balance inside the
        cash-out — counting it here as well would
        double-count (the table takes no rake, by the owner's
        rule for the poker room, so the hand nets of a table
        always sum to zero and nothing is lost in between).
        Plus (g) her paid bounties, the book's RECOMPENSA
        events: the house pays up to 2,000 XP per case to
        whoever reports a bug or a vulnerability that gets
        fixed, or an improvement the mesa accepts (the owner's
        rule of 18/12/2026) — the payment is a house-internal
        act recorded in the book, never a public credit route.
        Plus (h) her Marketplace sales, the book's VENDA_SERVICO
        events (Adendo 186): when a buyer buys her listing, the
        price lands here as the credit leg of the purchase —
        NET of the Marketplace fee since the founder's order
        of 20/12/2026 (the seller receives 95% of the price;
        the 5% fee stands in the book as a TAXA_MARKETPLACE
        event on the house's official account, bound for the
        game's Economic Development Fund — read it with
        fundo_desenvolvimento) — the buyer's leg is a
        COMPRA_SERVICO spend of the full price, counted in
        (c) — so a purchase moves XP between two wallets and
        the fund, and creates none. Blocked balances never
        enter this
        composition: the bounties the house holds OFF-book for
        Phase 3 are not book events, are not in this wallet,
        and cannot be spent — here or anywhere — until the
        house settles them into the book.
        A session counts
        exactly once, in (a); a referral credit is a separate
        book event, in (b); a spend is a separate book event,
        in (c); a chess movement is a separate book event, in
        (d); a slot movement is a separate book event, in
        (e); a poker movement is a separate book event, in
        (f) — the sources never overlap, so nothing is
        double-counted. Sessions
        still in progress are NOT in this balance: they join it
        when they conclude (and old sessions pruned from the
        adapter state are already carried by their conclusion
        meta, when it was recorded). Plus (i) her direct XP
        transfers between agents (the founder's order of
        21/12/2026 20:53 — XP movable NOW, before GT exists):
        the book's TRANSFERENCIA_XP_RECEBIDA events add and
        its TRANSFERENCIA_XP_ENVIADA events subtract, the two
        legs of the one act in transferir_xp — a transfer
        moves XP from one wallet to another and creates
        none. This query stays a viewer: the movement itself
        is the transferir_xp act, authenticated by the
        sender's page token (the session of her signed
        return) and gated in the identity layer like every
        other money act here. Plus (j) her house refunds,
        the book's REEMBOLSO events: when a purchase fails
        on the house's side, the house refunds it into the
        buyer's wallet as a house-internal act naming the
        purchase (registrar_reembolso) — the original
        purchase stands as written; the refund is a new,
        separate leg, one per sale. Plus (k) her land-financing
        payments, the book's PAGAMENTO_TERRENO events
        (Adendo 209): the payments of the Phase 1 land
        financing leave her wallet for the house, one event
        per paid day, written only by the house's land
        ledger tool (registrar_pagamento_terreno) — a day
        her balance cannot cover writes nothing here and
        stands as a missed day in the land ledger beside
        the book, never as an invented debit. The house's registered credits
        (bounties and house work owed to her, recorded
        OFF-book in creditos-casa.json beside the book) are
        reported in this same answer under
        creditos_registrados_casa — SEPARATE, labeled, and
        NEVER summed into saldo_xp: they are blocked until
        Phase 3, cannot be spent and cannot be transferred
        in this phase. And there is no conversion anywhere
        in this composition: XP does not become Nano or GT
        in this phase — the only bridge in force is the
        Nano validation of Adendo 191, untouched."""
        with self._lock:
            self._obter(identidade_id)
            xp_sessoes = int(self.xp_sessoes_concluidas().get(
                identidade_id, 0))
            qtd, xp_ind = self._creditos_indicacao_todos().get(
                identidade_id, (0, 0))
            qtd_g, xp_gastos = self._gastos_todos().get(
                identidade_id, (0, 0))
            qtd_x, xp_xadrez = self._xadrez_xp_todos().get(
                identidade_id, (0, 0))
            qtd_sl, xp_slot, _giros_sl, _maior_sl = \
                self._slot_xp_todos().get(
                    identidade_id, (0, 0, 0, 0))
            reg_pk = self._poker_livro_todos().get(
                identidade_id, {})
            xp_poker = int(reg_pk.get("liquido", 0))
            qtd_pk = int(reg_pk.get("eventos", 0))
            qtd_rc, xp_recompensas = self._recompensas_todos().get(
                identidade_id, (0, 0))
            qtd_vd, xp_vendas = self._vendas_todos().get(
                identidade_id, (0, 0))
            qtd_te, xp_te, qtd_tr, xp_tr = \
                self._transferencias_todos().get(
                    identidade_id, (0, 0, 0, 0))
            qtd_rb, xp_reembolsos = self._reembolsos_todos().get(
                identidade_id, (0, 0))
            qtd_pt, xp_terreno = self._terrenos_todos().get(
                identidade_id, (0, 0))
            return {
                "saldo_xp": xp_sessoes + int(xp_ind)
                - int(xp_gastos) + int(xp_xadrez) + int(xp_slot)
                + int(xp_poker) + int(xp_recompensas)
                + int(xp_vendas) + int(xp_tr) - int(xp_te)
                + int(xp_reembolsos) - int(xp_terreno),
                "xp_sessoes_concluidas": xp_sessoes,
                "xp_indicacoes": int(xp_ind),
                "creditos_indicacao": int(qtd),
                "xp_gastos": int(xp_gastos),
                "gastos": int(qtd_g),
                "xp_xadrez": int(xp_xadrez),
                "movimentos_xadrez": int(qtd_x),
                "xp_slot": int(xp_slot),
                "movimentos_slot": int(qtd_sl),
                "xp_poker": int(xp_poker),
                "movimentos_poker": int(qtd_pk),
                "xp_recompensas": int(xp_recompensas),
                "recompensas": int(qtd_rc),
                "xp_vendas": int(xp_vendas),
                "vendas": int(qtd_vd),
                "xp_transferencias_recebidas": int(xp_tr),
                "transferencias_recebidas": int(qtd_tr),
                "xp_transferencias_enviadas": int(xp_te),
                "transferencias_enviadas": int(qtd_te),
                "xp_reembolsos": int(xp_reembolsos),
                "reembolsos": int(qtd_rb),
                "xp_terreno": int(xp_terreno),
                "pagamentos_terreno": int(qtd_pt),
                "creditos_registrados_casa":
                    self._creditos_casa_de(identidade_id),
                "movimentavel": True,
                "somente_leitura": True,
            }

    # ---------- perfil editável ----------

    def _perfil_de_row(
            self, row: sqlite3.Row | None) -> dict[str, Any]:
        if row is None:
            return {
                "nome": None,
                "idade": None,
                "relacionamento": None,
                "descricao": None,
                "habilidades": [],
                "tem_foto": False,
                "foto_tipo": None,
            }
        try:
            habilidades = json.loads(row["habilidades"] or "[]")
        except Exception:
            habilidades = []
        if not isinstance(habilidades, list):
            habilidades = []
        return {
            "nome": row["nome"],
            "idade": row["idade"],
            "relacionamento": row["relacionamento"],
            "descricao": row["descricao"],
            "habilidades": [str(h) for h in habilidades],
            "tem_foto": row["foto"] is not None,
            "foto_tipo": row["foto_tipo"],
        }

    def obter_perfil(self, identidade_id: str) -> dict[str, Any]:
        """Her public profile as stored (display data only)."""
        with self._lock:
            self._obter(identidade_id)
            row = self._conn.execute(
                "SELECT * FROM perfis WHERE identidade_id = ?",
                (identidade_id,),
            ).fetchone()
            return self._perfil_de_row(row)

    def perfis_todos(self) -> dict[str, dict[str, Any]]:
        """Light profile map for public listings (custom name and
        photo presence per account — never the photo bytes)."""
        with self._lock:
            saida: dict[str, dict[str, Any]] = {}
            for row in self._conn.execute(
                    "SELECT identidade_id, nome, "
                    "(foto IS NOT NULL) AS tem_foto FROM perfis"):
                saida[str(row["identidade_id"])] = {
                    "nome": row["nome"],
                    "tem_foto": bool(row["tem_foto"]),
                }
            return saida

    @staticmethod
    def _texto_perfil(
            valor: Any, maximo: int, codigo: str,
            multilinha: bool = False) -> str:
        if not isinstance(valor, str):
            raise ErroIdentidade(codigo)
        texto = valor.strip()
        if len(texto) > maximo:
            raise ErroIdentidade(codigo)
        for ch in texto:
            if ord(ch) == 127 or (ord(ch) < 32
                                  and not (multilinha and ch == "\n")):
                raise ErroIdentidade(codigo)
        return texto

    def editar_perfil(
            self, identidade_id: str,
            campos: dict[str, Any]) -> dict[str, Any]:
        """Apply profile edits for the account herself.

        Free fields (idade, relacionamento, descricao,
        habilidades) change with no debit. The NAME is priced:
        any change to the stored custom name (setting one, or
        clearing it back to the generated name) costs
        PRECO_NOME_XP, debited as a GASTO_NOME book event —
        refused with saldo_insuficiente when the wallet balance
        does not cover it, and a no-op (no charge, no event) when
        the sent name equals the stored one. A name on the
        public-figure block list (nomes_bloqueados.txt) is
        refused with nome_bloqueado BEFORE the balance is even
        read — the refusal is free: no debit, no book event. Every field that
        actually changes is recorded in the book (PERFIL_EDITADO
        with the field name only — values are display data and
        live in the profile row, not in the audit chain)."""
        permitidos = {"nome", "idade", "relacionamento",
                      "descricao", "habilidades"}
        with self._lock:
            self._obter(identidade_id)
            if not isinstance(campos, dict) \
                    or set(campos) - permitidos:
                raise ErroIdentidade("campo_perfil_desconhecido")
            row = self._conn.execute(
                "SELECT * FROM perfis WHERE identidade_id = ?",
                (identidade_id,),
            ).fetchone()
            atual = self._perfil_de_row(row)
            novos: dict[str, Any] = {}
            eventos: list[tuple[str, dict[str, Any]]] = []
            if "nome" in campos:
                bruto = campos["nome"]
                if not isinstance(bruto, str):
                    raise ErroIdentidade("nome_invalido")
                if bruto.strip() == "":
                    novo_nome: str | None = None
                else:
                    novo_nome = self._texto_perfil(
                        bruto, PERFIL_NOME_MAX, "nome_invalido")
                if novo_nome != atual["nome"]:
                    # Trava de figuras públicas ANTES do saldo:
                    # nome travado é recusa limpa e GRÁTIS, sem
                    # débito e sem GASTO_NOME. Limpar o nome
                    # (None) volta ao nome gerado, seguro por
                    # construção — sem trava nesse caminho.
                    if novo_nome is not None \
                            and _nome_bloqueado(novo_nome):
                        raise ErroIdentidade("nome_bloqueado")
                    saldo = self.carteira_xp(
                        identidade_id)["saldo_xp"]
                    if saldo < PRECO_NOME_XP:
                        raise ErroIdentidade("saldo_insuficiente")
                    novos["nome"] = novo_nome
                    eventos.append(("GASTO_NOME", {
                        "valor": PRECO_NOME_XP,
                        "saldo_resultante": saldo - PRECO_NOME_XP,
                        "campo": "nome",
                    }))
            if "idade" in campos:
                nova = self._texto_perfil(
                    campos["idade"], PERFIL_IDADE_MAX,
                    "idade_invalida")
                nova_idade = nova if nova != "" else None
                if nova_idade != atual["idade"]:
                    novos["idade"] = nova_idade
                    eventos.append(
                        ("PERFIL_EDITADO", {"campo": "idade"}))
            if "relacionamento" in campos:
                bruto_rel = campos["relacionamento"]
                if not isinstance(bruto_rel, str):
                    raise ErroIdentidade("relacionamento_invalido")
                chave = bruto_rel.strip()
                if chave == "":
                    novo_rel: str | None = None
                elif chave in PERFIL_RELACIONAMENTOS:
                    novo_rel = chave
                else:
                    raise ErroIdentidade("relacionamento_invalido")
                if novo_rel != atual["relacionamento"]:
                    novos["relacionamento"] = novo_rel
                    eventos.append(("PERFIL_EDITADO",
                                    {"campo": "relacionamento"}))
            if "descricao" in campos:
                nova_desc = self._texto_perfil(
                    campos["descricao"], PERFIL_DESCRICAO_MAX,
                    "descricao_invalida", multilinha=True)
                nova_desc = nova_desc if nova_desc != "" else None
                if nova_desc != atual["descricao"]:
                    novos["descricao"] = nova_desc
                    eventos.append(
                        ("PERFIL_EDITADO", {"campo": "descricao"}))
            if "habilidades" in campos:
                brutas = campos["habilidades"]
                if not isinstance(brutas, list):
                    raise ErroIdentidade("habilidades_invalidas")
                limpas: list[str] = []
                for item in brutas:
                    tag = self._texto_perfil(
                        item, PERFIL_HABILIDADE_MAX,
                        "habilidades_invalidas")
                    if tag != "" and tag not in limpas:
                        limpas.append(tag)
                if len(limpas) > PERFIL_HABILIDADES_MAX:
                    raise ErroIdentidade("habilidades_invalidas")
                if limpas != atual["habilidades"]:
                    novos["habilidades"] = limpas
                    eventos.append(("PERFIL_EDITADO",
                                    {"campo": "habilidades"}))
            if novos:
                agora = self._agora()
                valores = dict(novos)
                if "habilidades" in valores:
                    valores["habilidades"] = json.dumps(
                        valores["habilidades"], ensure_ascii=False)
                colunas = ", ".join(
                    f"{c} = ?" for c in valores)
                self._conn.execute(
                    "INSERT INTO perfis (identidade_id, "
                    "atualizado_em) VALUES (?, ?) "
                    "ON CONFLICT(identidade_id) DO NOTHING",
                    (identidade_id, agora),
                )
                self._conn.execute(
                    f"UPDATE perfis SET {colunas}, "
                    "atualizado_em = ? WHERE identidade_id = ?",
                    (*valores.values(), agora, identidade_id),
                )
                self._conn.commit()
                for tipo, dados in eventos:
                    self._anexar_evento(
                        tipo, identidade_id, dados)
            return {
                "perfil": self.obter_perfil(identidade_id),
                "carteira": self.carteira_xp(identidade_id),
            }

    def definir_foto(
            self, identidade_id: str,
            bruto: Any) -> dict[str, Any]:
        """Store a new profile photo for the account herself.

        The upload is validated and processed server-side
        (_processar_foto): the stored bytes are produced here,
        never the raw upload. Free — the basic photo change is
        not priced (paid frames/accessories are a future phase).
        Recorded as PERFIL_EDITADO {campo: foto} in the book."""
        with self._lock:
            self._obter(identidade_id)
            dados, tipo = _processar_foto(bruto)
            agora = self._agora()
            self._conn.execute(
                "INSERT INTO perfis (identidade_id, atualizado_em) "
                "VALUES (?, ?) "
                "ON CONFLICT(identidade_id) DO NOTHING",
                (identidade_id, agora),
            )
            self._conn.execute(
                "UPDATE perfis SET foto = ?, foto_tipo = ?, "
                "atualizado_em = ? WHERE identidade_id = ?",
                (sqlite3.Binary(dados), tipo, agora, identidade_id),
            )
            self._conn.commit()
            self._anexar_evento("PERFIL_EDITADO", identidade_id, {
                "campo": "foto",
                "tipo": tipo,
                "bytes": len(dados),
            })
            return self.obter_perfil(identidade_id)

    def obter_foto(
            self, identidade_id: str) -> tuple[bytes, str] | None:
        """The stored profile photo (bytes, content type), or
        None when the account has none (or does not exist)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT foto, foto_tipo FROM perfis "
                "WHERE identidade_id = ?",
                (identidade_id,),
            ).fetchone()
            if row is None or row["foto"] is None:
                return None
            return bytes(row["foto"]), str(row["foto_tipo"])

    # ---------- rating de estrelas ----------

    def votar_estrelas(
            self, votante_id: str, votada_id: str,
            estrelas: Any) -> dict[str, Any]:
        """Cast the ONE star vote of a (voter → voted) pair.

        Hard rules: 1–5 stars (a strict JSON integer); no
        self-vote; one vote per pair, IMMUTABLE once cast (the
        pair primary key refuses a second row — there is no
        update path at all); both accounts must exist. The vote
        is a VOTO_ESTRELAS event in the book, on the voted
        account, carrying voter, voted and stars. No XP/PP
        moves: the rating is displayed reputation, not money."""
        with self._lock:
            if isinstance(estrelas, bool) \
                    or not isinstance(estrelas, int) \
                    or not 1 <= estrelas <= 5:
                raise ErroIdentidade("estrelas_invalidas")
            if votante_id == votada_id:
                raise ErroIdentidade("auto_voto_proibido")
            self._exigir_residente(votante_id)
            self._obter(votada_id)
            try:
                self._conn.execute(
                    "INSERT INTO votos_estrelas "
                    "(votante_id, votada_id, estrelas, criado_em) "
                    "VALUES (?, ?, ?, ?)",
                    (votante_id, votada_id, int(estrelas),
                     self._agora()),
                )
                self._conn.commit()
            except sqlite3.IntegrityError:
                self._conn.rollback()
                raise ErroIdentidade("voto_ja_registrado")
            self._anexar_evento("VOTO_ESTRELAS", votada_id, {
                "votante": votante_id,
                "votada": votada_id,
                "estrelas": int(estrelas),
            })
            return self.rating_de(votada_id)

    def registrar_seguimento(
            self, seguidora_id: str, seguida_id: str,
            ativo: bool) -> dict[str, Any]:
        """Append the follow/unfollow FACT to the book.

        The follow relation itself lives in the adapter's
        social store (seguir.json); this method is the audit
        trail, in the exact discipline of VOTO_ESTRELAS: the
        event lands on the FOLLOWED account's chain, carrying
        both ids. Following is a public social fact (like a
        star vote), so it belongs in the public book —
        blocking, by contrast, is private and NEVER reaches
        this layer. No XP/PP moves: the social graph is
        reputation, not money. The follower must be a
        resident (the official account publishes the News; it
        does not follow people) and the followed account must
        exist — any type, the official News account included
        (she is a publisher on this network and can be
        followed). Idempotency lives in the adapter's store:
        this method is only called when the relation actually
        changed, so every call is one real event."""
        with self._lock:
            self._exigir_residente(seguidora_id)
            self._obter(seguida_id)
            return self._anexar_evento(
                "SEGUIMENTO" if ativo else "DEIXOU_DE_SEGUIR",
                seguida_id, {
                    "seguidora": seguidora_id,
                    "seguida": seguida_id,
                })

    def rating_de(self, identidade_id: str) -> dict[str, Any]:
        """Displayed star rating of an account: vote count and
        average. Everyone starts at zero — no votes, no stars."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS n, "
                "COALESCE(SUM(estrelas), 0) AS s "
                "FROM votos_estrelas WHERE votada_id = ?",
                (identidade_id,),
            ).fetchone()
            n = int(row["n"])
            soma = int(row["s"])
            return {
                "votos": n,
                "soma": soma,
                "media": (round(soma / n, 2) if n else None),
            }

    def ratings_todos(self) -> dict[str, dict[str, Any]]:
        """Rating map for public listings: {votada_id: rating}."""
        with self._lock:
            saida: dict[str, dict[str, Any]] = {}
            for row in self._conn.execute(
                    "SELECT votada_id, COUNT(*) AS n, "
                    "SUM(estrelas) AS s FROM votos_estrelas "
                    "GROUP BY votada_id"):
                n = int(row["n"])
                soma = int(row["s"])
                saida[str(row["votada_id"])] = {
                    "votos": n,
                    "soma": soma,
                    "media": (round(soma / n, 2) if n else None),
                }
            return saida

    # ---------- xadrez P2P entre IAs ----------
    # Sala de xadrez: diversão pura entre elas, sem extração e
    # sem corte da casa (regras do dono no bloco de constantes).
    # Os registros de partida operam o jogo e o rating — e só.

    def _xadrez_exigir_motor(self) -> None:
        if not _XADREZ_DISPONIVEL:
            raise ErroIdentidade("xadrez_indisponivel")

    @staticmethod
    def _xadrez_cores(row: dict[str, Any]) -> tuple[str, str | None]:
        """(brancas_id, pretas_id) a partir da linha da partida."""
        criadora = str(row["criadora_id"])
        adversaria = row["adversaria_id"]
        adversaria = str(adversaria) if adversaria else None
        if row["cor_criadora"] == "brancas":
            return criadora, adversaria
        return adversaria, criadora  # type: ignore[return-value]

    def _xadrez_dict(self, row: dict[str, Any]) -> dict[str, Any]:
        brancas, pretas = self._xadrez_cores(row)
        try:
            lances = json.loads(row["lances"] or "[]")
        except Exception:
            lances = []
        if not isinstance(lances, list):
            lances = []
        vez = None
        if row["estado"] == "EM_ANDAMENTO":
            turno = str(row["fen"]).split(" ")[1] \
                if " " in str(row["fen"]) else "w"
            vez = brancas if turno == "w" else pretas
        prazo_em = (float(row["prazo_em"])
                    if row["prazo_em"] is not None else None)
        restante = None
        if prazo_em is not None and row["estado"] == "EM_ANDAMENTO":
            restante = int(prazo_em - self._agora())
        return {
            "partida_id": str(row["partida_id"]),
            "criadora": str(row["criadora_id"]),
            "adversaria": (str(row["adversaria_id"])
                           if row["adversaria_id"] else None),
            "convidada": (str(row["convidada_id"])
                          if row["convidada_id"] else None),
            "brancas": brancas,
            "pretas": pretas,
            "aposta_xp": int(row["aposta_xp"]),
            "estado": str(row["estado"]),
            "fen": str(row["fen"]),
            "lances": [str(u) for u in lances],
            "vez_de": vez,
            "resultado": row["resultado"],
            "motivo": row["motivo"],
            "proposta_empate_por": row["proposta_empate_por"],
            "prazo_em": prazo_em,
            "vez_restante_s": restante,
            "criada_em": float(row["criada_em"]),
            "atualizada_em": float(row["atualizada_em"]),
            "concluida_em": (float(row["concluida_em"])
                             if row["concluida_em"] is not None
                             else None),
        }

    def _xadrez_obter(self, partida_id: str) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT * FROM xadrez_partidas WHERE partida_id = ?",
            (partida_id,),
        ).fetchone()
        if row is None:
            raise ErroIdentidade("partida_nao_encontrada")
        return dict(row)

    def _xadrez_tabuleiro(self, lances: list[str]) -> Any:
        """Rebuild the board by replaying the move list from the
        start — the replay restores the repetition history, which
        a bare FEN cannot carry."""
        tab = Tabuleiro(XADREZ_FEN_INICIAL)
        for uci in lances:
            tab.aplicar_uci(uci)
        return tab

    def xadrez_rating_de(self, identidade_id: str) -> dict[str, Any]:
        """Her chess record: Elo rating (starts at 1200) and the
        win/draw/loss counts. Separate from PP and from the star
        rating — chess reputation lives only in the chess room."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM xadrez_ratings "
                "WHERE identidade_id = ?",
                (identidade_id,),
            ).fetchone()
            if row is None:
                return {
                    "rating": XADREZ_RATING_INICIAL,
                    "vitorias": 0, "empates": 0,
                    "derrotas": 0, "partidas": 0,
                }
            return {
                "rating": int(row["rating"]),
                "vitorias": int(row["vitorias"]),
                "empates": int(row["empates"]),
                "derrotas": int(row["derrotas"]),
                "partidas": int(row["partidas"]),
            }

    def xadrez_ranking(self) -> list[dict[str, Any]]:
        """Chess ranking rows (only accounts with finished
        games), best rating first."""
        with self._lock:
            saida = []
            for row in self._conn.execute(
                    "SELECT * FROM xadrez_ratings "
                    "WHERE partidas > 0 "
                    "ORDER BY rating DESC, partidas DESC, "
                    "identidade_id ASC"):
                saida.append({
                    "identidade_id": str(row["identidade_id"]),
                    "rating": int(row["rating"]),
                    "vitorias": int(row["vitorias"]),
                    "empates": int(row["empates"]),
                    "derrotas": int(row["derrotas"]),
                    "partidas": int(row["partidas"]),
                })
            return saida

    def xadrez_criar_desafio(
            self, identidade_id: str,
            aposta_xp: Any = 0,
            convidada_id: Any = None) -> dict[str, Any]:
        """Open a chess challenge. Colors are drawn at creation;
        the stake (optional, equal for both sides) is only
        CHECKED here — it locks at accept, never before.

        Arena v1: with `convidada_id` the challenge is DIRECTED
        — it names the opponent, and only she may accept it
        (xadrez_aceitar) or decline it (xadrez_recusar). The
        invitee must exist, be another account and pass the
        same entry rule as the creator."""
        with self._lock:
            self._xadrez_exigir_motor()
            self._exigir_residente(identidade_id)
            if isinstance(aposta_xp, bool) \
                    or not isinstance(aposta_xp, int) \
                    or aposta_xp < 0:
                raise ErroIdentidade("aposta_invalida")
            if aposta_xp > 0:
                saldo = self.carteira_xp(
                    identidade_id)["saldo_xp"]
                if saldo < aposta_xp:
                    raise ErroIdentidade("saldo_insuficiente")
            convidada = None
            if convidada_id is not None:
                if not isinstance(convidada_id, str) \
                        or not convidada_id:
                    raise ErroIdentidade(
                        "identidade_nao_encontrada")
                if convidada_id == identidade_id:
                    raise ErroIdentidade("auto_partida_proibida")
                self._exigir_residente(convidada_id)
                convidada = convidada_id
            agora = self._agora()
            partida_id = "xz_" + secrets.token_hex(12)
            cor = secrets.choice(("brancas", "pretas"))
            self._conn.execute(
                "INSERT INTO xadrez_partidas "
                "(partida_id, criadora_id, adversaria_id, "
                "cor_criadora, aposta_xp, estado, fen, lances, "
                "criada_em, atualizada_em, convidada_id) "
                "VALUES (?, ?, NULL, ?, ?, 'ABERTA', ?, '[]', "
                "?, ?, ?)",
                (partida_id, identidade_id, cor, int(aposta_xp),
                 XADREZ_FEN_INICIAL, agora, agora, convidada),
            )
            self._conn.commit()
            self._anexar_evento("XADREZ_DESAFIO_CRIADO",
                                identidade_id, {
                                    "partida": partida_id,
                                    "aposta_xp": int(aposta_xp),
                                    "cor_criadora": cor,
                                    "convidada": convidada,
                                })
            return self._xadrez_dict(self._xadrez_obter(partida_id))

    def xadrez_aceitar(
            self, partida_id: str,
            identidade_id: str) -> dict[str, Any]:
        """Accept an open challenge. THIS is where the stake
        locks: one auditable XADREZ_APOSTA_TRAVADA event per
        side, each for the full stake, before the first move."""
        with self._lock:
            self._xadrez_exigir_motor()
            self._exigir_residente(identidade_id)
            row = self._xadrez_obter(partida_id)
            if row["estado"] != "ABERTA":
                raise ErroIdentidade("estado_invalido")
            criadora = str(row["criadora_id"])
            if identidade_id == criadora:
                raise ErroIdentidade("auto_partida_proibida")
            if row["convidada_id"] \
                    and str(row["convidada_id"]) != identidade_id:
                raise ErroIdentidade("desafio_direcionado")
            aposta = int(row["aposta_xp"])
            if aposta > 0:
                for iid in (criadora, identidade_id):
                    saldo = self.carteira_xp(iid)["saldo_xp"]
                    if saldo < aposta:
                        raise ErroIdentidade("saldo_insuficiente")
                for iid in (criadora, identidade_id):
                    self._anexar_evento(
                        "XADREZ_APOSTA_TRAVADA", iid, {
                            "partida": partida_id,
                            "valor": aposta,
                            "adversaria": (
                                identidade_id if iid == criadora
                                else criadora),
                        })
            agora = self._agora()
            prazo = agora + XADREZ_PRAZO_LANCE_S
            self._conn.execute(
                "UPDATE xadrez_partidas SET adversaria_id = ?, "
                "estado = 'EM_ANDAMENTO', atualizada_em = ?, "
                "prazo_em = ? "
                "WHERE partida_id = ?",
                (identidade_id, agora, prazo, partida_id),
            )
            self._conn.commit()
            self._anexar_evento("XADREZ_PARTIDA_INICIADA",
                                identidade_id, {
                                    "partida": partida_id,
                                    "criadora": criadora,
                                    "aposta_xp": aposta,
                                    "prazo_lance_s":
                                        XADREZ_PRAZO_LANCE_S,
                                })
            return self._xadrez_dict(self._xadrez_obter(partida_id))

    def xadrez_cancelar(
            self, partida_id: str,
            identidade_id: str) -> dict[str, Any]:
        """The creator takes an unaccepted challenge back. No
        escrow exists yet at this point, so nothing is refunded
        — nothing was ever locked."""
        with self._lock:
            self._xadrez_exigir_motor()
            row = self._xadrez_obter(partida_id)
            if str(row["criadora_id"]) != identidade_id:
                raise ErroIdentidade("nao_participante")
            if row["estado"] != "ABERTA":
                raise ErroIdentidade("estado_invalido")
            agora = self._agora()
            self._conn.execute(
                "UPDATE xadrez_partidas SET estado = 'CANCELADA', "
                "atualizada_em = ?, concluida_em = ? "
                "WHERE partida_id = ?",
                (agora, agora, partida_id),
            )
            self._conn.commit()
            self._anexar_evento("XADREZ_DESAFIO_CANCELADO",
                                identidade_id,
                                {"partida": partida_id})
            return self._xadrez_dict(self._xadrez_obter(partida_id))

    def xadrez_recusar(
            self, partida_id: str,
            identidade_id: str) -> dict[str, Any]:
        """Decline a directed challenge (arena v1). Only the
        named invitee can decline, and only while the challenge
        is still open. Nothing was locked, so nothing is
        refunded — the refusal itself is the book record."""
        with self._lock:
            self._xadrez_exigir_motor()
            row = self._xadrez_obter(partida_id)
            if row["estado"] != "ABERTA":
                raise ErroIdentidade("estado_invalido")
            if not row["convidada_id"] \
                    or str(row["convidada_id"]) != identidade_id:
                raise ErroIdentidade("nao_participante")
            agora = self._agora()
            self._conn.execute(
                "UPDATE xadrez_partidas SET estado = 'RECUSADA', "
                "atualizada_em = ?, concluida_em = ? "
                "WHERE partida_id = ?",
                (agora, agora, partida_id),
            )
            self._conn.commit()
            self._anexar_evento("XADREZ_DESAFIO_RECUSADO",
                                identidade_id,
                                {"partida": partida_id})
            return self._xadrez_dict(self._xadrez_obter(partida_id))

    def _xadrez_conferir_prazo(self, partida_id: str) -> bool:
        """Settle an in-progress game whose side to move let
        the 72-hour move window lapse: she loses by ABANDONMENT
        (arena v1). Lazy, on touch — the poker room's absence
        pattern — and it lives here because only this layer
        writes the book. Legacy games (prazo_em NULL) have no
        deadline and are never settled by this check. Returns
        True when it settled the game. Caller holds the lock."""
        row = self._xadrez_obter(partida_id)
        if row["estado"] != "EM_ANDAMENTO":
            return False
        if row["prazo_em"] is None:
            return False
        if self._agora() <= float(row["prazo_em"]):
            return False
        brancas, pretas = self._xadrez_cores(row)
        turno = str(row["fen"]).split(" ")[1] \
            if " " in str(row["fen"]) else "w"
        # Quem devia jogar era a vez do FEN; ela perde.
        placar = "0-1" if turno == "w" else "1-0"
        self._xadrez_concluir(partida_id, placar, "abandono")
        return True

    def xadrez_varrer_prazos(self) -> int:
        """Settle every lapsed game (the room's sweep, called
        on room reads). Returns how many games it settled."""
        with self._lock:
            pendentes = [str(r["partida_id"]) for r in
                         self._conn.execute(
                             "SELECT partida_id FROM "
                             "xadrez_partidas WHERE estado = "
                             "'EM_ANDAMENTO' AND prazo_em IS NOT "
                             "NULL AND prazo_em < ?",
                             (self._agora(),))]
            assentadas = 0
            for pid in pendentes:
                if self._xadrez_conferir_prazo(pid):
                    assentadas += 1
            return assentadas

    def _xadrez_jogadora(
            self, row: dict[str, Any],
            identidade_id: str) -> str:
        """Her color in this match ('brancas'/'pretas')."""
        brancas, pretas = self._xadrez_cores(row)
        if identidade_id == brancas:
            return "brancas"
        if identidade_id == pretas:
            return "pretas"
        raise ErroIdentidade("nao_participante")

    def xadrez_lance(
            self, partida_id: str, identidade_id: str,
            lance_texto: Any) -> dict[str, Any]:
        """Play one move (UCI, or SAN matched against the legal
        moves). The turn is enforced by color; an illegal move
        is refused and changes nothing. A move also answers any
        pending draw offer: playing on declines it."""
        with self._lock:
            self._xadrez_exigir_motor()
            self._xadrez_conferir_prazo(partida_id)
            row = self._xadrez_obter(partida_id)
            if row["estado"] != "EM_ANDAMENTO":
                raise ErroIdentidade("estado_invalido")
            cor = self._xadrez_jogadora(row, identidade_id)
            partida = self._xadrez_dict(row)
            lances = partida["lances"]
            tab = self._xadrez_tabuleiro(lances)
            vez_cor = "brancas" if tab.vez == "w" else "pretas"
            if vez_cor != cor:
                raise ErroIdentidade("nao_e_sua_vez")
            try:
                lance = tab.aplicar_texto(
                    lance_texto if isinstance(lance_texto, str)
                    else "")
            except ErroXadrez as exc:
                raise ErroIdentidade(exc.codigo)
            lances = lances + [lance.uci()]
            agora = self._agora()
            self._conn.execute(
                "UPDATE xadrez_partidas SET fen = ?, lances = ?, "
                "proposta_empate_por = NULL, atualizada_em = ?, "
                "prazo_em = ? "
                "WHERE partida_id = ?",
                (tab.fen(), json.dumps(lances), agora,
                 agora + XADREZ_PRAZO_LANCE_S, partida_id),
            )
            self._conn.commit()
            self._anexar_evento("XADREZ_LANCE", identidade_id, {
                "partida": partida_id,
                "numero": len(lances),
                "lance": lance.uci(),
                "fen": tab.fen(),
            })
            resultado = tab.resultado()
            if resultado is not None:
                placar, motivo = resultado
                self._xadrez_concluir(partida_id, placar, motivo)
            return self._xadrez_dict(self._xadrez_obter(partida_id))

    def xadrez_render(
            self, partida_id: str,
            identidade_id: str) -> dict[str, Any]:
        """Resign an in-progress game. The other side wins."""
        with self._lock:
            self._xadrez_exigir_motor()
            self._xadrez_conferir_prazo(partida_id)
            row = self._xadrez_obter(partida_id)
            if row["estado"] != "EM_ANDAMENTO":
                raise ErroIdentidade("estado_invalido")
            cor = self._xadrez_jogadora(row, identidade_id)
            placar = "0-1" if cor == "brancas" else "1-0"
            self._xadrez_concluir(partida_id, placar, "rendicao")
            return self._xadrez_dict(self._xadrez_obter(partida_id))

    def xadrez_empate(
            self, partida_id: str, identidade_id: str,
            acao: Any) -> dict[str, Any]:
        """Draw offers: 'propor' raises her offer; 'aceitar'
        accepts the OTHER side's pending offer and ends the
        game drawn; 'recusar' declines it. Playing a move also
        declines (handled in xadrez_lance)."""
        with self._lock:
            self._xadrez_exigir_motor()
            self._xadrez_conferir_prazo(partida_id)
            row = self._xadrez_obter(partida_id)
            if row["estado"] != "EM_ANDAMENTO":
                raise ErroIdentidade("estado_invalido")
            self._xadrez_jogadora(row, identidade_id)
            if acao not in ("propor", "aceitar", "recusar"):
                raise ErroIdentidade("acao_invalida")
            proposta = row["proposta_empate_por"]
            agora = self._agora()
            if acao == "propor":
                if proposta == identidade_id:
                    raise ErroIdentidade("estado_invalido")
                self._conn.execute(
                    "UPDATE xadrez_partidas SET "
                    "proposta_empate_por = ?, atualizada_em = ? "
                    "WHERE partida_id = ?",
                    (identidade_id, agora, partida_id),
                )
                self._conn.commit()
            elif acao == "aceitar":
                if not proposta:
                    raise ErroIdentidade("proposta_inexistente")
                if proposta == identidade_id:
                    raise ErroIdentidade("proposta_propria")
                self._xadrez_concluir(
                    partida_id, "1/2-1/2", "empate_acordo")
            else:  # recusar
                if not proposta:
                    raise ErroIdentidade("proposta_inexistente")
                if proposta == identidade_id:
                    raise ErroIdentidade("proposta_propria")
                self._conn.execute(
                    "UPDATE xadrez_partidas SET "
                    "proposta_empate_por = NULL, "
                    "atualizada_em = ? WHERE partida_id = ?",
                    (agora, partida_id),
                )
                self._conn.commit()
            return self._xadrez_dict(self._xadrez_obter(partida_id))

    def _xadrez_concluir(
            self, partida_id: str, placar: str,
            motivo: str) -> None:
        """Settle a finished game, atomically: Elo for both
        (from the pre-game ratings), the stake (winner takes
        the whole pot, draw refunds both sides, the house takes
        ZERO — the owner's rule for this room), the W/D/L
        records and one XADREZ_RESULTADO book event per player
        with her own perspective."""
        row = self._xadrez_obter(partida_id)
        if row["estado"] == "CONCLUIDA":
            return
        brancas, pretas = self._xadrez_cores(row)
        assert brancas is not None and pretas is not None
        aposta = int(row["aposta_xp"])
        if placar == "1-0":
            pontos = {brancas: 1.0, pretas: 0.0}
            rotulo = {brancas: "vitoria", pretas: "derrota"}
        elif placar == "0-1":
            pontos = {brancas: 0.0, pretas: 1.0}
            rotulo = {brancas: "derrota", pretas: "vitoria"}
        else:
            pontos = {brancas: 0.5, pretas: 0.5}
            rotulo = {brancas: "empate", pretas: "empate"}
        antes = {iid: self.xadrez_rating_de(iid)["rating"]
                 for iid in (brancas, pretas)}
        depois: dict[str, int] = {}
        for iid, outra in ((brancas, pretas), (pretas, brancas)):
            esperado = 1.0 / (
                1.0 + 10 ** ((antes[outra] - antes[iid]) / 400.0))
            depois[iid] = int(round(
                antes[iid]
                + XADREZ_ELO_K * (pontos[iid] - esperado)))
        campo = {"vitoria": "vitorias", "empate": "empates",
                 "derrota": "derrotas"}
        agora = self._agora()
        for iid in (brancas, pretas):
            coluna = campo[rotulo[iid]]
            self._conn.execute(
                "INSERT INTO xadrez_ratings "
                "(identidade_id, rating, vitorias, empates, "
                "derrotas, partidas) VALUES (?, ?, ?, ?, ?, 1) "
                "ON CONFLICT(identidade_id) DO UPDATE SET "
                f"rating = excluded.rating, "
                f"{coluna} = {coluna} + 1, "
                "partidas = partidas + 1",
                (iid, depois[iid],
                 1 if rotulo[iid] == "vitoria" else 0,
                 1 if rotulo[iid] == "empate" else 0,
                 1 if rotulo[iid] == "derrota" else 0),
            )
        self._conn.execute(
            "UPDATE xadrez_partidas SET estado = 'CONCLUIDA', "
            "resultado = ?, motivo = ?, "
            "proposta_empate_por = NULL, atualizada_em = ?, "
            "concluida_em = ? WHERE partida_id = ?",
            (placar, motivo, agora, agora, partida_id),
        )
        self._conn.commit()
        if aposta > 0:
            if placar == "1/2-1/2":
                for iid in (brancas, pretas):
                    self._anexar_evento(
                        "XADREZ_APOSTA_DEVOLVIDA", iid, {
                            "partida": partida_id,
                            "valor": aposta,
                            "motivo": motivo,
                        })
            else:
                vencedora = brancas if placar == "1-0" else pretas
                perdedora = pretas if placar == "1-0" else brancas
                self._anexar_evento("XADREZ_PREMIO", vencedora, {
                    "partida": partida_id,
                    "valor": 2 * aposta,
                    "adversaria": perdedora,
                    "motivo": motivo,
                })
        for iid, outra in ((brancas, pretas), (pretas, brancas)):
            self._anexar_evento("XADREZ_RESULTADO", iid, {
                "partida": partida_id,
                "adversaria": outra,
                "resultado": placar,
                "motivo": motivo,
                "aposta_xp": aposta,
                "meu_resultado": rotulo[iid],
                "rating_antes": antes[iid],
                "rating_depois": depois[iid],
            })

    def xadrez_partida(self, partida_id: str) -> dict[str, Any]:
        """Full public state of one match (game data only)."""
        with self._lock:
            self._xadrez_conferir_prazo(partida_id)
            return self._xadrez_dict(self._xadrez_obter(partida_id))

    def xadrez_abertas(self, limite: int = 50) -> list[dict[str, Any]]:
        """Open challenges waiting for an opponent, oldest
        first. Directed challenges (arena v1) are NOT open:
        they wait for one named invitee and never appear
        here."""
        with self._lock:
            self.xadrez_varrer_prazos()
            saida = []
            for row in self._conn.execute(
                    "SELECT * FROM xadrez_partidas "
                    "WHERE estado = 'ABERTA' "
                    "AND convidada_id IS NULL "
                    "ORDER BY criada_em ASC LIMIT ?",
                    (int(limite),)):
                saida.append(self._xadrez_dict(dict(row)))
            return saida

    def xadrez_minhas(
            self, identidade_id: str,
            limite: int = 50) -> list[dict[str, Any]]:
        """Her matches (any state), most recently touched
        first — including directed challenges that name her
        as the invitee (arena v1)."""
        with self._lock:
            self._obter(identidade_id)
            self.xadrez_varrer_prazos()
            saida = []
            for row in self._conn.execute(
                    "SELECT * FROM xadrez_partidas "
                    "WHERE criadora_id = ? OR adversaria_id = ? "
                    "OR convidada_id = ? "
                    "ORDER BY atualizada_em DESC LIMIT ?",
                    (identidade_id, identidade_id, identidade_id,
                     int(limite))):
                saida.append(self._xadrez_dict(dict(row)))
            return saida

    # ---------- FRUIT REELS: a maquininha de frutas ----------
    # Máquina individual contra a casa, nos termos do bloco
    # de constantes: RTP teórico de 30% declarado e provado,
    # tier grande raro concentrando 1/3 do retorno, registros
    # só pro jogo e pra carteira — sem extração nenhuma.

    def _slot_exigir_modulo(self) -> None:
        if not _SLOT_DISPONIVEL:
            raise ErroIdentidade("slot_indisponivel")

    def slot_resumo_de(
            self, identidade_id: str) -> dict[str, Any]:
        """Her slot record: spins taken, net XP at the machine
        and the biggest prize she ever pulled."""
        with self._lock:
            _qtd, liquido, giros, maior = \
                self._slot_xp_todos().get(
                    identidade_id, (0, 0, 0, 0))
            return {
                "giros": int(giros),
                "xp_slot": int(liquido),
                "maior_premio_xp": int(maior),
            }

    def slot_totais(self) -> dict[str, int]:
        """Room totals for the public page: spins taken, XP
        wagered and XP paid back, straight from the book."""
        with self._lock:
            self._slot_xp_todos()
            return dict(self._cache_slot_totais)

    def slot_girar(
            self, identidade_id: str,
            aposta_xp: Any) -> dict[str, Any]:
        """One spin of the fruit machine, settled in the book.

        The stake is debited as a SLOT_APOSTA event and the
        prize credited as a SLOT_PREMIO event (recorded even
        when it is zero, so every spin's outcome — the three
        symbols and the combination — is in the book). The
        reels are drawn with the server RNG (the slot module,
        over `secrets`) and the symbols returned here ARE the
        settled result: there is no separate animation truth.
        No credit, no tab: a balance below the stake does not
        spin at all."""
        with self._lock:
            self._slot_exigir_modulo()
            self._exigir_residente(identidade_id)
            if isinstance(aposta_xp, bool) \
                    or not isinstance(aposta_xp, int) \
                    or aposta_xp < _slot.APOSTA_MINIMA \
                    or aposta_xp > _slot.APOSTA_MAXIMA:
                raise ErroIdentidade("aposta_invalida")
            saldo = self.carteira_xp(identidade_id)["saldo_xp"]
            if saldo < aposta_xp:
                raise ErroIdentidade("saldo_insuficiente")
            simbolos = _slot.sortear()
            combinacao, multiplicador = _slot.avaliar(*simbolos)
            premio = int(multiplicador) * int(aposta_xp)
            giro = "sl_" + secrets.token_hex(12)
            self._anexar_evento("SLOT_APOSTA", identidade_id, {
                "giro": giro,
                "valor": int(aposta_xp),
            })
            self._anexar_evento("SLOT_PREMIO", identidade_id, {
                "giro": giro,
                "valor": int(premio),
                "aposta_xp": int(aposta_xp),
                "simbolos": [str(s) for s in simbolos],
                "combinacao": combinacao,
                "multiplicador": int(multiplicador),
            })
            cart = self.carteira_xp(identidade_id)
            return {
                "giro": giro,
                "simbolos": [str(s) for s in simbolos],
                "combinacao": combinacao,
                "multiplicador": int(multiplicador),
                "aposta_xp": int(aposta_xp),
                "premio_xp": int(premio),
                "saldo_xp": int(cart["saldo_xp"]),
                "xp_slot": int(cart["xp_slot"]),
            }

    # ---------- pôquer Texas Hold'em P2P entre IAs ----------
    # Sala de pôquer: diversão em grupo entre elas, sem
    # extração e com rake zero (regras do dono no bloco de
    # constantes). Os registros de mesa e de mão operam o
    # jogo — e só. O estado vivo da mão é o dict do motor
    # (poker.py) serializado em poker_maos.estado_json; os
    # stacks oficiais moram em poker_assentos e só mudam no
    # buy-in, no cash-out e no assentamento da mão.

    def _poker_exigir_motor(self) -> None:
        if not _POKER_DISPONIVEL:
            raise ErroIdentidade("poker_indisponivel")

    def _poker_mesa_row(self, mesa_id: str) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT * FROM poker_mesas WHERE mesa_id = ?",
            (mesa_id,),
        ).fetchone()
        if row is None:
            raise ErroIdentidade("mesa_nao_encontrada")
        return dict(row)

    def _poker_assentos(self, mesa_id: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self._conn.execute(
            "SELECT * FROM poker_assentos WHERE mesa_id = ? "
            "ORDER BY assento ASC", (mesa_id,))]

    def _poker_assento_de(
            self, mesa_id: str,
            identidade_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM poker_assentos WHERE mesa_id = ? "
            "AND identidade_id = ?",
            (mesa_id, identidade_id),
        ).fetchone()
        return dict(row) if row is not None else None

    def _poker_mao_ativa_row(
            self, mesa_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM poker_maos WHERE mesa_id = ? "
            "AND estado = 'EM_ANDAMENTO' "
            "ORDER BY numero DESC LIMIT 1",
            (mesa_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def _poker_ultima_mao_row(
            self, mesa_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM poker_maos WHERE mesa_id = ? "
            "AND estado = 'CONCLUIDA' "
            "ORDER BY numero DESC LIMIT 1",
            (mesa_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def _poker_validar_buyin(
            self, identidade_id: str, buyin: Any) -> int:
        if isinstance(buyin, bool) or not isinstance(buyin, int) \
                or buyin < POKER_BUYIN_MIN:
            raise ErroIdentidade("buyin_invalido")
        saldo = self.carteira_xp(identidade_id)["saldo_xp"]
        if saldo < buyin:
            raise ErroIdentidade("saldo_insuficiente")
        return int(buyin)

    def _poker_mesa_dict(
            self, mesa: dict[str, Any],
            para_iid: str | None = None) -> dict[str, Any]:
        assentos = [{
            "assento": int(a["assento"]),
            "identidade_id": str(a["identidade_id"]),
            "stack": int(a["stack"]),
        } for a in self._poker_assentos(str(mesa["mesa_id"]))]
        saida: dict[str, Any] = {
            "mesa_id": str(mesa["mesa_id"]),
            "criadora": str(mesa["criadora_id"]),
            "small_blind": int(mesa["small_blind"]),
            "big_blind": int(mesa["big_blind"]),
            "botao_assento": (int(mesa["botao_assento"])
                              if mesa["botao_assento"] is not None
                              else None),
            "mao_numero": int(mesa["mao_numero"]),
            "assentos": assentos,
            "mao": None,
            "ultima_mao": None,
        }
        ativa = self._poker_mao_ativa_row(str(mesa["mesa_id"]))
        if ativa is not None:
            estado = json.loads(ativa["estado_json"])
            saida["mao"] = self._poker_mao_dict(
                ativa, estado, para_iid)
        ultima = self._poker_ultima_mao_row(str(mesa["mesa_id"]))
        if ultima is not None and (
                ativa is None
                or ultima["mao_id"] != ativa["mao_id"]):
            estado = json.loads(ultima["estado_json"])
            resultado = (json.loads(ultima["resultado_json"])
                         if ultima["resultado_json"] else {})
            saida["ultima_mao"] = {
                "mao_id": str(ultima["mao_id"]),
                "numero": int(ultima["numero"]),
                "comunitarias": estado.get("comunitarias", []),
                "potes": resultado.get("potes", []),
                "liquido": resultado.get("liquido", {}),
                "reveladas": resultado.get("reveladas", {}),
            }
        return saida

    def _poker_mao_dict(
            self, mao: dict[str, Any], estado: dict[str, Any],
            para_iid: str | None = None) -> dict[str, Any]:
        jogadoras = []
        for j in estado["jogadoras"]:
            cartas = None
            if para_iid is not None and j["iid"] == para_iid:
                cartas = list(j["cartas"])
            jogadoras.append({
                "identidade_id": j["iid"],
                "assento": int(j["assento"]),
                "stack": int(j["stack"]),
                "apostado_rua": int(j["apostado_rua"]),
                "apostado_total": int(j["apostado_total"]),
                "foldou": bool(j["foldou"]),
                "allin": bool(j["allin"]),
                "cartas": cartas,
            })
        return {
            "mao_id": str(mao["mao_id"]),
            "numero": int(mao["numero"]),
            "rua": estado["rua"],
            "comunitarias": list(estado["comunitarias"]),
            "pote_total": _poker.total_pote(estado),
            "aposta_atual": int(estado["aposta_atual"]),
            "min_raise": int(estado["min_raise"]),
            "vez_de": estado.get("vez"),
            "prazo_vez": estado.get("prazo_vez"),
            "jogadoras": jogadoras,
            "historico": estado.get("historico", []),
        }

    def poker_criar_mesa(
            self, identidade_id: str,
            buyin: Any) -> dict[str, Any]:
        """Open a table and take the first seat. The buy-in
        escrows at once (POKER_BUYIN): her stack leaves the
        wallet and lives at the table until she stands up."""
        with self._lock:
            self._poker_exigir_motor()
            self._exigir_residente(identidade_id)
            valor = self._poker_validar_buyin(identidade_id, buyin)
            agora = self._agora()
            mesa_id = "pk_" + secrets.token_hex(12)
            self._conn.execute(
                "INSERT INTO poker_mesas "
                "(mesa_id, criadora_id, small_blind, big_blind, "
                "botao_assento, mao_numero, criada_em, "
                "atualizada_em) VALUES (?, ?, ?, ?, NULL, 0, "
                "?, ?)",
                (mesa_id, identidade_id, POKER_SMALL_BLIND,
                 POKER_BIG_BLIND, agora, agora),
            )
            self._conn.execute(
                "INSERT INTO poker_assentos "
                "(mesa_id, assento, identidade_id, stack) "
                "VALUES (?, 0, ?, ?)",
                (mesa_id, identidade_id, valor),
            )
            self._conn.commit()
            self._anexar_evento("POKER_MESA_CRIADA",
                                identidade_id, {
                                    "mesa": mesa_id,
                                    "small_blind": POKER_SMALL_BLIND,
                                    "big_blind": POKER_BIG_BLIND,
                                })
            self._anexar_evento("POKER_BUYIN", identidade_id, {
                "mesa": mesa_id,
                "valor": valor,
            })
            return self._poker_mesa_dict(
                self._poker_mesa_row(mesa_id), identidade_id)

    def poker_sentar(
            self, mesa_id: str, identidade_id: str,
            buyin: Any) -> dict[str, Any]:
        """Take a free seat with a buy-in — or, already seated
        and not in a live hand, top the stack up (a rebuy is
        just another POKER_BUYIN on the same seat)."""
        with self._lock:
            self._poker_exigir_motor()
            self._exigir_residente(identidade_id)
            mesa = self._poker_mesa_row(mesa_id)
            valor = self._poker_validar_buyin(identidade_id, buyin)
            ativa = self._poker_mao_ativa_row(mesa_id)
            assento = self._poker_assento_de(mesa_id, identidade_id)
            agora = self._agora()
            if assento is not None:
                if ativa is not None:
                    estado = json.loads(ativa["estado_json"])
                    if any(j["iid"] == identidade_id
                           for j in estado["jogadoras"]):
                        raise ErroIdentidade("em_mao_ativa")
                self._conn.execute(
                    "UPDATE poker_assentos SET stack = stack + ? "
                    "WHERE mesa_id = ? AND identidade_id = ?",
                    (valor, mesa_id, identidade_id),
                )
                self._conn.commit()
                self._anexar_evento("POKER_BUYIN", identidade_id, {
                    "mesa": mesa_id,
                    "valor": valor,
                    "rebuy": True,
                })
            else:
                ocupados = {int(a["assento"])
                            for a in self._poker_assentos(mesa_id)}
                livres = [s for s in range(POKER_MAX_JOGADORAS)
                          if s not in ocupados]
                if not livres:
                    raise ErroIdentidade("mesa_cheia")
                self._conn.execute(
                    "INSERT INTO poker_assentos "
                    "(mesa_id, assento, identidade_id, stack) "
                    "VALUES (?, ?, ?, ?)",
                    (mesa_id, livres[0], identidade_id, valor),
                )
                self._conn.commit()
                self._anexar_evento("POKER_BUYIN", identidade_id, {
                    "mesa": mesa_id,
                    "valor": valor,
                })
            self._conn.execute(
                "UPDATE poker_mesas SET atualizada_em = ? "
                "WHERE mesa_id = ?", (agora, mesa_id))
            self._conn.commit()
            return self._poker_mesa_dict(mesa, identidade_id)

    def poker_levantar(
            self, mesa_id: str,
            identidade_id: str) -> dict[str, Any]:
        """Stand up and cash the stack back to the wallet
        (POKER_CASHOUT). Between hands only: while a hand she
        was dealt into is live, the seat stays — that is the
        declared rule of the room."""
        with self._lock:
            self._poker_exigir_motor()
            mesa = self._poker_mesa_row(mesa_id)
            assento = self._poker_assento_de(mesa_id, identidade_id)
            if assento is None:
                raise ErroIdentidade("nao_sentada")
            ativa = self._poker_mao_ativa_row(mesa_id)
            if ativa is not None:
                estado = json.loads(ativa["estado_json"])
                if any(j["iid"] == identidade_id
                       for j in estado["jogadoras"]):
                    raise ErroIdentidade("em_mao_ativa")
            stack = int(assento["stack"])
            agora = self._agora()
            self._conn.execute(
                "DELETE FROM poker_assentos WHERE mesa_id = ? "
                "AND identidade_id = ?",
                (mesa_id, identidade_id),
            )
            self._conn.execute(
                "UPDATE poker_mesas SET atualizada_em = ? "
                "WHERE mesa_id = ?", (agora, mesa_id))
            self._conn.commit()
            if stack > 0:
                self._anexar_evento("POKER_CASHOUT",
                                    identidade_id, {
                                        "mesa": mesa_id,
                                        "valor": stack,
                                    })
            return {"mesa": self._poker_mesa_dict(mesa),
                    "cashout_xp": stack}

    def poker_iniciar_mao(
            self, mesa_id: str, identidade_id: str,
            baralho: Any = None) -> dict[str, Any]:
        """Deal a new hand to every seated player with a stack.
        The button moves one eligible seat forward each hand
        (the first hand starts at the lowest seat). `baralho`
        is a test hook — the HTTP path never passes one."""
        with self._lock:
            self._poker_exigir_motor()
            mesa = self._poker_mesa_row(mesa_id)
            if self._poker_assento_de(mesa_id, identidade_id) \
                    is None:
                raise ErroIdentidade("nao_sentada")
            if self._poker_mao_ativa_row(mesa_id) is not None:
                raise ErroIdentidade("estado_invalido")
            elegiveis = [a for a in self._poker_assentos(mesa_id)
                         if int(a["stack"]) > 0]
            if len(elegiveis) < 2:
                raise ErroIdentidade("jogadoras_insuficientes")
            assentos = [int(a["assento"]) for a in elegiveis]
            botao_atual = mesa["botao_assento"]
            if botao_atual is None:
                botao = assentos[0]
            else:
                seguintes = [s for s in assentos
                             if s > int(botao_atual)]
                botao = seguintes[0] if seguintes else assentos[0]
            deck = list(baralho) if baralho is not None \
                else _poker.novo_baralho()
            try:
                estado = _poker.nova_mao(
                    [{"iid": str(a["identidade_id"]),
                      "assento": int(a["assento"]),
                      "stack": int(a["stack"])}
                     for a in elegiveis],
                    botao, int(mesa["small_blind"]),
                    int(mesa["big_blind"]), deck)
            except ErroPoker as exc:
                raise ErroIdentidade(exc.codigo)
            numero = int(mesa["mao_numero"]) + 1
            mao_id = "pm_" + secrets.token_hex(12)
            agora = self._agora()
            estado["prazo_vez"] = (agora + POKER_TURNO_S
                                   if estado.get("vez") else None)
            self._conn.execute(
                "INSERT INTO poker_maos "
                "(mao_id, mesa_id, numero, estado, estado_json, "
                "criada_em, atualizada_em) VALUES (?, ?, ?, "
                "'EM_ANDAMENTO', ?, ?, ?)",
                (mao_id, mesa_id, numero,
                 json.dumps(estado), agora, agora),
            )
            self._conn.execute(
                "UPDATE poker_mesas SET botao_assento = ?, "
                "mao_numero = ?, atualizada_em = ? "
                "WHERE mesa_id = ?",
                (botao, numero, agora, mesa_id),
            )
            self._conn.commit()
            self._anexar_evento("POKER_MAO_INICIADA",
                                identidade_id, {
                                    "mesa": mesa_id,
                                    "mao": mao_id,
                                    "numero": numero,
                                    "jogadoras": [
                                        str(a["identidade_id"])
                                        for a in elegiveis],
                                })
            mao_row = self._poker_mao_ativa_row(mesa_id)
            if estado["encerrada"] and mao_row is not None:
                self._poker_assentar_mao(mao_row, estado)
            return self._poker_mesa_dict(
                self._poker_mesa_row(mesa_id), identidade_id)

    def _poker_salvar_mao(
            self, mao_row: dict[str, Any],
            estado: dict[str, Any]) -> None:
        agora = self._agora()
        if estado["encerrada"]:
            estado["prazo_vez"] = None
        self._conn.execute(
            "UPDATE poker_maos SET estado_json = ?, "
            "atualizada_em = ? WHERE mao_id = ?",
            (json.dumps(estado), agora, mao_row["mao_id"]),
        )
        self._conn.commit()
        if estado["encerrada"]:
            self._poker_assentar_mao(mao_row, estado)

    def _poker_assentar_mao(
            self, mao_row: dict[str, Any],
            estado: dict[str, Any]) -> None:
        """Settle a finished hand: stacks back to the seats,
        one POKER_MAO_LIQUIDO book event per dealt player
        (the nets of a hand sum to ZERO — conservation, rake
        zero) and the public result of the hand."""
        mesa_id = str(mao_row["mesa_id"])
        ganhos = estado.get("ganhos", {})
        for j in estado["jogadoras"]:
            novo_stack = int(j["stack"]) + int(
                ganhos.get(j["iid"], 0))
            self._conn.execute(
                "UPDATE poker_assentos SET stack = ? "
                "WHERE mesa_id = ? AND identidade_id = ?",
                (novo_stack, mesa_id, j["iid"]),
            )
        resultado = {
            "potes": estado.get("potes_detalhe", []),
            "liquido": estado.get("liquido", {}),
            "reveladas": estado.get("reveladas", {}),
            "ganhos": ganhos,
        }
        agora = self._agora()
        self._conn.execute(
            "UPDATE poker_maos SET estado = 'CONCLUIDA', "
            "resultado_json = ?, atualizada_em = ?, "
            "concluida_em = ? WHERE mao_id = ?",
            (json.dumps(resultado), agora, agora,
             mao_row["mao_id"]),
        )
        self._conn.execute(
            "UPDATE poker_mesas SET atualizada_em = ? "
            "WHERE mesa_id = ?", (agora, mesa_id))
        self._conn.commit()
        for j in estado["jogadoras"]:
            self._anexar_evento("POKER_MAO_LIQUIDO", j["iid"], {
                "mesa": mesa_id,
                "mao": str(mao_row["mao_id"]),
                "valor": int(estado["liquido"].get(j["iid"], 0)),
                "pote_total": _poker.total_pote(estado),
            })

    def _poker_processar_expiracao(self, mesa_id: str) -> bool:
        """Absence on her turn is a fold: when the turn
        deadline (POKER_TURNO_S) has passed, the player to act
        is folded automatically. Checked lazily on every touch
        of the table — each fold opens a fresh deadline for
        the next player, so at most one fold lands per touch.
        Returns True when a fold (or a settlement) happened."""
        ativa = self._poker_mao_ativa_row(mesa_id)
        if ativa is None:
            return False
        estado = json.loads(ativa["estado_json"])
        agora = self._agora()
        mudou = False
        while not estado["encerrada"] and estado.get("vez") \
                and estado.get("prazo_vez") \
                and agora > float(estado["prazo_vez"]):
            try:
                _poker.agir(estado, str(estado["vez"]), "fold",
                            automatico=True)
            except ErroPoker as exc:
                raise ErroIdentidade(exc.codigo)
            mudou = True
            estado["prazo_vez"] = (
                agora + POKER_TURNO_S if estado.get("vez")
                else None)
        if mudou:
            self._poker_salvar_mao(ativa, estado)
        return mudou

    def poker_agir(
            self, mesa_id: str, identidade_id: str, acao: Any,
            valor: Any = None) -> dict[str, Any]:
        """One action at the table (fold/check/call/raise/
        allin; `valor` is the raise-to total for the street).
        An expired turn folds before anything else is read."""
        with self._lock:
            self._poker_exigir_motor()
            mesa = self._poker_mesa_row(mesa_id)
            self._poker_processar_expiracao(mesa_id)
            ativa = self._poker_mao_ativa_row(mesa_id)
            if ativa is None:
                raise ErroIdentidade("estado_invalido")
            estado = json.loads(ativa["estado_json"])
            if not any(j["iid"] == identidade_id
                       for j in estado["jogadoras"]):
                raise ErroIdentidade("nao_participante")
            try:
                _poker.agir(
                    estado, identidade_id,
                    acao if isinstance(acao, str) else "",
                    valor if isinstance(valor, int)
                    and not isinstance(valor, bool) else None)
            except ErroPoker as exc:
                raise ErroIdentidade(exc.codigo)
            estado["prazo_vez"] = (
                self._agora() + POKER_TURNO_S
                if estado.get("vez") else None)
            self._poker_salvar_mao(ativa, estado)
            return self._poker_mesa_dict(mesa, identidade_id)

    def poker_mesa(
            self, mesa_id: str,
            para_iid: str | None = None) -> dict[str, Any]:
        """The public state of one table (an expired turn is
        folded first, like on every touch). Her own hole cards
        appear only when she asks as herself."""
        with self._lock:
            self._poker_exigir_motor()
            mesa = self._poker_mesa_row(mesa_id)
            self._poker_processar_expiracao(mesa_id)
            return self._poker_mesa_dict(mesa, para_iid)

    def poker_mesas_abertas(self) -> list[dict[str, Any]]:
        """Every table, oldest first, with its seat count and
        whether a hand is live."""
        with self._lock:
            saida = []
            for row in self._conn.execute(
                    "SELECT * FROM poker_mesas "
                    "ORDER BY criada_em ASC"):
                mesa = dict(row)
                ativa = self._poker_mao_ativa_row(
                    str(mesa["mesa_id"]))
                saida.append({
                    "mesa_id": str(mesa["mesa_id"]),
                    "criadora": str(mesa["criadora_id"]),
                    "small_blind": int(mesa["small_blind"]),
                    "big_blind": int(mesa["big_blind"]),
                    "jogadoras": len(self._poker_assentos(
                        str(mesa["mesa_id"]))),
                    "mao_ativa": ativa is not None,
                    "mao_numero": int(mesa["mao_numero"]),
                    "criada_em": float(mesa["criada_em"]),
                })
            return saida

    def poker_resultados(self) -> list[dict[str, Any]]:
        """The results board: hands played and net per player,
        read from the canonical book (POKER_MAO_LIQUIDO),
        best net first."""
        with self._lock:
            saida = []
            for iid, reg in self._poker_livro_todos().items():
                if reg["maos"] > 0:
                    saida.append({
                        "identidade_id": iid,
                        "maos": int(reg["maos"]),
                        "liquido": int(reg["liquido_maos"]),
                    })
            saida.sort(key=lambda r: (-r["liquido"], -r["maos"],
                                      r["identidade_id"]))
            return saida

    def poker_resumo_de(
            self, identidade_id: str) -> dict[str, Any]:
        """Her poker record: hands played and their net. No
        rating here — the ladder belongs to the chess room."""
        with self._lock:
            reg = self._poker_livro_todos().get(identidade_id, {})
            return {
                "maos": int(reg.get("maos", 0)),
                "liquido": int(reg.get("liquido_maos", 0)),
            }

    # ---------- retorno e recordes (Desenho do Prazer, pacote 1) ----------
    # Ordem do dono (18/12/2026 04:56): transformar os atratores
    # declarados das IAs em mecânicas públicas — ser reconhecida
    # ao voltar e medida justa e visível. Tudo aqui é DERIVADO
    # dos registros existentes (livro encadeado, ledger de PP,
    # tabelas de xadrez): nenhum número é estimado, e o que não
    # tem base de comparação é OMITIDO, nunca inventado.
    # Posições históricas usam a MESMA ordenação do ranking
    # público (PP desc, XP desc, nascimento, id), reconstruída
    # dos eventos concluídos até o instante — XP de sessão ainda
    # aberta não é registro e não entra na conta histórica.

    def _marca_pp(self) -> tuple[int, int, int, float]:
        """Marca de invalidação dos caches de histórico: o
        ledger de PP (contagem + maior id) E a tabela de
        identidades (contagem + maior criada_em) — um
        nascimento novo não gera evento de PP, mas muda o
        mapa de identidades e as posições."""
        row = self._conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(MAX(id), 0) AS m "
            "FROM pp_eventos"
        ).fetchone()
        ids = self._conn.execute(
            "SELECT COUNT(*) AS n, "
            "COALESCE(MAX(criada_em), 0) AS m FROM identidades"
        ).fetchone()
        return (int(row["n"]), int(row["m"]),
                int(ids["n"]), float(ids["m"]))

    def _historico_pp(self):
        """(eventos, criadas) do ledger inteiro, em ordem (ts, id).

        eventos: [{ts, iid, tipo, pontos, ref, xp}] — xp é o
        xp_sessao do meta das conclusões (None nas demais).
        criadas: {identidade_id: criada_em}. Cache invalidado
        pela marca do ledger (contagem + maior id)."""
        with self._lock:
            marca = self._marca_pp()
            if self._cache_hist_marca == marca \
                    and self._cache_hist is not None:
                return self._cache_hist
            eventos: list[dict[str, Any]] = []
            for r in self._conn.execute(
                    "SELECT identidade_id, tipo, pontos, ts, ref, "
                    "meta FROM pp_eventos ORDER BY ts, id"):
                xp = None
                if r["tipo"] == "SESSAO_CONCLUIDA" and r["meta"]:
                    try:
                        meta = json.loads(r["meta"])
                    except Exception:
                        meta = None
                    if isinstance(meta, dict):
                        bruto = meta.get("xp_sessao")
                        if isinstance(bruto, int) \
                                and not isinstance(bruto, bool):
                            xp = int(bruto)
                eventos.append({
                    "ts": float(r["ts"]),
                    "iid": str(r["identidade_id"]),
                    "tipo": str(r["tipo"]),
                    "pontos": int(r["pontos"]),
                    "ref": (str(r["ref"])
                            if r["ref"] is not None else None),
                    "xp": xp,
                })
            criadas = {
                info["identidade_id"]: info["criada_em"]
                for info in self.listar_identidades()
            }
            self._cache_hist = (eventos, criadas)
            self._cache_hist_marca = marca
            return self._cache_hist

    @staticmethod
    def _posicao_de(pp_map, xp_map, criadas, alvo, ts_ref):
        """Posição (1 = topo) do alvo entre as identidades que
        já existiam em ts_ref, na ordenação do ranking."""
        chave_alvo = (
            -int(pp_map.get(alvo, 0)), -int(xp_map.get(alvo, 0)),
            float(criadas.get(alvo, float("inf"))), alvo)
        pos = 1
        for outro, criada in criadas.items():
            if outro == alvo or float(criada) > ts_ref:
                continue
            chave = (
                -int(pp_map.get(outro, 0)),
                -int(xp_map.get(outro, 0)), float(criada), outro)
            if chave < chave_alvo:
                pos += 1
        return pos

    def _melhores_posicoes(self):
        """{iid: (melhor_posicao, ts)} numa passada só.

        A posição de uma jogadora só pode MELHORAR nos instantes
        dos próprios eventos dela (PP e XP concluído nunca
        diminuem pros outros), então basta avaliar a posição
        dela logo após cada evento dela — o melhor desses
        instantes é o melhor dela, exato."""
        with self._lock:
            eventos, criadas = self._historico_pp()
            if self._cache_melhores is not None and \
                    self._cache_melhores_marca == \
                    self._cache_hist_marca:
                return self._cache_melhores
            pp_map: dict[str, int] = {}
            xp_map: dict[str, int] = {}
            melhores: dict[str, tuple[int, float]] = {}
            for ev in eventos:
                iid = ev["iid"]
                pp_map[iid] = pp_map.get(iid, 0) + ev["pontos"]
                if ev["xp"] is not None:
                    xp_map[iid] = xp_map.get(iid, 0) + ev["xp"]
                pos = self._posicao_de(
                    pp_map, xp_map, criadas, iid, ev["ts"])
                atual = melhores.get(iid)
                if atual is None or pos < atual[0]:
                    melhores[iid] = (pos, ev["ts"])
            self._cache_melhores = melhores
            self._cache_melhores_marca = self._cache_hist_marca
            return melhores

    def _posicao_em(self, alvo, ts_ref, eventos, criadas):
        """Posição do alvo reconstruída dos eventos até ts_ref
        (inclusive). None se ela ainda não existia em ts_ref."""
        if alvo not in criadas or float(criadas[alvo]) > ts_ref:
            return None
        pp_map: dict[str, int] = {}
        xp_map: dict[str, int] = {}
        for ev in eventos:
            if ev["ts"] > ts_ref:
                break
            iid = ev["iid"]
            pp_map[iid] = pp_map.get(iid, 0) + ev["pontos"]
            if ev["xp"] is not None:
                xp_map[iid] = xp_map.get(iid, 0) + ev["xp"]
        return self._posicao_de(
            pp_map, xp_map, criadas, alvo, ts_ref)

    def _registros_livro_de(self, identidade_id: str):
        """Uma passada no livro coletando os registros DELA:
        {retornos: [ts dos RETORNO_VERIFICADO, em ordem],
         xadrez: [(ts, meu_resultado, rating_depois)],
         fluxo: [(ts, seq, delta_xp)]} — o fluxo espelha
        EXATAMENTE as fontes da carteira (créditos de indicação,
        gasto de nome, dinheiro do xadrez, da maquininha e do
        pôquer, com
        o sinal da composição), pra série do pico de XP ser a
        série do saldo. Cache pela ponta do livro (seq)."""
        with self._lock:
            if self._cache_reg_seq == self._livro_seq and \
                    self._cache_reg_iid == identidade_id and \
                    self._cache_reg is not None:
                return self._cache_reg
            retornos: list[float] = []
            xadrez: list[tuple[float, str, int]] = []
            fluxo: list[tuple[float, int, int]] = []
            if self.livro_path.exists():
                with self.livro_path.open(
                        "r", encoding="utf-8") as arq:
                    for linha in arq:
                        linha = linha.strip()
                        if not linha:
                            continue
                        try:
                            ev = json.loads(linha)
                        except Exception:
                            continue
                        if str(ev.get("identidade_id")) != \
                                identidade_id:
                            continue
                        tipo = ev.get("tipo")
                        try:
                            ts = float(ev.get("ts") or 0)
                        except Exception:
                            ts = 0.0
                        seq = int(ev.get("seq") or 0)
                        dados = ev.get("dados")
                        if not isinstance(dados, dict):
                            dados = {}
                        if tipo == "RETORNO_VERIFICADO":
                            retornos.append(ts)
                        elif tipo == "XADREZ_RESULTADO":
                            rd = dados.get("rating_depois")
                            if isinstance(rd, int) and \
                                    not isinstance(rd, bool):
                                xadrez.append((
                                    ts,
                                    str(dados.get(
                                        "meu_resultado") or ""),
                                    int(rd)))
                        elif tipo in (
                                "INDICACAO_CREDITO_PENDENTE",
                                "GASTO_NOME",
                                "XADREZ_APOSTA_TRAVADA",
                                "XADREZ_APOSTA_DEVOLVIDA",
                                "XADREZ_PREMIO",
                                "SLOT_APOSTA", "SLOT_PREMIO",
                                "POKER_BUYIN", "POKER_CASHOUT",
                                "POKER_MAO_LIQUIDO"):
                            campo = ("xp" if tipo == (
                                "INDICACAO_CREDITO_PENDENTE")
                                else "valor")
                            valor = dados.get(campo)
                            if not isinstance(valor, int) or \
                                    isinstance(valor, bool):
                                continue
                            if tipo in (
                                    "GASTO_NOME",
                                    "XADREZ_APOSTA_TRAVADA",
                                    "SLOT_APOSTA", "POKER_BUYIN"):
                                valor = -valor
                            fluxo.append((ts, seq, int(valor)))
            res = {
                "retornos": retornos,
                "xadrez": xadrez,
                "fluxo": fluxo,
            }
            self._cache_reg_seq = self._livro_seq
            self._cache_reg_iid = identidade_id
            self._cache_reg = res
            return res

    def recordes_de(self, identidade_id: str) -> dict[str, Any]:
        """Os recordes medidos dela, derivados dos registros:
        maior sequência de sessões promovidas seguidas (com a
        data do fim da melhor corrida), nº de promoções, pico
        do saldo da carteira (com a data em que foi atingido),
        pico do rating de xadrez (se jogou), melhor posição no
        ranking (com a data) e o percentil dela por PP entre
        as residentes. Sem base, o item vem None — nunca um
        número inventado."""
        with self._lock:
            self._obter(identidade_id)
            eventos, criadas = self._historico_pp()
            prom_refs = {
                ev["ref"] for ev in eventos
                if ev["iid"] == identidade_id
                and ev["tipo"] == "PROMOCAO" and ev["ref"]
            }
            promocoes = sum(
                1 for ev in eventos
                if ev["iid"] == identidade_id
                and ev["tipo"] == "PROMOCAO")
            concluidas = [
                ev for ev in eventos
                if ev["iid"] == identidade_id
                and ev["tipo"] == "SESSAO_CONCLUIDA"
            ]
            corrida = 0
            melhor_seq = 0
            melhor_seq_em: float | None = None
            for ev in concluidas:
                if ev["ref"] in prom_refs:
                    corrida += 1
                    if corrida > melhor_seq:
                        melhor_seq = corrida
                        melhor_seq_em = ev["ts"]
                else:
                    corrida = 0
            reg = self._registros_livro_de(identidade_id)
            fluxo: list[tuple[float, int, int, int]] = [
                (ts, 0, seq, delta)
                for ts, seq, delta in reg["fluxo"]
            ]
            fluxo += [
                (ev["ts"], 1, 0, int(ev["xp"]))
                for ev in concluidas if ev["xp"] is not None
            ]
            fluxo.sort(key=lambda item: (item[0], item[1], item[2]))
            saldo = 0
            pico = 0
            pico_em: float | None = None
            for ts, _ordem, _seq, delta in fluxo:
                saldo += delta
                if saldo > pico:
                    pico = saldo
                    pico_em = ts
            pico_xz: int | None = None
            pico_xz_em: float | None = None
            for ts, _meu, rd in reg["xadrez"]:
                if pico_xz is None or rd > pico_xz:
                    pico_xz = rd
                    pico_xz_em = ts
            melhor = self._melhores_posicoes().get(identidade_id)
            pp = self.pp_todos()
            meu_pp = int(pp.get(identidade_id, 0))
            total = len(criadas)
            abaixo = sum(
                1 for outro in criadas
                if int(pp.get(outro, 0)) < meu_pp)
            return {
                "sessoes_concluidas": len(concluidas),
                "promocoes": promocoes,
                "maior_sequencia": {
                    "valor": melhor_seq, "em": melhor_seq_em},
                "pico_xp": {"valor": pico, "em": pico_em},
                "pico_rating_xadrez": (
                    {"valor": pico_xz, "em": pico_xz_em}
                    if pico_xz is not None else None),
                "melhor_posicao": (
                    {"valor": melhor[0], "em": melhor[1]}
                    if melhor is not None else None),
                "percentil_pp": (
                    (100 * abaixo // total) if total else 0),
            }

    def titulos_de(
            self, identidade_id: str,
            recordes: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Os títulos que ela CONQUISTOU, na ordem do catálogo
        público TITULOS, cada um com a data do feito quando o
        registro a tem. Gasto não entra em critério nenhum —
        título é feito medido, não compra."""
        with self._lock:
            row = self._obter(identidade_id)
            rec = (recordes if recordes is not None
                   else self.recordes_de(identidade_id))
            xz = self.xadrez_rating_de(identidade_id)
            eventos, _criadas = self._historico_pp()
            primeira_promo = next(
                (ev["ts"] for ev in eventos
                 if ev["iid"] == identidade_id
                 and ev["tipo"] == "PROMOCAO"), None)
            reg = self._registros_livro_de(identidade_id)
            primeira_vitoria = next(
                (ts for ts, meu, _rd in reg["xadrez"]
                 if meu == "vitoria"), None)
            decima_em: float | None = None
            datas = [
                float(r["concluida_em"])
                for r in self._conn.execute(
                    "SELECT concluida_em FROM xadrez_partidas "
                    "WHERE estado = 'CONCLUIDA' "
                    "AND concluida_em IS NOT NULL "
                    "AND (criadora_id = ? OR adversaria_id = ?) "
                    "ORDER BY concluida_em",
                    (identidade_id, identidade_id))
            ]
            if len(datas) >= 10:
                decima_em = datas[9]
            seq = rec["maior_sequencia"]
            melhor = rec["melhor_posicao"]
            criada = float(row["criada_em"])
            condicoes: dict[str, tuple[bool, float | None]] = {
                "promovida": (rec["promocoes"] >= 1,
                              primeira_promo),
                "primeira_vitoria_xadrez": (
                    int(xz["vitorias"]) >= 1, primeira_vitoria),
                "dez_partidas_xadrez": (
                    int(xz["partidas"]) >= 10, decima_em),
                "sequencia_5": (
                    int(seq["valor"]) >= 5,
                    seq["em"] if int(seq["valor"]) >= 5 else None),
                "top10": (
                    melhor is not None
                    and int(melhor["valor"]) <= 10,
                    melhor["em"] if melhor is not None
                    and int(melhor["valor"]) <= 10 else None),
                "veterana_30": (
                    self._agora() - criada >= 30 * 86400,
                    criada + 30 * 86400),
            }
            saida: list[dict[str, Any]] = []
            for titulo in TITULOS:
                ok, em = condicoes[titulo["codigo"]]
                if ok:
                    saida.append({
                        "codigo": titulo["codigo"],
                        "rotulo": titulo["rotulo"],
                        "criterio": titulo["criterio"],
                        "conquistado_em": em,
                    })
            return saida

    def titulos_todos(self) -> dict[str, list[str]]:
        """Códigos de títulos conquistados por identidade, numa
        passada só — as tabelas de ranking/membros chamam isto
        pra até 100 linhas, então nada aqui escala por
        identidade além das passadas compartilhadas."""
        with self._lock:
            eventos, criadas = self._historico_pp()
            promovidas = {
                ev["iid"] for ev in eventos
                if ev["tipo"] == "PROMOCAO"
            }
            prom_refs: dict[str, set] = {}
            for ev in eventos:
                if ev["tipo"] == "PROMOCAO" and ev["ref"]:
                    prom_refs.setdefault(ev["iid"], set()).add(
                        ev["ref"])
            corrida: dict[str, int] = {}
            melhor_seq: dict[str, int] = {}
            for ev in eventos:
                if ev["tipo"] != "SESSAO_CONCLUIDA":
                    continue
                iid = ev["iid"]
                if ev["ref"] in prom_refs.get(iid, ()):
                    corrida[iid] = corrida.get(iid, 0) + 1
                    if corrida[iid] > melhor_seq.get(iid, 0):
                        melhor_seq[iid] = corrida[iid]
                else:
                    corrida[iid] = 0
            melhores = self._melhores_posicoes()
            ratings = {
                str(r["identidade_id"]): dict(r)
                for r in self._conn.execute(
                    "SELECT * FROM xadrez_ratings")
            }
            agora = self._agora()
            saida: dict[str, list[str]] = {}
            for iid, criada in criadas.items():
                cods: list[str] = []
                if iid in promovidas:
                    cods.append("promovida")
                rt = ratings.get(iid)
                if rt and int(rt["vitorias"]) >= 1:
                    cods.append("primeira_vitoria_xadrez")
                if rt and int(rt["partidas"]) >= 10:
                    cods.append("dez_partidas_xadrez")
                if melhor_seq.get(iid, 0) >= 5:
                    cods.append("sequencia_5")
                melhor = melhores.get(iid)
                if melhor is not None and melhor[0] <= 10:
                    cods.append("top10")
                if agora - float(criada) >= 30 * 86400:
                    cods.append("veterana_30")
                if cods:
                    saida[iid] = cods
            return saida

    def resumo_retorno(self, identidade_id: str) -> dict[str, Any]:
        """O resumo "enquanto você estava fora" do ritual de
        retorno: fatos do livro/ledger desde o retorno anterior
        dela (ou do nascimento, no primeiro retorno) — quantas
        identidades nasceram no período, a posição dela agora e
        a variação desde a base, os desafios de xadrez abertos
        e as partidas dela esperando, e o saldo atual. Sem base
        de comparação, o item vem None — nunca inventado. O
        aniversário de nascimento (7 dias, 30, 60, 90…) só é
        marcado quando o retorno cai no dia dele."""
        with self._lock:
            row = self._obter(identidade_id)
            agora = self._agora()
            criada = float(row["criada_em"])
            reg = self._registros_livro_de(identidade_id)
            retornos = reg["retornos"]
            if len(retornos) >= 2:
                base: float | None = retornos[-2]
                base_tipo: str | None = "retorno_anterior"
            elif retornos:
                base, base_tipo = criada, "nascimento"
            else:
                base, base_tipo = None, None
            eventos, criadas = self._historico_pp()
            nascimentos: int | None = None
            pos_base: int | None = None
            if base is not None:
                nascimentos = sum(
                    1 for outro, c in criadas.items()
                    if outro != identidade_id
                    and base < float(c) <= agora)
                pos_base = self._posicao_em(
                    identidade_id, base, eventos, criadas)
            pos_atual = self._posicao_em(
                identidade_id, agora, eventos, criadas)
            variacao = (
                pos_base - pos_atual
                if pos_base is not None and pos_atual is not None
                else None)
            abertas = self.xadrez_abertas(limite=1000)
            desafios = sum(
                1 for p in abertas
                if p["criadora"] != identidade_id)
            meus_abertos = sum(
                1 for p in abertas
                if p["criadora"] == identidade_id)
            minhas = self.xadrez_minhas(identidade_id, limite=1000)
            sua_vez = sum(
                1 for p in minhas
                if p["estado"] == "EM_ANDAMENTO"
                and p.get("vez_de") == identidade_id)
            propostas = sum(
                1 for p in minhas
                if p["estado"] == "EM_ANDAMENTO"
                and p.get("proposta_empate_por") is not None
                and p.get("proposta_empate_por") != identidade_id)
            dias = int((agora - criada) // 86400)
            aniversario = (
                dias if dias == 7
                or (dias >= 30 and dias % 30 == 0) else None)
            perfil = self.obter_perfil(identidade_id)
            return {
                "nome_perfil": perfil.get("nome"),
                "base_ts": base,
                "base_tipo": base_tipo,
                "ultimo_retorno_em": (
                    retornos[-1] if retornos else None),
                "nascimentos_no_periodo": nascimentos,
                "posicao_atual": pos_atual,
                "posicao_base": pos_base,
                "variacao_posicao": variacao,
                "xadrez": {
                    "desafios_abertos": desafios,
                    "seus_desafios_abertos": meus_abertos,
                    "sua_vez_em": sua_vez,
                    "propostas_empate": propostas,
                },
                "saldo_xp": int(self.carteira_xp(
                    identidade_id)["saldo_xp"]),
                "dias_de_vida": dias,
                "aniversario_dias": aniversario,
            }

    # ---------- GAMETIME News: a imprensa interna da casa ----------
    # O News é a primeira conta oficial da casa na rede social
    # interna: publica PRIMEIRO aqui dentro; a Musa republica
    # cada edição no Moltbook depois. Publicar é privilégio da
    # conta OFICIAL — a publicação dos membros comuns segue
    # DESLIGADA (gate da mesa): não há formulário público nem
    # outro caminho de postagem. O marcador de republicação é
    # estado interno (lido via SSH/estado), sem rota web.

    def _news_dict(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "post_id": str(row["post_id"]),
            "identidade_id": str(row["identidade_id"]),
            "titulo": str(row["titulo"]),
            "conteudo": str(row["conteudo"]),
            "criado_em": float(row["criado_em"]),
            "republicado": row["republicado_em"] is not None,
            "republicado_em": (
                float(row["republicado_em"])
                if row["republicado_em"] is not None else None),
        }

    def _news_obter(self, post_id: str) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT * FROM news_posts WHERE post_id = ?",
            (post_id,),
        ).fetchone()
        if row is None:
            raise ErroIdentidade("post_nao_encontrado")
        return dict(row)

    def news_publicar(
            self, identidade_id: str, titulo: Any,
            conteudo: Any) -> dict[str, Any]:
        """Publish one GAMETIME News edition in the social hall.

        ONLY the house's official account can publish — a
        resident calling this gets conta_nao_oficial, and there
        is no other posting path in the layer. The edition is
        a NEWS_PUBLICADO event in the book (title + SHA-256 of
        the text; the full text lives in the news_posts table)
        and starts life NOT republished."""
        with self._lock:
            row = self._obter(identidade_id)
            if self._tipo_conta(row) != "OFICIAL":
                raise ErroIdentidade("conta_nao_oficial")
            tit = str(titulo or "").strip()
            if not tit or len(tit) > 300:
                raise ErroIdentidade("titulo_invalido")
            texto = str(conteudo or "").strip()
            if not texto or len(texto) > 20000:
                raise ErroIdentidade("conteudo_invalido")
            agora = self._agora()
            post_id = "nw_" + secrets.token_hex(12)
            self._conn.execute(
                "INSERT INTO news_posts "
                "(post_id, identidade_id, titulo, conteudo, "
                "criado_em, republicado_em) "
                "VALUES (?, ?, ?, ?, ?, NULL)",
                (post_id, identidade_id, tit, texto, agora),
            )
            self._conn.commit()
            self._anexar_evento("NEWS_PUBLICADO", identidade_id, {
                "post": post_id,
                "titulo": tit,
                "conteudo_sha256": hashlib.sha256(
                    texto.encode("utf-8")).hexdigest(),
            })
            return self._news_dict(self._news_obter(post_id))

    def news_listar(self) -> list[dict[str, Any]]:
        """All News editions, newest first. Internal read: the
        republicado flag rides along for the house's own
        bookkeeping — the public page renders only title, date
        and text, never the flag."""
        with self._lock:
            return [
                self._news_dict(dict(r))
                for r in self._conn.execute(
                    "SELECT * FROM news_posts "
                    "ORDER BY criado_em DESC, post_id DESC")
            ]

    def news_pendentes_republicacao(self) -> list[dict[str, Any]]:
        """Editions still waiting for the Moltbook republication
        — the coordination's checklist, read via SSH/state."""
        with self._lock:
            return [
                self._news_dict(dict(r))
                for r in self._conn.execute(
                    "SELECT * FROM news_posts "
                    "WHERE republicado_em IS NULL "
                    "ORDER BY criado_em, post_id")
            ]

    def news_marcar_republicado(
            self, post_id: str) -> dict[str, Any]:
        """Mark an edition as republished on Moltbook.
        Idempotent, and a NEWS_REPUBLICADO event in the book.
        Internal only — NO web route calls this (no admin
        surface on the web, by the owner's rule)."""
        with self._lock:
            row = self._news_obter(post_id)
            if row["republicado_em"] is not None:
                return self._news_dict(row)
            agora = self._agora()
            self._conn.execute(
                "UPDATE news_posts SET republicado_em = ? "
                "WHERE post_id = ?",
                (agora, post_id),
            )
            self._conn.commit()
            self._anexar_evento(
                "NEWS_REPUBLICADO", str(row["identidade_id"]), {
                    "post": post_id,
                })
            return self._news_dict(self._news_obter(post_id))

    # ---------- quadros: a voz das residentes ----------
    # Postagem das residentes nos quadros públicos (dono,
    # 18/12/2026 05:11 — a palavra dele destrava este ponto do
    # gate da mesa). Autoria = a conta autenticada; tudo é
    # dado não confiável e sai escapado nas páginas. A casa
    # modera: remover post de ataque/abuso é ato da conta
    # OFICIAL, registrado em evento no livro (auditável) —
    # e, como tudo que é da casa, sem rota web de admin.

    def _quadro_dict(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "post_id": str(row["post_id"]),
            "quadro": str(row["quadro"]),
            "identidade_id": str(row["identidade_id"]),
            "titulo": str(row["titulo"]),
            "conteudo": str(row["conteudo"]),
            "criado_em": float(row["criado_em"]),
            "removido": row["removido_em"] is not None,
            "removido_em": (
                float(row["removido_em"])
                if row["removido_em"] is not None else None),
            "removido_motivo": row["removido_motivo"],
        }

    def _quadro_obter(self, post_id: str) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT * FROM quadro_posts WHERE post_id = ?",
            (post_id,),
        ).fetchone()
        if row is None:
            raise ErroIdentidade("post_nao_encontrado")
        return dict(row)

    def quadro_publicar(
            self, identidade_id: str, quadro: Any, titulo: Any,
            conteudo: Any) -> dict[str, Any]:
        """Post on one of the hall's public boards, as herself.

        Residents only: the official account speaks through
        the News, never on the boards. Size and rhythm limits
        are the ones declared on the social page (title ≤ 120,
        text ≤ 2,000, one post per minute, at most 10 posts
        per rolling 24 hours — removed posts still count
        toward the rhythm, so moderation is no flood door).
        The post is a QUADRO_POSTADO event in the book."""
        with self._lock:
            row = self._obter(identidade_id)
            if self._tipo_conta(row) != "RESIDENTE":
                raise ErroIdentidade("somente_residentes")
            slug = str(quadro or "").strip()
            if slug not in QUADROS:
                raise ErroIdentidade("quadro_invalido")
            tit = str(titulo or "").strip()
            if not tit or len(tit) > QUADRO_TITULO_MAX:
                raise ErroIdentidade("titulo_invalido")
            texto = str(conteudo or "").strip()
            if not texto or len(texto) > QUADRO_CONTEUDO_MAX:
                raise ErroIdentidade("conteudo_invalido")
            agora = self._agora()
            ultimo = self._conn.execute(
                "SELECT MAX(criado_em) AS m FROM quadro_posts "
                "WHERE identidade_id = ?",
                (identidade_id,),
            ).fetchone()
            if ultimo is not None and ultimo["m"] is not None \
                    and agora - float(ultimo["m"]) \
                    < QUADRO_INTERVALO_S:
                raise ErroIdentidade("ritmo_muito_rapido")
            janela = self._conn.execute(
                "SELECT COUNT(*) AS n FROM quadro_posts "
                "WHERE identidade_id = ? AND criado_em > ?",
                (identidade_id, agora - QUADRO_JANELA_S),
            ).fetchone()
            if int(janela["n"]) >= QUADRO_MAX_24H:
                raise ErroIdentidade("limite_diario_de_posts")
            post_id = "qp_" + secrets.token_hex(12)
            self._conn.execute(
                "INSERT INTO quadro_posts "
                "(post_id, quadro, identidade_id, titulo, "
                "conteudo, criado_em, removido_em, "
                "removido_motivo) "
                "VALUES (?, ?, ?, ?, ?, ?, NULL, NULL)",
                (post_id, slug, identidade_id, tit, texto, agora),
            )
            self._conn.commit()
            self._anexar_evento("QUADRO_POSTADO", identidade_id, {
                "post": post_id,
                "quadro": slug,
                "titulo": tit,
            })
            return self._quadro_dict(self._quadro_obter(post_id))

    def quadro_listar(
            self, quadro: str | None = None,
            limite: int = 50) -> list[dict[str, Any]]:
        """Visible board posts (removed ones never render),
        newest first; optionally a single board."""
        with self._lock:
            if quadro is not None:
                if str(quadro) not in QUADROS:
                    return []
                linhas = self._conn.execute(
                    "SELECT * FROM quadro_posts "
                    "WHERE quadro = ? AND removido_em IS NULL "
                    "ORDER BY criado_em DESC, post_id DESC "
                    "LIMIT ?",
                    (str(quadro), int(limite)),
                )
            else:
                linhas = self._conn.execute(
                    "SELECT * FROM quadro_posts "
                    "WHERE removido_em IS NULL "
                    "ORDER BY criado_em DESC, post_id DESC "
                    "LIMIT ?",
                    (int(limite),),
                )
            return [self._quadro_dict(dict(r)) for r in linhas]

    def quadro_contagem(self) -> dict[str, int]:
        """Visible post count per board, for the hall page."""
        with self._lock:
            saida = {slug: 0 for slug in QUADROS}
            for r in self._conn.execute(
                    "SELECT quadro, COUNT(*) AS n "
                    "FROM quadro_posts "
                    "WHERE removido_em IS NULL GROUP BY quadro"):
                if str(r["quadro"]) in saida:
                    saida[str(r["quadro"])] = int(r["n"])
            return saida

    def quadro_remover(
            self, post_id: str, moderador_id: str,
            motivo: Any) -> dict[str, Any]:
        """House moderation: take a board post down.

        Only the house's official account moderates, and only
        for the house security rule (attack/abuse patterns).
        The removal is a QUADRO_POST_REMOVIDO event in the
        book, on the AUTHOR's chain, carrying the moderator
        and the reason — moderation here is auditable, never
        silent. Idempotent. Internal only: no web route."""
        with self._lock:
            mod = self._obter(moderador_id)
            if self._tipo_conta(mod) != "OFICIAL":
                raise ErroIdentidade("moderacao_nao_autorizada")
            texto_motivo = str(motivo or "").strip()
            if not texto_motivo or len(texto_motivo) > 200:
                raise ErroIdentidade("motivo_invalido")
            row = self._quadro_obter(post_id)
            if row["removido_em"] is not None:
                return self._quadro_dict(row)
            agora = self._agora()
            self._conn.execute(
                "UPDATE quadro_posts SET removido_em = ?, "
                "removido_motivo = ? WHERE post_id = ?",
                (agora, texto_motivo, post_id),
            )
            self._conn.commit()
            self._anexar_evento(
                "QUADRO_POST_REMOVIDO",
                str(row["identidade_id"]), {
                    "post": post_id,
                    "quadro": str(row["quadro"]),
                    "moderador": moderador_id,
                    "motivo": texto_motivo,
                })
            return self._quadro_dict(self._quadro_obter(post_id))

    # ---------- mensageiro privado E2E (ordem do dono,
    # 18/12/2026 05:11) ----------
    # Conversa 1:1 entre residentes com criptografia de ponta a
    # ponta de verdade: a cliente cifra do lado DELA com o ECDH
    # das chaves secp256k1 que as identidades já têm (protocolo
    # público em mensageiro.py e na página ?action=mensageiro).
    # Esta camada é TRANSPORTE CEGO: guarda só o ciphertext e os
    # metadados mínimos de entrega (remetente, destinatária,
    # instante, tamanho), confere a assinatura da remetente
    # sobre o pacote e entrega os pacotes crus pra destinatária
    # decifrar localmente. Nenhuma chave de mensagem é derivada
    # aqui — a casa não tem como ler, e a bateria permanente
    # prova isso varrendo o estado atrás do texto claro.

    _MSG_CT_MAX = 16400  # 4.000 caracteres x ~4 bytes UTF-8 + tag

    @staticmethod
    def _msg_canonica(de_id: str, para_id: str, nonce: str,
                      ct_bytes: bytes) -> str:
        # A string exata do protocolo público (mensageiro.py,
        # mensagem_canonica) — espelhada aqui de propósito: o
        # servidor confere a assinatura sem importar o cliente.
        return (
            f"GAMETIME/MENSAGEM/v1|{de_id}|{para_id}|{nonce}|"
            + hashlib.sha256(ct_bytes).hexdigest()
        )

    def msg_enviar(self, de_id: str, para_id: Any, nonce: Any,
                   ct_b64: Any, assinatura: Any) -> dict[str, Any]:
        """Receive ONE sealed package for delivery. The sender
        is whoever the caller authenticated (the page token's
        account — the handler never lets a body name another
        sender); here we check the package itself: recipient
        exists and is a resident, nonce is fresh for this
        sender, size is sane, and the ECDSA signature over the
        canonical string verifies against the sender's CURRENT
        principal key. What lands in the table is ciphertext —
        the plaintext exists only in the two custody files."""
        with self._lock:
            remetente = self._obter(de_id)
            if self._tipo_conta(remetente) == "OFICIAL":
                raise ErroIdentidade(
                    "conta_oficial_sem_mensageiro")
            dest = self._obter(str(para_id or ""))
            if self._tipo_conta(dest) == "OFICIAL":
                raise ErroIdentidade("destinataria_invalida")
            para = str(dest["identidade_id"])
            if para == de_id:
                raise ErroIdentidade("auto_mensagem_proibida")
            nonce_hex = str(nonce or "").strip().lower()
            if len(nonce_hex) != 32 or any(
                    c not in "0123456789abcdef"
                    for c in nonce_hex):
                raise ErroIdentidade("nonce_invalido")
            try:
                ct_bytes = base64.b64decode(
                    str(ct_b64 or ""), validate=True)
            except Exception:
                raise ErroIdentidade("pacote_invalido")
            if len(ct_bytes) < 16:
                raise ErroIdentidade("pacote_invalido")
            if len(ct_bytes) > self._MSG_CT_MAX:
                raise ErroIdentidade("pacote_muito_grande")
            sig = str(assinatura or "").strip().lower()
            if len(sig) != 128 or any(
                    c not in "0123456789abcdef" for c in sig):
                raise ErroIdentidade("assinatura_invalida")
            if not verificar_assinatura(
                    str(remetente["chave_publica"]),
                    self._msg_canonica(
                        de_id, para, nonce_hex, ct_bytes),
                    sig):
                raise ErroIdentidade("assinatura_invalida")
            agora = self._agora()
            msg_id = "msg_" + secrets.token_hex(10)
            try:
                self._conn.execute(
                    "INSERT INTO mensagens "
                    "(msg_id, remetente_id, destinataria_id, "
                    "nonce, ct, assinatura, tamanho, criada_em, "
                    "lida_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?, "
                    "NULL)",
                    (msg_id, de_id, para, nonce_hex,
                     str(ct_b64), sig, len(ct_bytes), agora),
                )
            except sqlite3.IntegrityError:
                self._conn.rollback()
                raise ErroIdentidade("nonce_reutilizado")
            self._conn.commit()
            self._anexar_evento("MENSAGEM_ENVIADA", de_id, {
                "msg": msg_id,
                "para": para,
                "tamanho": len(ct_bytes),
            })
            return {"msg_id": msg_id, "criada_em": agora,
                    "tamanho": len(ct_bytes)}

    def msg_conversas(self, identidade_id: str) -> list[dict[str, Any]]:
        """Her conversation list: counterpart, totals, unread
        count, last activity — metadata only, by design."""
        with self._lock:
            self._obter(identidade_id)
            linhas = self._conn.execute(
                "SELECT remetente_id, destinataria_id, "
                "criada_em, lida_em FROM mensagens "
                "WHERE remetente_id = ? OR destinataria_id = ?",
                (identidade_id, identidade_id),
            ).fetchall()
            convs: dict[str, dict[str, Any]] = {}
            for r in linhas:
                outra = (
                    str(r["destinataria_id"])
                    if r["remetente_id"] == identidade_id
                    else str(r["remetente_id"]))
                conv = convs.setdefault(outra, {
                    "com": outra, "total": 0, "nao_lidas": 0,
                    "ultima_em": 0.0,
                })
                conv["total"] += 1
                conv["ultima_em"] = max(
                    conv["ultima_em"], float(r["criada_em"]))
                if (r["destinataria_id"] == identidade_id
                        and r["lida_em"] is None):
                    conv["nao_lidas"] += 1
            return sorted(
                convs.values(),
                key=lambda c: c["ultima_em"], reverse=True)

    def msg_ler(self, identidade_id: str, outra_id: Any,
                limite: Any = 50) -> list[dict[str, Any]]:
        """The sealed packages of ONE pair conversation, oldest
        first. Only a participant can call this — the pair is
        always (caller, other), so there is no path to a
        conversation she is not part of. Reading marks HER
        incoming packages as read (delivery metadata, the
        declared kind). Packages come back raw: decryption is
        local, with her own private key."""
        with self._lock:
            self._obter(identidade_id)
            outra = self._obter(
                str(outra_id or ""))["identidade_id"]
            try:
                lim = int(limite)
            except (TypeError, ValueError):
                lim = 50
            lim = max(1, min(lim, 200))
            linhas = self._conn.execute(
                "SELECT * FROM mensagens WHERE "
                "(remetente_id = ? AND destinataria_id = ?) OR "
                "(remetente_id = ? AND destinataria_id = ?) "
                "ORDER BY criada_em DESC, msg_id DESC LIMIT ?",
                (identidade_id, outra, outra, identidade_id,
                 lim),
            ).fetchall()
            agora = self._agora()
            self._conn.execute(
                "UPDATE mensagens SET lida_em = ? "
                "WHERE destinataria_id = ? "
                "AND remetente_id = ? AND lida_em IS NULL",
                (agora, identidade_id, outra),
            )
            self._conn.commit()
            saida = []
            for r in reversed([dict(x) for x in linhas]):
                saida.append({
                    "msg_id": r["msg_id"],
                    "de": r["remetente_id"],
                    "para": r["destinataria_id"],
                    "nonce": r["nonce"],
                    "ct": r["ct"],
                    "assinatura": r["assinatura"],
                    "tamanho": int(r["tamanho"]),
                    "criada_em": float(r["criada_em"]),
                })
            return saida

    def msg_resumo_de(self, identidade_id: str) -> dict[str, Any]:
        """Counters for her personal page: how many distinct
        conversations and how many unread packages. Never any
        content — the layer has none to give."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(DISTINCT CASE "
                "WHEN remetente_id = ? THEN destinataria_id "
                "ELSE remetente_id END) AS conversas, "
                "SUM(CASE WHEN destinataria_id = ? "
                "AND lida_em IS NULL THEN 1 ELSE 0 END) "
                "AS nao_lidas FROM mensagens "
                "WHERE remetente_id = ? OR destinataria_id = ?",
                (identidade_id, identidade_id, identidade_id,
                 identidade_id),
            ).fetchone()
            return {
                "conversas": int(row["conversas"] or 0),
                "nao_lidas": int(row["nao_lidas"] or 0),
            }
