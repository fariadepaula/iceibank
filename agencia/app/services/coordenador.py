"""Papel de COORDENADOR no 2PC: conduz a transação e decide. No ICEIBank é a
agência que o Bully elegeu como líder."""

import copy
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import requests

from app import config
from app.services import interno
from app.services.falhas import falhar

TIMEOUT_S = 2
INTERVALO_REENTREGA_S = 3
# Namespace fixo: o mesmo (idOrigem, operacaoId) sempre gera o mesmo txId, o
# que torna a transferência idempotente para o cliente que repete o pedido.
_NAMESPACE_TX = uuid.UUID("6f1c3c2e-6a43-4b0e-9a8e-1ce1ba4b0000")


def tx_id_para(id_origem: int, operacao_id: str | None) -> str:
    if not operacao_id:
        return str(uuid.uuid4())
    return str(uuid.uuid5(_NAMESPACE_TX, f"{id_origem}:{operacao_id}"))


class Coordenador:
    def __init__(self, id_agencia: int, relogio, registro, estado, eventos_nuvem=None):
        self.id_agencia = id_agencia
        self.relogio = relogio
        self.registro = registro
        self.estado = estado
        self.eventos_nuvem = eventos_nuvem
        self._reentregando = threading.Lock()

    # --- comunicação com os participantes (sempre fora do lock do estado) ---

    def _pedir_voto(self, tx_id: str, p: dict) -> None:
        try:
            vetor_envio = self.relogio.ao_enviar()
            self.registro.registrar("2PC_PREPARAR_ENVIADO", vetor_envio, {"txId": tx_id, "para": p["agencia"], "operacao": p["operacao"]})
            resposta = interno.post(
                f"{config.url_de(p['agencia'])}/2pc/preparar",
                {"txId": tx_id, "operacao": p["operacao"], "coordenador": self.id_agencia, "vetorEnvio": vetor_envio},
                timeout=TIMEOUT_S,
            )
            resposta.raise_for_status()
            dados = resposta.json()
            self.relogio.ao_receber(dados["vetorEnvio"])
            voto, motivo = dados["voto"], dados.get("motivo")
        except requests.exceptions.RequestException:
            # Sem resposta dentro do prazo conta como voto NAO
            voto, motivo = "NAO", f"Agência {p['agencia']} não respondeu a tempo."
            self.registro.registrar("2PC_VOTO_TIMEOUT", self.relogio.evento_local(), {"txId": tx_id, "agencia": p["agencia"]})
        with self.estado.lock:
            p["voto"], p["motivo"] = voto, motivo

    def _entregar_decisao(self, tx_id: str, decisao: str, p: dict) -> None:
        if p["confirmou"]:
            return
        try:
            vetor_envio = self.relogio.ao_enviar()
            self.registro.registrar("2PC_DECISAO_ENVIADA", vetor_envio, {"txId": tx_id, "para": p["agencia"], "decisao": decisao})
            resposta = interno.post(
                f"{config.url_de(p['agencia'])}/2pc/decidir",
                {"txId": tx_id, "decisao": decisao, "vetorEnvio": vetor_envio},
                timeout=TIMEOUT_S,
            )
            resposta.raise_for_status()
            dados = resposta.json()
            if dados.get("vetorEnvio"):
                self.relogio.ao_receber(dados["vetorEnvio"])
        except requests.exceptions.RequestException:
            return  # participante fora do ar: a reentrega periódica tenta de novo
        with self.estado.lock:
            p["confirmou"] = True

    def _concluir_se_tudo_confirmado(self, coord: dict) -> None:
        with self.estado.lock:
            if coord["estado"] == "DECIDIDA" and all(p["confirmou"] for p in coord["participantes"]):
                coord["estado"] = "CONCLUIDA"
                self.estado.salvar()
                self.registro.registrar("2PC_CONCLUIDA", self.relogio.evento_local(), {"txId": coord["txId"], "decisao": coord["decisao"]})

    @staticmethod
    def _resumo(coord: dict) -> dict:
        motivos = [p["motivo"] for p in coord["participantes"] if p["voto"] not in (None, "SIM") and p["motivo"]]
        if coord["decisao"] == "COMMIT":
            mensagem = "Transferência concluída."
        elif coord["decisao"] == "ABORT":
            mensagem = "Transferência abortada: " + ("; ".join(motivos) or "decisão ABORT.")
        else:
            mensagem = "Transferência em andamento."
        return {
            "txId": coord["txId"],
            "resultado": coord["decisao"] or "EM_ANDAMENTO",
            "motivos": motivos,
            "pendentesDeConfirmacao": [p["agencia"] for p in coord["participantes"] if not p["confirmou"]],
            "mensagem": mensagem,
        }

    # --- o protocolo ---

    def coordenar(self, id_origem: int, id_destino: int, valor: float, operacao_id: str | None = None) -> dict:
        tx_id = tx_id_para(id_origem, operacao_id)
        with self.estado.lock:
            existente = self.estado.coordenacoes.get(tx_id)
            if existente:
                # Cliente repetiu o pedido (mesmo operacaoId): devolve o resultado, não refaz
                return self._resumo(copy.deepcopy(existente))
            coord = {
                "txId": tx_id,
                "estado": "PREPARANDO",
                "decisao": None,
                "idOrigem": id_origem,
                "idDestino": id_destino,
                "valor": valor,
                "participantes": [
                    {
                        "agencia": config.agencia_responsavel(id_origem),
                        "operacao": {"tipo": "DEBITO", "idConta": id_origem, "valor": valor},
                        "voto": None, "motivo": None, "confirmou": False,
                    },
                    {
                        "agencia": config.agencia_responsavel(id_destino),
                        "operacao": {"tipo": "CREDITO", "idConta": id_destino, "valor": valor},
                        "voto": None, "motivo": None, "confirmou": False,
                    },
                ],
            }
            self.estado.coordenacoes[tx_id] = coord
            self.estado.salvar()
        self.registro.registrar("2PC_INICIO", self.relogio.evento_local(), {"txId": tx_id, "idOrigem": id_origem, "idDestino": id_destino, "valor": valor})

        # FASE 1: pergunta a todos, em paralelo, se podem se comprometer
        with ThreadPoolExecutor(max_workers=len(coord["participantes"])) as pool:
            list(pool.map(lambda p: self._pedir_voto(tx_id, p), coord["participantes"]))
        falhar("coordenador-antes-de-decidir")

        # DECISÃO: COMMIT só se TODOS votaram SIM. Gravar a decisão é o ponto sem volta.
        with self.estado.lock:
            coord["decisao"] = "COMMIT" if all(p["voto"] == "SIM" for p in coord["participantes"]) else "ABORT"
            coord["estado"] = "DECIDIDA"
            self.estado.salvar()
        self.registro.registrar(f"2PC_DECISAO_{coord['decisao']}", self.relogio.evento_local(), {"txId": tx_id})
        falhar("coordenador-apos-decidir")
        if self.eventos_nuvem:
            self.eventos_nuvem.publicar_decisao(copy.deepcopy(coord))  # fora do caminho crítico

        # FASE 2: comunica a decisão a todos
        with ThreadPoolExecutor(max_workers=len(coord["participantes"])) as pool:
            list(pool.map(lambda p: self._entregar_decisao(tx_id, coord["decisao"], p), coord["participantes"]))
        self._concluir_se_tudo_confirmado(coord)
        with self.estado.lock:
            return self._resumo(copy.deepcopy(coord))

    def reentregar_pendentes(self) -> None:
        """Reenvia decisões que algum participante ainda não confirmou."""
        if not self._reentregando.acquire(blocking=False):
            return
        try:
            with self.estado.lock:
                decididas = [c for c in self.estado.coordenacoes.values() if c["estado"] == "DECIDIDA"]
            for coord in decididas:
                for p in coord["participantes"]:
                    self._entregar_decisao(coord["txId"], coord["decisao"], p)
                self._concluir_se_tudo_confirmado(coord)
        finally:
            self._reentregando.release()

    def recuperar(self) -> None:
        """Chamado UMA vez, ao subir, antes de aceitar requisições. O que estava
        na fase 1 quando a agência caiu nunca teve decisão: aborto presumido."""
        with self.estado.lock:
            mudou = False
            for coord in self.estado.coordenacoes.values():
                if coord["estado"] == "PREPARANDO":
                    coord["decisao"] = "ABORT"
                    coord["estado"] = "DECIDIDA"
                    mudou = True
                    self.registro.registrar("2PC_ABORTO_PRESUMIDO", self.relogio.evento_local(), {"txId": coord["txId"]})
            if mudou:
                self.estado.salvar()

    def status_de(self, tx_id: str) -> dict:
        """Resposta a um participante em dúvida: "qual foi a decisão?"."""
        with self.estado.lock:
            coord = self.estado.coordenacoes.get(tx_id)
            if not coord:
                return {"decisao": "ABORT", "observacao": "transação desconhecida (aborto presumido)"}
            if coord["decisao"]:
                return {"decisao": coord["decisao"]}
            return {"decisao": "EM_ANDAMENTO"}

    def iniciar_reentrega(self) -> None:
        def laco():
            while True:
                time.sleep(INTERVALO_REENTREGA_S)
                try:
                    self.reentregar_pendentes()
                except Exception as erro:
                    print(f"[2pc] erro na reentrega: {erro!r}")

        threading.Thread(target=laco, name="reentrega-2pc", daemon=True).start()
