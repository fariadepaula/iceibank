"""Publica no SNS (no LocalStack, ou na AWS real) o resultado de cada
transferência decidida. Notificação de "melhor esforço", FORA do caminho
crítico do 2PC: se a nuvem estiver fora do ar, a transferência não é afetada;
só o comprovante deixa de ser gerado.

Só fica ativa com SNS_TOPIC_ARN definido. O endpoint vem de AWS_ENDPOINT_URL
(ex.: http://localstack:4566), lido pelo próprio boto3."""

import json
import os
import threading
from datetime import datetime, timezone

TOPICO = os.getenv("SNS_TOPIC_ARN", "")


class EventosNuvem:
    def __init__(self, id_agencia: int, relogio, registro):
        self.id_agencia = id_agencia
        self.relogio = relogio
        self.registro = registro
        self._cliente = None
        if TOPICO:
            import boto3
            from botocore.config import Config

            # Timeout curto e sem novas tentativas: a nuvem nunca segura o 2PC
            self._cliente = boto3.client(
                "sns", config=Config(connect_timeout=2, read_timeout=2, retries={"max_attempts": 1})
            )

    def publicar_decisao(self, coord: dict) -> None:
        """Chamado pela coordenadora do 2PC logo depois de gravar a decisão."""
        debito = next(p["operacao"] for p in coord["participantes"] if p["operacao"]["tipo"] == "DEBITO")
        credito = next(p["operacao"] for p in coord["participantes"] if p["operacao"]["tipo"] == "CREDITO")
        self.publicar_evento(coord["txId"], coord["decisao"], debito["idConta"], credito["idConta"], debito["valor"], "2pc")

    def publicar_evento(self, tx_id: str, resultado: str, id_origem: int, id_destino: int, valor: float, protocolo: str) -> None:
        if not self._cliente:
            return
        evento = {
            "txId": tx_id,
            "resultado": resultado,  # COMMIT ou ABORT
            "idOrigem": id_origem,
            "idDestino": id_destino,
            "valor": valor,
            "protocolo": protocolo,
            "coordenador": self.id_agencia,
            "decididaEm": datetime.now(timezone.utc).isoformat(),
        }
        # Em outra thread: o protocolo segue sem esperar a nuvem
        threading.Thread(target=self._enviar, args=(evento,), daemon=True).start()

    def _enviar(self, evento: dict) -> None:
        try:
            self._cliente.publish(TopicArn=TOPICO, Message=json.dumps(evento))
            self.registro.registrar("NUVEM_EVENTO_PUBLICADO", self.relogio.evento_local(), {"txId": evento["txId"]})
        except Exception as erro:  # botocore tem muitas classes de erro; qualquer uma é "falhou"
            self.registro.registrar(
                "NUVEM_PUBLICACAO_FALHOU", self.relogio.evento_local(), {"txId": evento["txId"], "erro": type(erro).__name__}
            )
