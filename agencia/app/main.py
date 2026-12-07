import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import config
from app.dependencias import obter_agencia, obter_bully, obter_coordenador, obter_orquestrador_saga, obter_participante
from app.routers import auth, bully, contas, protocolo, saga, transferencias
from app.services import mensageria
from app.services.agencia import ErroNegocio

agencia = obter_agencia()
servico_bully = obter_bully()
coordenador = obter_coordenador()
participante = obter_participante()
orquestrador_saga = obter_orquestrador_saga()


@asynccontextmanager
async def ciclo_de_vida(_app: FastAPI):
    # Recuperação ANTES de aceitar requisições: decide o destino das transações
    # que a agência coordenava quando caiu (aborto presumido).
    coordenador.recuperar()
    if mensageria.HABILITADA:
        # Modo "mensageria" do Sprint 2 (opcional desde o Sprint 4)
        mensageria.assinar(agencia.id, agencia.aplicar_credito_remoto)
    participante.iniciar_resolucao()
    coordenador.iniciar_reentrega()
    # Sagas que pararam no meio (inclusive por queda desta agência) continuam daqui
    orquestrador_saga.iniciar_retomada()
    # Ao subir, cada agência dispara a própria eleição para descobrir (ou
    # estabelecer) a líder; em thread para não atrasar o início do servidor.
    threading.Thread(target=servico_bully.iniciar_eleicao, daemon=True).start()
    servico_bully.iniciar_heartbeat()
    yield


app = FastAPI(title=f"ICEIBank - Agência {agencia.id}", lifespan=ciclo_de_vida)

# Projeto acadêmico local - em produção restrinja allow_origins ao domínio do frontend.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(ErroNegocio)
def erro_de_negocio(_request: Request, erro: ErroNegocio):
    return JSONResponse(status_code=erro.status, content={"detail": erro.detalhe, **getattr(erro, "extra", {})})


app.include_router(auth.router)
app.include_router(contas.router)
app.include_router(transferencias.router)
app.include_router(bully.router)
app.include_router(protocolo.router)
app.include_router(saga.router)

if __name__ == "__main__":
    import uvicorn

    porta = int(config.url_de(agencia.id).rsplit(":", 1)[1])
    # Sem log de acesso: o heartbeat do Bully gera uma linha a cada 3 s e esconde
    # os eventos do protocolo, que já são impressos pelo RegistroEventos
    uvicorn.run(app, host="0.0.0.0", port=porta, access_log=False)
