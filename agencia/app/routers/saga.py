"""Rotas internas da Saga (funcionalidade adicional): só outras agências."""

import copy
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.dependencias import obter_agencia, obter_bully, obter_orquestrador_saga, obter_participante_saga
from app.services.agencia import Agencia
from app.services.bully import ServicoBully
from app.services.interno import exigir_token_interno
from app.services.saga import OrquestradorSaga, ParticipanteSaga, status_http_saga

router = APIRouter(prefix="/saga", dependencies=[Depends(exigir_token_interno)])


class PassoBody(BaseModel):
    sagaId: str
    passo: Literal["DEBITO", "CREDITO", "ESTORNO"]
    idConta: int
    valor: float
    vetorEnvio: list[int] | None = None


class OrquestrarBody(BaseModel):
    idOrigem: int
    idDestino: int
    valor: float
    operacaoId: str | None = None


@router.post("/passo")
def passo(corpo: PassoBody, participante: ParticipanteSaga = Depends(obter_participante_saga)):
    return participante.executar(corpo.sagaId, corpo.passo, corpo.idConta, corpo.valor, corpo.vetorEnvio)


@router.post("/orquestrar")
def orquestrar(
    corpo: OrquestrarBody,
    bully: ServicoBully = Depends(obter_bully),
    orquestrador: OrquestradorSaga = Depends(obter_orquestrador_saga),
):
    if bully.obter_lider_atual() != bully.id_agencia:
        return JSONResponse(status_code=409, content={"detail": "Esta agência não é a líder."})
    r = orquestrador.iniciar(corpo.idOrigem, corpo.idDestino, corpo.valor, corpo.operacaoId)
    return JSONResponse(status_code=status_http_saga(r), content=r)


@router.get("/sagas")
def sagas(agencia: Agencia = Depends(obter_agencia)):
    with agencia.estado.lock:
        return copy.deepcopy({"sagas": list(agencia.estado.sagas.values()), "passos": list(agencia.estado.passos_saga.values())})
