"""Lambda acionada pela fila SQS "comprovantes". Cada mensagem é o resultado de
uma transferência (publicado pela coordenadora no SNS). Para cada uma:
  1. grava o comprovante (JSON) no bucket S3;
  2. registra um índice no DynamoDB, com chave txId.
O SQS entrega "pelo menos uma vez": a função precisa ser IDEMPOTENTE.
boto3 já vem no runtime Python da Lambda, então o .zip só leva este arquivo."""

import json
import os
from datetime import datetime, timezone

import boto3
from botocore.config import Config

BUCKET = os.environ.get("BUCKET", "iceibank-comprovantes")
TABELA = os.environ.get("TABELA", "comprovantes")
ENDPOINT = os.environ.get("AWS_ENDPOINT_URL")  # o LocalStack define; ausente na AWS real

# Contra um endpoint local, o S3 precisa de endereçamento por caminho
s3 = boto3.client("s3", config=Config(s3={"addressing_style": "path"}) if ENDPOINT else None)
dynamo = boto3.client("dynamodb")


def ler_evento(corpo: str) -> dict:
    externo = json.loads(corpo)
    # Sem "raw message delivery", o SNS embrulha o evento num envelope com o campo Message
    return json.loads(externo["Message"]) if "Message" in externo else externo


def handler(event, _context):
    falhas = []
    for registro in event["Records"]:
        try:
            ev = ler_evento(registro["body"])
            emitido_em = datetime.now(timezone.utc).isoformat()
            comprovante = {
                **ev,
                "emitidoEm": emitido_em,
                "mensagem": "Transferencia concluida." if ev["resultado"] == "COMMIT" else "Transferencia nao realizada.",
            }
            # Sobrescrever o mesmo objeto é inofensivo numa reentrega
            s3.put_object(
                Bucket=BUCKET,
                Key=f"comprovantes/{ev['txId']}.json",
                Body=json.dumps(comprovante),
                ContentType="application/json",
            )
            try:
                dynamo.put_item(
                    TableName=TABELA,
                    Item={
                        "txId": {"S": ev["txId"]},
                        "resultado": {"S": ev["resultado"]},
                        "valor": {"N": str(ev["valor"])},
                        "idOrigem": {"N": str(ev["idOrigem"])},
                        "idDestino": {"N": str(ev["idDestino"])},
                        "emitidoEm": {"S": emitido_em},
                    },
                    # Reentrega da mesma mensagem: o índice já existe, ignora
                    ConditionExpression="attribute_not_exists(txId)",
                )
            except dynamo.exceptions.ConditionalCheckFailedException:
                print(f"comprovante {ev['txId']} já registrado (reentrega), ignorando")
        except Exception as erro:
            print(f"falha ao processar {registro.get('messageId')}: {erro!r}")
            falhas.append({"itemIdentifier": registro["messageId"]})  # só esta volta para a fila
    return {"batchItemFailures": falhas}
