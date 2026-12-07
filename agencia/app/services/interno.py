"""Confiança entre agências nas rotas internas (Bully e 2PC): um segredo
compartilhado no cabeçalho x-token-interno."""

import hmac

import requests
from fastapi import Header, HTTPException

from app import config

CABECALHO = "x-token-interno"


def exigir_token_interno(x_token_interno: str | None = Header(default=None)) -> None:
    # compare_digest evita vazar o segredo pelo tempo de comparação
    if not x_token_interno or not hmac.compare_digest(x_token_interno, config.TOKEN_INTERNO):
        raise HTTPException(status_code=401, detail="Token interno ausente ou inválido.")


def post(url: str, corpo: dict, timeout: float, **kwargs) -> requests.Response:
    """POST para outra agência, já com o token interno."""
    return requests.post(url, json=corpo, headers={CABECALHO: config.TOKEN_INTERNO}, timeout=timeout, **kwargs)


def get(url: str, timeout: float) -> requests.Response:
    return requests.get(url, headers={CABECALHO: config.TOKEN_INTERNO}, timeout=timeout)
