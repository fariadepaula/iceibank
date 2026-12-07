#!/bin/sh
# Cria, dentro do LocalStack, os recursos "AWS" do ICEIBank. Rode UMA vez a cada
# vez que o LocalStack subir (ele não guarda estado entre reinícios):
#   sh serverless/empacotar.sh
#   docker compose exec localstack sh /scripts/init.sh
set -e
CONTA=000000000000
REGIAO=us-east-1
FILA_ARN=arn:aws:sqs:$REGIAO:$CONTA:comprovantes
TOPICO_ARN=arn:aws:sns:$REGIAO:$CONTA:iceibank-transferencias-concluidas
PAPEL_ARN=arn:aws:iam::$CONTA:role/lambda-role
AMBIENTE="Variables={BUCKET=iceibank-comprovantes,TABELA=comprovantes}"

echo "Criando tópico SNS, fila SQS e a inscrição entre eles..."
awslocal sns create-topic --name iceibank-transferencias-concluidas
awslocal sqs create-queue --queue-name comprovantes
awslocal sns subscribe \
  --topic-arn $TOPICO_ARN \
  --protocol sqs \
  --notification-endpoint $FILA_ARN \
  --attributes RawMessageDelivery=true

echo "Criando bucket S3 e tabela DynamoDB..."
awslocal s3 mb s3://iceibank-comprovantes
awslocal dynamodb create-table \
  --table-name comprovantes \
  --attribute-definitions AttributeName=txId,AttributeType=S \
  --key-schema AttributeName=txId,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

echo "Criando o papel (IAM) e a função gerar-comprovante, ligada à fila..."
awslocal iam create-role \
  --role-name lambda-role \
  --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
awslocal lambda create-function \
  --function-name gerar-comprovante \
  --runtime python3.12 \
  --handler handler.handler \
  --role $PAPEL_ARN \
  --zip-file fileb:///serverless/gerar_comprovante.zip \
  --environment "$AMBIENTE"
awslocal lambda wait function-active-v2 --function-name gerar-comprovante
awslocal lambda create-event-source-mapping \
  --function-name gerar-comprovante \
  --event-source-arn $FILA_ARN \
  --batch-size 5 \
  --function-response-types ReportBatchItemFailures

echo "Criando a função consultar-comprovante e a API Gateway GET /comprovantes/{txId}..."
awslocal lambda create-function \
  --function-name consultar-comprovante \
  --runtime python3.12 \
  --handler handler.handler \
  --role $PAPEL_ARN \
  --zip-file fileb:///serverless/consultar_comprovante.zip \
  --environment "$AMBIENTE"
awslocal lambda wait function-active-v2 --function-name consultar-comprovante

API_ID=$(awslocal apigateway create-rest-api --name iceibank-comprovantes --query id --output text)
RAIZ_ID=$(awslocal apigateway get-resources --rest-api-id "$API_ID" --query 'items[?path==`/`].id' --output text)
COMPROVANTES_ID=$(awslocal apigateway create-resource --rest-api-id "$API_ID" --parent-id "$RAIZ_ID" --path-part comprovantes --query id --output text)
TXID_ID=$(awslocal apigateway create-resource --rest-api-id "$API_ID" --parent-id "$COMPROVANTES_ID" --path-part '{txId}' --query id --output text)
awslocal apigateway put-method \
  --rest-api-id "$API_ID" --resource-id "$TXID_ID" --http-method GET \
  --authorization-type NONE --request-parameters method.request.path.txId=true
awslocal apigateway put-integration \
  --rest-api-id "$API_ID" --resource-id "$TXID_ID" --http-method GET \
  --type AWS_PROXY --integration-http-method POST \
  --uri arn:aws:apigateway:$REGIAO:lambda:path/2015-03-31/functions/arn:aws:lambda:$REGIAO:$CONTA:function:consultar-comprovante/invocations
awslocal lambda add-permission \
  --function-name consultar-comprovante --statement-id apigateway-get \
  --action lambda:InvokeFunction --principal apigateway.amazonaws.com \
  --source-arn "arn:aws:execute-api:$REGIAO:$CONTA:$API_ID/*/GET/comprovantes/*"
awslocal apigateway create-deployment --rest-api-id "$API_ID" --stage-name dev

echo
echo "Pronto. Consulta de comprovante:"
echo "  curl http://localhost:4566/restapis/$API_ID/dev/_user_request_/comprovantes/<txId>"
