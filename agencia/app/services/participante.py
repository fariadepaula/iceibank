"""Papel de PARTICIPANTE no 2PC: cada agência envolvida na transferência (a do
débito e a do crédito) responde a "preparar" (fase 1) e "decidir" (fase 2)."""

import threading
import time

import requests

from app import config
from app.services import interno
from app.services.armazenamento import saldo_disponivel
from app.services.falhas import falhar

TIMEOUT_S = 2
INTERVALO_RESOLUCAO_S = 3


class Participante:
    def __init__(self, id_agencia: int, relogio, registro, estado):
        self.id_agencia = id_agencia
        self.relogio = relogio
        self.registro = registro
        self.estado = estado
        self._avisou_bloqueio: set[str] = set()

    def preparar(self, tx_id: str, operacao: dict, coordenador: int, vetor_envio: list[int] | None) -> dict:
        """FASE 1: vota. Só vota SIM se tem certeza de que conseguirá aplicar a
        operação quando o coordenador mandar e, ao votar SIM, grava a promessa em
        disco ANTES de responder."""
        if vetor_envio:
            self.relogio.ao_receber(vetor_envio)

        # O tipo faz parte da chave porque, numa transferência entre contas da
        # MESMA agência, ela participa duas vezes da mesma transação.
        chave = f"{tx_id}:{operacao['tipo']}"
        with self.estado.lock:
            existente = self.estado.participacoes.get(chave)
            if existente:
                # Idempotência: o coordenador pode repetir a pergunta
                voto = "NAO" if existente["estado"] == "ABORTADO" else "SIM"
                return {"voto": voto, "motivo": existente.get("motivo"), "vetorEnvio": self.relogio.ao_enviar()}

            conta = self.estado.contas.get(operacao["idConta"])
            motivo = None
            if not conta:
                motivo = f"Conta {operacao['idConta']} não encontrada."
            elif operacao["tipo"] == "DEBITO" and saldo_disponivel(conta) < operacao["valor"]:
                motivo = "Saldo insuficiente."

            if motivo:
                self.estado.participacoes[chave] = {
                    "txId": tx_id, "coordenador": coordenador, "operacao": operacao, "estado": "ABORTADO", "motivo": motivo,
                }
                self.estado.salvar()
                self.registro.registrar("2PC_VOTO_NAO", self.relogio.evento_local(), {"txId": tx_id, "motivo": motivo})
                return {"voto": "NAO", "motivo": motivo, "vetorEnvio": self.relogio.ao_enviar()}

            if operacao["tipo"] == "DEBITO":
                conta["reservado"] = conta.get("reservado", 0) + operacao["valor"]  # dinheiro "travado"
            self.estado.participacoes[chave] = {
                "txId": tx_id, "coordenador": coordenador, "operacao": operacao, "estado": "PREPARADO",
            }
            self.estado.salvar()  # promessa durável ANTES de responder SIM
            self.registro.registrar("2PC_VOTO_SIM", self.relogio.evento_local(), {"txId": tx_id, "operacao": operacao})
        falhar("participante-apos-votar")  # caiu depois de se comprometer, antes de responder
        return {"voto": "SIM", "vetorEnvio": self.relogio.ao_enviar()}

    def decidir(self, tx_id: str, decisao: str, vetor_envio: list[int] | None = None) -> dict:
        """FASE 2: aplica (COMMIT) ou descarta (ABORT) o que foi preparado.
        Idempotente: só mexe no que ainda está PREPARADO."""
        if vetor_envio:
            self.relogio.ao_receber(vetor_envio)

        with self.estado.lock:
            minhas = [p for p in self.estado.participacoes.values() if p["txId"] == tx_id]
            if not minhas:
                if decisao == "ABORT":
                    return {"ok": True, "vetorEnvio": self.relogio.ao_enviar()}
                return {"erro": "Transação desconhecida por este participante."}

            falhar("participante-antes-de-aplicar")  # caiu com a decisão em mãos, sem aplicá-la
            for p in minhas:
                if p["estado"] != "PREPARADO":
                    continue
                conta = self.estado.contas[p["operacao"]["idConta"]]
                tipo, valor = p["operacao"]["tipo"], p["operacao"]["valor"]
                if decisao == "COMMIT":
                    if tipo == "DEBITO":
                        conta["saldo"] -= valor
                        conta["reservado"] -= valor
                    else:
                        conta["saldo"] += valor
                    p["estado"] = "COMMITADO"
                else:
                    if tipo == "DEBITO":
                        conta["reservado"] -= valor
                    p["estado"] = "ABORTADO"
                self.registro.registrar(f"2PC_{decisao}_APLICADO", self.relogio.evento_local(), {"txId": tx_id, "tipo": tipo, "valor": valor})
            self.estado.salvar()  # saldo, reserva e estado da transação mudam juntos
        return {"ok": True, "vetorEnvio": self.relogio.ao_enviar()}

    def resolver_em_duvida(self) -> None:
        """Quem votou SIM e não recebeu a decisão está "em dúvida": não pode
        decidir sozinho. Só resta perguntar ao coordenador até ter resposta."""
        with self.estado.lock:
            pendentes = {(p["txId"], p["coordenador"]) for p in self.estado.participacoes.values() if p["estado"] == "PREPARADO"}

        for tx_id, coordenador in pendentes:
            # Rede fora do lock: a agência continua atendendo enquanto pergunta
            try:
                resposta = interno.get(f"{config.url_de(coordenador)}/2pc/status/{tx_id}", timeout=TIMEOUT_S)
                resposta.raise_for_status()
                decisao = resposta.json()["decisao"]
            except requests.exceptions.RequestException:
                if tx_id not in self._avisou_bloqueio:
                    self._avisou_bloqueio.add(tx_id)
                    self.registro.registrar(
                        "2PC_BLOQUEADA_AGUARDANDO_COORDENADOR", self.relogio.evento_local(), {"txId": tx_id, "coordenador": coordenador}
                    )
                continue
            if decisao in ("COMMIT", "ABORT"):
                self.registro.registrar("2PC_RESOLVIDA_POR_CONSULTA", self.relogio.evento_local(), {"txId": tx_id, "decisao": decisao})
                self.decidir(tx_id, decisao)
                self._avisou_bloqueio.discard(tx_id)

    def iniciar_resolucao(self) -> None:
        def laco():
            while True:
                try:
                    self.resolver_em_duvida()
                except Exception as erro:  # a resolução não pode morrer por um erro pontual
                    print(f"[2pc] erro na resolução de dúvida: {erro!r}")
                time.sleep(INTERVALO_RESOLUCAO_S)

        threading.Thread(target=laco, name="resolucao-2pc", daemon=True).start()
