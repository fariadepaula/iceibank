#!/bin/sh
# Empacota cada Lambda num .zip com o handler.py na raiz, em serverless/build/
# (montada no LocalStack como /serverless). Rode da raiz do repositório.
set -e
cd "$(dirname "$0")"
mkdir -p build
for funcao in gerar_comprovante consultar_comprovante; do
  python3 -c "import sys, zipfile; z = zipfile.ZipFile(sys.argv[2], 'w'); z.write(sys.argv[1], 'handler.py'); z.close()" \
    "$funcao/handler.py" "build/$funcao.zip"
  echo "build/$funcao.zip"
done
