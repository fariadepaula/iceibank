"""Lambda exposta pelo API Gateway: GET /comprovantes/{txId}.
Consulta o índice no DynamoDB e devolve o comprovante guardado no S3, ou 404
se a transferência não tem comprovante (não existe ou ainda não foi emitido)."""

import json
import os

import boto3
from botocore.config import Config

BUCKET = os.environ.get("BUCKET", "iceibank-comprovantes")
TABELA = os.environ.get("TABELA", "comprovantes")
ENDPOINT = os.environ.get("AWS_ENDPOINT_URL")

s3 = boto3.client("s3", config=Config(s3={"addressing_style": "path"}) if ENDPOINT else None)
dynamo = boto3.client("dynamodb")


def resposta(status: int, corpo: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
        "body": json.dumps(corpo, ensure_ascii=False),
    }


def handler(event, _context):
    tx_id = (event.get("pathParameters") or {}).get("txId")
    if not tx_id:
        return resposta(400, {"erro": "Informe o txId: GET /comprovantes/{txId}."})

    item = dynamo.get_item(TableName=TABELA, Key={"txId": {"S": tx_id}}, ConsistentRead=True).get("Item")
    if not item:
        return resposta(404, {"erro": f"Comprovante {tx_id} não encontrado."})

    objeto = s3.get_object(Bucket=BUCKET, Key=f"comprovantes/{tx_id}.json")
    return resposta(200, json.loads(objeto["Body"].read()))
