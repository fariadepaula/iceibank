import os
from pathlib import Path

OFFSET = 71  # dois últimos dígitos da matrícula/RA

NUMERO_AGENCIAS = 3
PORTA_BASE = int(os.getenv("PORTA_BASE", str(4000 + OFFSET)))

# Em containers, as agências se enxergam pelo nome do serviço (agencia-1),
# não por localhost.
HOSTS = os.getenv("AGENCIAS_HOSTS", "localhost,localhost,localhost").split(",")

# Onde ficam os arquivos que precisam sobreviver a um reinício (estado e logs).
# Em containers, aponta para um volume (/dados).
DATA_DIR = Path(os.getenv("DATA_DIR") or Path(__file__).resolve().parent.parent / "data")

# Segredo compartilhado entre as agências para as rotas internas (Bully e 2PC),
# enviado no cabeçalho x-token-interno. Diferente do JWT: autentica "veio de
# uma agência parceira", não "veio de uma Conta".
TOKEN_INTERNO = os.getenv("TOKEN_INTERNO", "")

# AGENCIA_URL_<id> sobrescreve a URL completa de uma agência.
AGENCIAS = [
    {"id": i, "url": os.getenv(f"AGENCIA_URL_{i}") or f"http://{HOSTS[i]}:{PORTA_BASE + i}"}
    for i in range(NUMERO_AGENCIAS)
]


def agencia_responsavel(id_conta: int) -> int:
    return id_conta % NUMERO_AGENCIAS


def url_de(id_agencia: int) -> str:
    return AGENCIAS[id_agencia]["url"]
