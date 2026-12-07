FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY mint_service_token.py transacoes.py ./
# Estado (estado-agencia-<id>.json), logs .jsonl e marcadores de falha ficam no volume
ENV DATA_DIR=/dados PYTHONUNBUFFERED=1
VOLUME /dados
CMD ["python", "-m", "app.main"]
