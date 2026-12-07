"""Rotas internas do 2PC: só outras agências, com o token compartilhado."""

import copy
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.dependencias import obter_agencia, obter_bully, obter_coordenador, obter_participante
from app.services.agencia import Agencia
from app.services.bully import ServicoBully
from app.services.coordenador import Coordenador
from app.services.interno import exigir_token_interno
from app.services.participante import Participante

router = APIRouter(prefix="/2pc", dependencies=[Depends(exigir_token_interno)])


class Operacao(BaseModel):
    tipo: Literal["DEBITO", "CREDITO"]
    idConta: int
    valor: float


class PrepararBody(BaseModel):
    txId: str
    operacao: Operacao
    coordenador: int
    vetorEnvio: list[int] | None = None


class DecidirBody(BaseModel):
    txId: str
    decisao: Literal["COMMIT", "ABORT"]
    vetorEnvio: list[int] | None = None


class CoordenarBody(BaseModel):
    idOrigem: int
    idDestino: int
    valor: float
    operacaoId: str | None = None


def status_http(resumo: dict) -> int:
    return {"COMMIT": 200, "ABORT": 422}.get(resumo["resultado"], 202)


@router.post("/preparar")
def preparar(corpo: PrepararBody, participante: Participante = Depends(obter_participante)):
    return participante.preparar(corpo.txId, corpo.operacao.model_dump(), corpo.coordenador, corpo.vetorEnvio)


@router.post("/decidir")
def decidir(corpo: DecidirBody, participante: Participante = Depends(obter_participante)):
    r = participante.decidir(corpo.txId, corpo.decisao, corpo.vetorEnvio)
    return JSONResponse(status_code=409 if "erro" in r else 200, content=r)


@router.post("/coordenar")
def coordenar(
    corpo: CoordenarBody,
    bully: ServicoBully = Depends(obter_bully),
    coordenador: Coordenador = Depends(obter_coordenador),
):
    """Outra agência pede para esta líder coordenar uma transferência."""
    if bully.obter_lider_atual() != bully.id_agencia:
        return JSONResponse(status_code=409, content={"detail": "Esta agência não é a líder."})
    r = coordenador.coordenar(corpo.idOrigem, corpo.idDestino, corpo.valor, corpo.operacaoId)
    return JSONResponse(status_code=status_http(r), content=r)


@router.get("/status/{tx_id}")
def status(tx_id: str, coordenador: Coordenador = Depends(obter_coordenador)):
    return coordenador.status_de(tx_id)


@router.get("/transacoes")
def transacoes(agencia: Agencia = Depends(obter_agencia)):
    # Cópia sob o lock: a serialização acontece depois do return, fora dele
    with agencia.estado.lock:
        return copy.deepcopy({
            "coordenacoes": list(agencia.estado.coordenacoes.values()),
            "participacoes": list(agencia.estado.participacoes.values()),
            "vetor": agencia.relogio.obter_vetor_atual(),
        })
