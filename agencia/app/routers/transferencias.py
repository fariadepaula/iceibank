import requests
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from app import config
from app.dependencias import obter_agencia, obter_bully, obter_coordenador, obter_orquestrador_saga
from app.routers.protocolo import status_http
from app.schemas import TransferenciaBody
from app.services import interno
from app.services.agencia import Agencia
from app.services.auth import principal_atual
from app.services.bully import ServicoBully
from app.services.coordenador import Coordenador
from app.services.encaminhamento import encaminhar
from app.services.saga import OrquestradorSaga, status_http_saga

router = APIRouter()

TIMEOUT_COORDENACAO_S = 15


@router.post("/transferencias")
def transferir(
    corpo: TransferenciaBody,
    request: Request,
    agencia: Agencia = Depends(obter_agencia),
    bully: ServicoBully = Depends(obter_bully),
    coordenador: Coordenador = Depends(obter_coordenador),
    orquestrador: OrquestradorSaga = Depends(obter_orquestrador_saga),
    principal: dict = Depends(principal_atual),
):
    if principal.get("tipo") != "conta" or principal.get("sub") != str(corpo.idOrigem):
        raise HTTPException(status_code=403, detail="Este token não autoriza transferir desta conta.")
    if corpo.valor <= 0:
        raise HTTPException(status_code=400, detail="Valor deve ser maior que zero.")
    if corpo.idOrigem == corpo.idDestino:
        raise HTTPException(status_code=400, detail="Origem e destino devem ser diferentes.")

    if corpo.modo == "mensageria":
        # Sprint 2: o débito acontece na agência dona da conta de origem
        if not agencia.e_dona(corpo.idOrigem):
            return encaminhar(request, corpo.idOrigem, corpo.model_dump())
        return agencia.transferir_mensageria(corpo.idOrigem, corpo.idDestino, corpo.valor, corpo.operacaoId)

    # 2PC e Saga: qualquer agência recebe o pedido, mas quem COORDENA é sempre a
    # líder eleita pelo Bully. Se esta não for a líder, encaminha o pedido a ela.
    lider = bully.obter_lider_atual()
    if lider is None:
        raise HTTPException(status_code=503, detail="Sem líder eleita no momento. Tente novamente.")

    if lider == agencia.id:
        if corpo.modo == "saga":
            r = orquestrador.iniciar(corpo.idOrigem, corpo.idDestino, corpo.valor, corpo.operacaoId)
            return JSONResponse(status_code=status_http_saga(r), content=_com_detail(r))
        r = coordenador.coordenar(corpo.idOrigem, corpo.idDestino, corpo.valor, corpo.operacaoId)
        return JSONResponse(status_code=status_http(r), content=_com_detail(r))

    rota = "/saga/orquestrar" if corpo.modo == "saga" else "/2pc/coordenar"
    try:
        resposta = interno.post(
            f"{config.url_de(lider)}{rota}",
            {"idOrigem": corpo.idOrigem, "idDestino": corpo.idDestino, "valor": corpo.valor, "operacaoId": corpo.operacaoId},
            timeout=TIMEOUT_COORDENACAO_S,
        )
    except requests.exceptions.RequestException:
        # Se a líder caiu antes de decidir, o aborto presumido desfaz tudo; se caiu
        # depois, a decisão gravada é entregue quando ela voltar.
        raise HTTPException(
            status_code=503,
            detail="Coordenadora indisponível. Se a transferência chegou a ser decidida, ela será concluída; "
            "repita com o mesmo operacaoId para saber o resultado.",
        )
    return JSONResponse(status_code=resposta.status_code, content=_com_detail(resposta.json()))


def _com_detail(r: dict) -> dict:
    # Frontend e app mostram "detail" quando a resposta não é 2xx
    if r.get("resultado") in ("ABORT", "COMPENSADA", "FALHOU"):
        return {**r, "detail": r["mensagem"]}
    return r
