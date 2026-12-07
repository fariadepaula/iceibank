"""Composição da agência: cria cada serviço uma única vez por processo e o
entrega às rotas via Depends, em vez de pendurar estado em request.app.state.
Em teste, troque qualquer um com app.dependency_overrides."""

import os
from functools import lru_cache

from app import config
from app.services.agencia import Agencia
from app.services.bully import ServicoBully
from app.services.coordenador import Coordenador
from app.services.eventos_nuvem import EventosNuvem
from app.services.participante import Participante
from app.services.saga import OrquestradorSaga, ParticipanteSaga


@lru_cache
def obter_agencia() -> Agencia:
    id_agencia = int(os.getenv("AGENCIA_ID", "0"))
    if not any(a["id"] == id_agencia for a in config.AGENCIAS):
        raise SystemExit(f"Agência {id_agencia} não configurada em config.py")
    if not config.TOKEN_INTERNO:
        raise SystemExit("Defina TOKEN_INTERNO (segredo compartilhado entre as agências).")
    return Agencia(id_agencia)


@lru_cache
def obter_bully() -> ServicoBully:
    agencia = obter_agencia()
    return ServicoBully(agencia.id, agencia.relogio, agencia.registro)


@lru_cache
def obter_participante() -> Participante:
    agencia = obter_agencia()
    return Participante(agencia.id, agencia.relogio, agencia.registro, agencia.estado)


@lru_cache
def obter_eventos_nuvem() -> EventosNuvem:
    agencia = obter_agencia()
    return EventosNuvem(agencia.id, agencia.relogio, agencia.registro)


@lru_cache
def obter_coordenador() -> Coordenador:
    agencia = obter_agencia()
    return Coordenador(agencia.id, agencia.relogio, agencia.registro, agencia.estado, obter_eventos_nuvem())


@lru_cache
def obter_participante_saga() -> ParticipanteSaga:
    agencia = obter_agencia()
    return ParticipanteSaga(agencia.relogio, agencia.registro, agencia.estado)


@lru_cache
def obter_orquestrador_saga() -> OrquestradorSaga:
    agencia = obter_agencia()
    return OrquestradorSaga(agencia.id, agencia.relogio, agencia.registro, agencia.estado, obter_eventos_nuvem())
