"""Funcionalidade adicional do Sprint 4: transferência pelo padrão Saga com
compensação, selecionável com {"modo": "saga"}.

Em vez de travar o dinheiro e decidir tudo de uma vez (2PC), a saga executa
transações LOCAIS em sequência, cada uma já efetivada na hora:

    1. DEBITO na agência da origem
    2. CREDITO na agência do destino
    3. se o crédito for recusado: ESTORNO na origem (a compensação do passo 1)

A líder do Bully orquestra. Cada passo é idempotente por (sagaId, passo), e o
orquestrador só compensa depois de uma resposta DEFINITIVA de recusa. Se uma
agência não responde, o passo fica pendente e é repetido a cada 3 s: como o
participante guarda o resultado de cada passo, repetir nunca aplica duas vezes.
"""

import copy
import threading
import time
import uuid

import requests

from app import config
from app.services import interno
from app.services.armazenamento import saldo_disponivel
from app.services.falhas import falhar

TIMEOUT_S = 2
INTERVALO_RETOMADA_S = 3
FINAIS = {"CONCLUIDA", "COMPENSADA", "FALHOU"}
_NAMESPACE_SAGA = uuid.UUID("0b5d7c51-2f3e-4d55-8c1a-5a6a5a9e0001")


def saga_id_para(id_origem: int, operacao_id: str | None) -> str:
    if not operacao_id:
        return str(uuid.uuid4())
    return str(uuid.uuid5(_NAMESPACE_SAGA, f"{id_origem}:{operacao_id}"))


class ParticipanteSaga:
    """Executa um passo da saga numa conta desta agência, como transação local."""

    def __init__(self, relogio, registro, estado):
        self.relogio = relogio
        self.registro = registro
        self.estado = estado

    def executar(self, saga_id: str, passo: str, id_conta: int, valor: float, vetor_envio: list[int] | None) -> dict:
        if vetor_envio:
            self.relogio.ao_receber(vetor_envio)
        chave = f"{saga_id}:{passo}"
        with self.estado.lock:
            anterior = self.estado.passos_saga.get(chave)
            if anterior:
                # Idempotência: o orquestrador repete o passo quando a resposta se perde
                return {**anterior, "vetorEnvio": self.relogio.ao_enviar()}

            conta = self.estado.contas.get(id_conta)
            motivo = None
            if not conta:
                motivo = f"Conta {id_conta} não encontrada."
            elif passo == "DEBITO" and saldo_disponivel(conta) < valor:
                motivo = "Saldo insuficiente."
            elif passo == "ESTORNO" and not self.estado.passos_saga.get(f"{saga_id}:DEBITO", {}).get("ok"):
                # Só se estorna o que foi debitado aqui
                motivo = "Nada a estornar: o débito desta saga não foi aplicado nesta agência."

            if motivo:
                resultado = {"ok": False, "motivo": motivo}
            else:
                conta["saldo"] += -valor if passo == "DEBITO" else valor
                resultado = {"ok": True}
            self.estado.passos_saga[chave] = {"sagaId": saga_id, "passo": passo, "idConta": id_conta, "valor": valor, **resultado}
            self.estado.salvar()
            tipo = f"SAGA_{passo}_{'APLICADO' if resultado['ok'] else 'RECUSADO'}"
            self.registro.registrar(tipo, self.relogio.evento_local(), {"sagaId": saga_id, "idConta": id_conta, "valor": valor, "motivo": motivo})
        return {**resultado, "vetorEnvio": self.relogio.ao_enviar()}


class OrquestradorSaga:
    def __init__(self, id_agencia: int, relogio, registro, estado, eventos_nuvem=None):
        self.id_agencia = id_agencia
        self.relogio = relogio
        self.registro = registro
        self.estado = estado
        self.eventos_nuvem = eventos_nuvem
        # Impede que a requisição e a retomada periódica avancem a mesma saga juntas
        self._avancando: set[str] = set()
        self._guarda = threading.Lock()

    def _chamar(self, saga: dict, passo: str, id_conta: int) -> dict | None:
        """Devolve a resposta do participante, ou None se ele não respondeu."""
        agencia = config.agencia_responsavel(id_conta)
        vetor_envio = self.relogio.ao_enviar()
        self.registro.registrar("SAGA_PASSO_ENVIADO", vetor_envio, {"sagaId": saga["sagaId"], "passo": passo, "para": agencia})
        try:
            resposta = interno.post(
                f"{config.url_de(agencia)}/saga/passo",
                {"sagaId": saga["sagaId"], "passo": passo, "idConta": id_conta, "valor": saga["valor"], "vetorEnvio": vetor_envio},
                timeout=TIMEOUT_S,
            )
            resposta.raise_for_status()
        except requests.exceptions.RequestException:
            self.registro.registrar("SAGA_PASSO_SEM_RESPOSTA", self.relogio.evento_local(), {"sagaId": saga["sagaId"], "passo": passo, "agencia": agencia})
            return None
        dados = resposta.json()
        self.relogio.ao_receber(dados["vetorEnvio"])
        return dados

    def _mudar(self, saga: dict, novo_estado: str, motivo: str | None = None) -> None:
        with self.estado.lock:
            saga["estado"] = novo_estado
            if motivo:
                saga["motivo"] = motivo
            self.estado.salvar()
        self.registro.registrar(f"SAGA_{novo_estado}", self.relogio.evento_local(), {"sagaId": saga["sagaId"], "motivo": motivo})

    def _avancar(self, saga: dict) -> None:
        """Máquina de estados. Para quando a saga termina ou quando um passo fica
        sem resposta (a retomada periódica continua de onde parou)."""
        with self._guarda:
            if saga["sagaId"] in self._avancando:
                return
            self._avancando.add(saga["sagaId"])
        try:
            while saga["estado"] not in FINAIS:
                if saga["estado"] == "INICIADA":
                    r = self._chamar(saga, "DEBITO", saga["idOrigem"])
                    if r is None:
                        return
                    if r["ok"]:
                        self._mudar(saga, "DEBITADA")
                        falhar("orquestrador-apos-debitar")
                    else:
                        self._mudar(saga, "FALHOU", r["motivo"])  # nada foi feito, nada a compensar
                elif saga["estado"] == "DEBITADA":
                    r = self._chamar(saga, "CREDITO", saga["idDestino"])
                    if r is None:
                        return
                    if r["ok"]:
                        self._mudar(saga, "CONCLUIDA")
                    else:
                        self._mudar(saga, "COMPENSANDO", r["motivo"])
                elif saga["estado"] == "COMPENSANDO":
                    r = self._chamar(saga, "ESTORNO", saga["idOrigem"])
                    if r is None:
                        return
                    # Um estorno recusado só aconteceria com a conta de origem apagada;
                    # a saga fica parada em COMPENSANDO para inspeção, em vez de mentir
                    if not r["ok"]:
                        self.registro.registrar("SAGA_ESTORNO_IMPOSSIVEL", self.relogio.evento_local(), {"sagaId": saga["sagaId"], "motivo": r["motivo"]})
                        return
                    self._mudar(saga, "COMPENSADA")
            self._publicar(saga)
        finally:
            with self._guarda:
                self._avancando.discard(saga["sagaId"])

    def _publicar(self, saga: dict) -> None:
        if self.eventos_nuvem:
            self.eventos_nuvem.publicar_evento(
                tx_id=saga["sagaId"],
                resultado="COMMIT" if saga["estado"] == "CONCLUIDA" else "ABORT",
                id_origem=saga["idOrigem"],
                id_destino=saga["idDestino"],
                valor=saga["valor"],
                protocolo="saga",
            )

    @staticmethod
    def resumo(saga: dict) -> dict:
        mensagens = {
            "CONCLUIDA": "Transferência concluída (saga).",
            "COMPENSADA": f"Transferência desfeita por compensação: {saga.get('motivo')}",
            "FALHOU": f"Transferência não realizada: {saga.get('motivo')}",
        }
        return {
            "sagaId": saga["sagaId"],
            "txId": saga["sagaId"],
            "modo": "saga",
            "resultado": saga["estado"],
            "motivo": saga.get("motivo"),
            "mensagem": mensagens.get(saga["estado"], f"Transferência em andamento (etapa {saga['estado']})."),
        }

    def iniciar(self, id_origem: int, id_destino: int, valor: float, operacao_id: str | None = None) -> dict:
        saga_id = saga_id_para(id_origem, operacao_id)
        with self.estado.lock:
            saga = self.estado.sagas.get(saga_id)
            if saga is None:
                saga = {"sagaId": saga_id, "estado": "INICIADA", "idOrigem": id_origem, "idDestino": id_destino, "valor": valor, "motivo": None}
                self.estado.sagas[saga_id] = saga
                self.estado.salvar()
                nova = True
            else:
                nova = False
        if nova:
            self.registro.registrar("SAGA_INICIO", self.relogio.evento_local(), {"sagaId": saga_id, "idOrigem": id_origem, "idDestino": id_destino, "valor": valor})
        self._avancar(saga)
        with self.estado.lock:
            return self.resumo(copy.deepcopy(saga))

    def retomar_pendentes(self) -> None:
        """Ao subir e a cada 3 s: continua as sagas que pararam no meio
        (agência sem resposta ou orquestrador que caiu)."""
        with self.estado.lock:
            pendentes = [s for s in self.estado.sagas.values() if s["estado"] not in FINAIS]
        for saga in pendentes:
            self._avancar(saga)

    def iniciar_retomada(self) -> None:
        def laco():
            while True:
                try:
                    self.retomar_pendentes()
                except Exception as erro:
                    print(f"[saga] erro na retomada: {erro!r}")
                time.sleep(INTERVALO_RETOMADA_S)

        threading.Thread(target=laco, name="retomada-saga", daemon=True).start()


def status_http_saga(resumo: dict) -> int:
    return {"CONCLUIDA": 200, "COMPENSADA": 422, "FALHOU": 422}.get(resumo["resultado"], 202)
