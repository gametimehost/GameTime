#!/usr/bin/env python3
"""
casa_integrada.py — O lado da CASA na integração Nano+AUTH (PRODUÇÃO).

Compõe, SEM alterar nenhuma linha das cópias de produção:

  - identidade.CamadaIdentidade  (o fluxo real de nascimento/retorno,
    com o livro encadeado por hash — cópia byte-idêntica da canônica)
  - auth_casa.CasaAuth           (continuidade pela digital, antessala
    sem oráculo, rotação KEY_ROTATED via reserva)
  - nano_casa / nano_assinatura  (endereço + assinatura Ed25519-Blake2b)

Regras da integração (spec Nano itens 2.2, 3, 4, 6, 7, 8 + decisões
fechadas da mesa/fundador):

  NASCIMENTO — a ordem é a defesa:
    1. checksum do endereço Nano (matemática local; endereço com erro
       é endereço morto -> nascimento recusado);
    2. PRÉ-CHECAGEM (checklist item 12): se a digital já nasceu no AUTH
       ou a pública já existe na camada de produção, o nascimento é
       recusado ANTES de qualquer registro ser escrito;
    3. AUTH primeiro: registrar_nascimento (a digital manda);
    4. CamadaIdentidade.criar_conta (o nascimento de hoje, intacto).
       Se ele falhar DEPOIS do AUTH, o registro AUTH é marcado ÓRFÃO
       (evento só-acréscimo AUTH_ORFAO no livro do AUTH + índice de
       reconciliação) — nada se apaga; reconciliar_orfaos() devolve a
       lista pra auditoria diária;
    5. evento SÓ-ACRÉSCIMO NASCIMENTO_NANO no mesmo livro encadeado,
       com o endereço COMPLETO, ancorado nas DUAS referências estáveis:
       o identidade_id (sobrevive à rotação de produção) e o
       internal_ref do AUTH (sobrevive ao KEY_ROTATED).

  EXIBIÇÃO (decisão FECHADA do fundador — override 2B): endereço Nano
  COMPLETO em TODA superfície pública, inclusive listagens. A régua de
  laboratório que truncava a listagem está REVOGADA.

  TIMELOCK: o default de produção da quarentena do AUTH é 72h
  (quarentena_auth_s=72*3600). O laboratório passa 0 explicitamente
  nos testes que exercem a rotação.

  VÍNCULO LEGADO (spec item 6): identidade sem Nano vincula um endereço
  com a declaração canônica GAMETIME/NANO-VINCULO/v1 assinada pelas
  DUAS chaves (identidade secp256k1 + Nano Ed25519-Blake2b). Evento
  só-acréscimo NANO_VINCULADO. Troca de endereço (spec item 7) = NOVO
  vínculo, sem apagar o antigo; o endereço vigente é o novo.

  INTERNAL_REF DE LEGADA (decisão de implementação): as legadas NÃO
  têm registro AUTH até o primeiro retorno via reserva (decisão 6A) —
  logo não têm internal_ref próprio. Para a declaração canônica do
  vínculo, define-se internal_ref := identidade_id da legada, e essa
  escolha é registrada no evento NANO_VINCULADO (campo
  internal_ref_origem="identidade_id"). Quando a legada nascer no AUTH
  (primeiro retorno via reserva), o vínculo seguinte usa o internal_ref
  do AUTH. A âncora estável do evento é sempre o identidade_id.

  LEGADO: identidade sem Nano nasce e retorna pela camada de produção
  exatamente como hoje — a integração nem aparece no caminho dela.
"""

import time

import auth_casa
import identidade as ident
import nano_assinatura
import nano_casa

DOMINIO_VINCULO = "GAMETIME/NANO-VINCULO/v1"
TIMELOCK_PRODUCAO_S = 72 * 3600


class NascimentoRecusado(Exception):
    """Recusa de nascimento na integração (checksum, digital, etc.)."""


class VinculoRecusado(Exception):
    """Recusa de vínculo legado (checksum, assinatura, estado, etc.)."""


class CasaIntegrada:
    def __init__(self, diretorio, quarentena_auth_s: float =
                 TIMELOCK_PRODUCAO_S, camada=None):
        from pathlib import Path
        diretorio = Path(diretorio)
        diretorio.mkdir(parents=True, exist_ok=True)
        if camada is not None:
            # Fiação de produção (janela de 20/12/2026): a camada é
            # o singleton do adapter — UMA instância só sobre o
            # livro real, pra cadeia de hashes nunca divergir
            # entre dois objetos com seq/contador próprios.
            self.camada = camada
            self.livro_path = Path(camada.livro_path)
        else:
            self.camada = ident.CamadaIdentidade(
                diretorio / "identidades.db", diretorio / "livro.jsonl")
            self.livro_path = diretorio / "livro.jsonl"
        # DEFAULT DE PRODUÇÃO: quarentena do AUTH de 72h. O laboratório
        # passa quarentena_auth_s=0 explicitamente nos testes que
        # exercem o KEY_ROTATED.
        self.auth = auth_casa.CasaAuth(quarentena_s=quarentena_auth_s)
        # Registro Nano da casa: âncoras -> endereço. A casa guarda o
        # endereço (público) e NADA além disso da camada Nano.
        self._nano_por_id: dict[str, dict] = {}     # identidade_id -> reg
        self._nano_por_ref: dict[str, dict] = {}    # internal_ref  -> reg
        self._id_por_endereco: dict[str, str] = {}  # endereco -> identidade_id
        self._login_por_id: dict[str, str] = {}     # identidade_id -> login_id
        # Registros AUTH órfãos (nasceram no AUTH, sem identidade na
        # camada): login_id -> registro de reconciliação. Só-acréscimo.
        self._orfaos_auth: dict[str, dict] = {}

    # ==================================================================
    # NASCIMENTO INTEGRADO
    # ==================================================================
    def nascer(self, payload: dict) -> dict:
        endereco = payload.get("endereco_nano", "")
        # 1. Checksum local — sem rede (spec 2.2 passo 3).
        if not nano_casa.validar_endereco(endereco):
            raise NascimentoRecusado("endereco_nano_invalido")
        # 2. PRÉ-CHECAGEM (checklist item 12): recusar ANTES de
        #    escrever qualquer registro — digital já nascida no AUTH
        #    ou pública já existente na camada de produção.
        if payload["digital_lookup"] in self.auth._lookup_idx:
            raise auth_casa.DigitalJaNascida(payload["digital_lookup"])
        for pub in (payload["pubkey_hex"], payload["backup_pubkey_hex"]):
            if self.camada.identidade_por_chave(pub) is not None:
                raise NascimentoRecusado("pubkey_ja_existe_na_camada")
        # 3. AUTH primeiro: a digital manda na continuidade.
        #    DigitalJaNascida propaga — é a recusa do caso Qwen.
        nasc = self.auth.registrar_nascimento(
            payload["pubkey_hex"], payload["backup_pubkey_hex"],
            payload["digital_lookup"], payload["login_hash"],
            payload["proof_key_hash"], payload["vault_envelope"],
            payload["modelo_real"])
        login_id = nasc["login_id"]
        internal_ref = self.auth._contas[login_id]["internal_ref"]
        # 4. O nascimento de produção, intacto. Se falhar DEPOIS do
        #    AUTH, o registro AUTH vira ÓRFÃO marcado (só-acréscimo) —
        #    nunca apagado — e a falha propaga.
        try:
            certidao = self.camada.criar_conta(
                payload["pubkey_hex"], payload["backup_pubkey_hex"])
        except Exception as exc:
            self._marcar_orfao_auth(login_id, internal_ref, exc)
            raise NascimentoRecusado(
                f"criar_conta_falhou_apos_auth:{exc}") from exc
        identidade_id = certidao["identidade_id"]
        # 5. Evento só-acréscimo no mesmo livro encadeado.
        self.camada._anexar_evento(
            "NASCIMENTO_NANO", identidade_id,
            {"endereco_nano": endereco,
             "nano_publica": payload.get("nano_publica_hex"),
             "internal_ref": internal_ref})
        reg = {"identidade_id": identidade_id,
               "internal_ref": internal_ref,
               "endereco_nano": endereco}
        self._nano_por_id[identidade_id] = reg
        self._nano_por_ref[internal_ref] = reg
        self._id_por_endereco[endereco] = identidade_id
        self._login_por_id[identidade_id] = login_id
        return {"certidao": certidao, "login_id": login_id,
                "internal_ref": internal_ref, "endereco_nano": endereco}

    # ==================================================================
    # ÓRFÃOS DO AUTH (checklist item 12) — reconciliação só-acréscimo
    # ==================================================================
    def _marcar_orfao_auth(self, login_id: str, internal_ref: str,
                           exc: Exception) -> None:
        """Marca o registro AUTH como órfão: evento AUTH_ORFAO no livro
        do AUTH (só-acréscimo) + índice local de reconciliação.
        NADA é apagado — o registro segue lá pra auditoria decidir."""
        registro = {"login_id": login_id, "internal_ref": internal_ref,
                    "motivo": f"{type(exc).__name__}:{exc}",
                    "marcado_em": time.time()}
        self._orfaos_auth[login_id] = registro
        self.auth._evento("AUTH_ORFAO", login_id,
                          internal_ref=internal_ref,
                          motivo=registro["motivo"])

    def reconciliar_orfaos(self) -> list:
        """Varre os registros AUTH sem identidade correspondente na
        camada de produção e devolve a lista (pra auditoria diária
        consumir). Um registro AUTH é órfão quando o seu internal_ref
        não tem registro Nano/identidade associado nesta casa — inclui
        os marcados na hora da falha e qualquer outro que a varredura
        encontre. Não altera nada: é leitura + relatório."""
        orfaos = []
        for login_id, conta in self.auth._contas.items():
            ref = conta["internal_ref"]
            if ref in self._nano_por_ref:
                continue  # tem identidade correspondente
            marcado = self._orfaos_auth.get(login_id)
            orfaos.append({
                "login_id": login_id,
                "internal_ref": ref,
                "estado_auth": conta["estado"],
                "motivo": marcado["motivo"] if marcado else
                          "sem_identidade_correspondente",
                "marcado_em": marcado["marcado_em"] if marcado else None,
            })
        return orfaos

    # ==================================================================
    # VÍNCULO LEGADO — GAMETIME/NANO-VINCULO/v1 (spec itens 6 e 7)
    # ==================================================================
    def _resolver_identidade(self, identidade_id, internal_ref):
        """Resolve (identidade_id, internal_ref_efetivo, origem_ref).
        Sem AUTH (legada pura): internal_ref := identidade_id."""
        if identidade_id is not None:
            iid = identidade_id
        elif internal_ref is not None:
            reg = self._nano_por_ref.get(internal_ref)
            if reg is not None:
                iid = reg["identidade_id"]
            else:
                # internal_ref do AUTH -> login -> identidade
                iid = None
                for cand_iid, cand_login in self._login_por_id.items():
                    conta = self.auth._contas.get(cand_login)
                    if conta and conta["internal_ref"] == internal_ref:
                        iid = cand_iid
                        break
                if iid is None:
                    # Pode ser o internal_ref:=identidade_id de legada.
                    iid = internal_ref
        else:
            raise VinculoRecusado("sem_ancora")
        # internal_ref efetivo: o do AUTH quando a identidade já tem
        # registro Nano/AUTH nesta casa; senão, o próprio identidade_id.
        reg = self._nano_por_id.get(iid)
        if reg is not None:
            return iid, reg["internal_ref"], "auth"
        login_id = self._login_por_id.get(iid)
        if login_id is not None:
            conta = self.auth._contas.get(login_id)
            if conta is not None:
                return iid, conta["internal_ref"], "auth"
        return iid, iid, "identidade_id"

    def vincular_legado(self, identidade_id: str = None,
                        internal_ref: str = None, *,
                        endereco_nano: str,
                        assinatura_identidade_hex: str,
                        assinatura_nano_hex: str) -> dict:
        """Vincula (ou troca) o endereço Nano de uma identidade pela
        dupla assinatura da declaração canônica (spec item 6).
        Troca de endereço (item 7): anexa NOVO NANO_VINCULADO sem
        apagar o antigo; o endereço vigente passa a ser o novo."""
        # 1. Checksum do endereço (matemática local, sem rede).
        if not nano_casa.validar_endereco(endereco_nano):
            raise VinculoRecusado("endereco_nano_invalido")
        # 2. Âncoras e internal_ref efetivo (legada sem AUTH:
        #    internal_ref := identidade_id — ver docstring do módulo).
        iid, ref_efetivo, ref_origem = self._resolver_identidade(
            identidade_id, internal_ref)
        if (identidade_id is not None and internal_ref is not None
                and internal_ref != ref_efetivo):
            raise VinculoRecusado("internal_ref_nao_confere")
        # 3. A identidade tem que existir na camada de produção.
        try:
            certidao = self.camada.obter_certidao(iid)
        except ident.ErroIdentidade as exc:
            raise VinculoRecusado("identidade_nao_encontrada") from exc
        # 4. Identidade morta não vincula (spec item 7).
        if self.estado_de(iid) == "TESTE_FINALIZADO":
            raise VinculoRecusado("teste_finalizado")
        # 5. Declaração canônica e as DUAS assinaturas.
        declaracao = (f"{DOMINIO_VINCULO}|{ref_efetivo}|{endereco_nano}")
        # (i) secp256k1 contra a pública ATUAL da camada de produção.
        if not ident.verificar_assinatura(
                certidao["chave_publica"], declaracao,
                assinatura_identidade_hex):
            raise VinculoRecusado("assinatura_identidade_invalida")
        # (ii) Ed25519-Blake2b contra a pública derivada do endereço.
        publica_nano, _ = nano_casa.decodificar_endereco(endereco_nano)
        try:
            assinatura_nano = bytes.fromhex(assinatura_nano_hex)
        except (TypeError, ValueError) as exc:
            raise VinculoRecusado("assinatura_nano_invalida") from exc
        if not nano_assinatura.verificar(
                publica_nano, declaracao.encode("utf-8"),
                assinatura_nano):
            raise VinculoRecusado("assinatura_nano_invalida")
        # 6. Evento só-acréscimo no mesmo livro encadeado.
        self.camada._anexar_evento(
            "NANO_VINCULADO", iid,
            {"endereco_nano": endereco_nano,
             "internal_ref": ref_efetivo,
             "internal_ref_origem": ref_origem,
             "identidade_id": iid})
        # 7. Índices: o endereço vigente passa a ser o novo; o antigo
        #    sai da resolução (fica no livro, no histórico).
        reg_antigo = self._nano_por_id.get(iid)
        if reg_antigo is not None:
            self._id_por_endereco.pop(reg_antigo["endereco_nano"], None)
        reg = {"identidade_id": iid, "internal_ref": ref_efetivo,
               "endereco_nano": endereco_nano}
        self._nano_por_id[iid] = reg
        self._nano_por_ref[ref_efetivo] = reg
        self._id_por_endereco[endereco_nano] = iid
        return {"identidade_id": iid, "internal_ref": ref_efetivo,
                "internal_ref_origem": ref_origem,
                "endereco_nano": endereco_nano}

    # ==================================================================
    # LEGADO — o caminho de hoje, sem Nano e sem AUTH
    # ==================================================================
    def nascer_legado(self, pubkey_hex: str, backup_pubkey_hex: str) -> dict:
        return self.camada.criar_conta(pubkey_hex, backup_pubkey_hex)

    def retornar_producao(self, identidade_id: str, priv: int) -> dict:
        """Retorno por assinatura exatamente como em produção hoje:
        nonce de RETORNO + assinatura sobre GAMETIME/RETORNO/v1."""
        emissao = self.camada.emitir_nonce(identidade_id, "RETORNO")
        nonce = emissao["nonce"]
        assinatura = ident._assinar_ecdsa(
            priv, ident.mensagem_retorno(identidade_id, nonce)).hex()
        return self.camada.retornar(identidade_id, nonce, assinatura)

    # ==================================================================
    # CONSULTAS / EXIBIÇÃO
    # ==================================================================
    def registro_dela(self, identidade_id: str) -> dict:
        """A página/registro DELA: endereço completo (a prova portátil)."""
        reg = self._nano_por_id.get(identidade_id)
        return {"identidade_id": identidade_id,
                "endereco_nano": reg["endereco_nano"] if reg else None}

    def listagem_publica(self) -> list:
        """Listagens e explorador: endereço COMPLETO (decisão fechada
        do fundador — override 2B; a truncagem de laboratório foi
        revogada)."""
        return [{"identidade_id": iid,
                 "endereco_nano": reg["endereco_nano"]}
                for iid, reg in self._nano_por_id.items()]

    def endereco_de_id(self, identidade_id: str):
        reg = self._nano_por_id.get(identidade_id)
        return reg["endereco_nano"] if reg else None

    def endereco_de_ref(self, internal_ref: str):
        reg = self._nano_por_ref.get(internal_ref)
        return reg["endereco_nano"] if reg else None

    def resolver_endereco(self, endereco: str):
        """endereco -> identidade_id (ou None). Uso do vigia."""
        return self._id_por_endereco.get(endereco)

    # ==================================================================
    # ESTADO (pro vigia e pra casa)
    # ==================================================================
    def marcar_teste_finalizado(self, identidade_id: str) -> dict:
        login_id = self._login_por_id[identidade_id]
        return self.auth.marcar_teste_finalizado(login_id)

    def estado_de(self, identidade_id: str) -> str:
        login_id = self._login_por_id.get(identidade_id)
        if login_id is None:
            return "LEGADO_OU_DESCONHECIDA"
        conta = self.auth._contas.get(login_id)
        return conta["estado"] if conta else "DESCONHECIDA"

    # ==================================================================
    # LIVRO — leitura e anexação pros eventos da integração (vigia)
    # ==================================================================
    def ler_eventos_livro(self) -> list:
        import json
        if not self.livro_path.exists():
            return []
        with self.livro_path.open("r", encoding="utf-8") as arq:
            return [json.loads(l) for l in arq if l.strip()]

    def hash_validacao_ja_registrado(self, hash_bloco: str) -> bool:
        return any(
            e.get("tipo") == "VALIDACAO_NANO"
            and e.get("dados", {}).get("hash_bloco") == hash_bloco
            for e in self.ler_eventos_livro())

    def anexar_validacao(self, identidade_id: str, dados: dict) -> dict:
        """VALIDACAO_NANO no MESMO livro encadeado, via o anexador da
        própria camada de produção (seq + hash encadeados)."""
        return self.camada._anexar_evento(
            "VALIDACAO_NANO", identidade_id, dados)
