"""Injeção de falhas para os testes da Parte D: derruba o processo num ponto
exato do protocolo, UMA única vez. Um arquivo marcador no volume impede que a
agência caia de novo a cada reinício do Docker (o que viraria um loop de quedas).

Uso: FALHA_2PC=participante-apos-votar. Para repetir, apague DATA_DIR/falha-*."""

import os
from datetime import datetime, timezone

from app import config

PONTOS = {
    "participante-apos-votar",
    "participante-antes-de-aplicar",
    "coordenador-antes-de-decidir",
    "coordenador-apos-decidir",
    # Saga (funcionalidade adicional)
    "orquestrador-apos-debitar",
}


def falhar(ponto: str) -> None:
    assert ponto in PONTOS, ponto
    if os.getenv("FALHA_2PC") != ponto:
        return
    id_agencia = os.getenv("AGENCIA_ID", "0")
    marcador = config.DATA_DIR / f"falha-{id_agencia}-{ponto}.consumida"
    if marcador.exists():
        return
    marcador.write_text(datetime.now(timezone.utc).isoformat())
    print(f"[FALHA INJETADA] {ponto}: derrubando a agência {id_agencia} agora", flush=True)
    # _exit e não sys.exit: derruba o processo inteiro na hora, sem deixar o
    # uvicorn terminar a requisição nem rodar handlers de encerramento
    os._exit(1)
