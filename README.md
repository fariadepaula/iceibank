# ICEIBank

Banco simplificado dividido em agências, projeto de 4 sprints.

- Sprint 1: API REST/MVC (FastAPI) + relógio lógico de Lamport + autenticação JWT + frontend (Vue.js).
- Sprint 2: transferências entre agências via RabbitMQ (publish/subscribe) + relógio vetorial no lugar do de Lamport + fila dead-letter.
- Sprint 3: eleição de líder (Bully) com heartbeat, sincronização offline-first com detecção de conflito pelo relógio vetorial, app Flutter (`app_mobile/`) com painel de liderança e modo offline.
- Sprint 4: transferências por Two-Phase Commit coordenado pela líder do Bully, estado persistido em disco de forma atômica, agências em containers (Docker Compose), rotas internas protegidas por token, testes de falha e nuvem local com LocalStack (SNS, SQS, Lambda, S3, DynamoDB e API Gateway) emitindo o comprovante de cada transferência.

Ver [`CONTEXT.md`](./CONTEXT.md) para o glossário do domínio e [`docs/adr/`](./docs/adr/) para as decisões de design registradas.

## Vídeos de apresentação

- Sprint 1: [`videos/sprint1-apresentacao.mp4`](./videos/sprint1-apresentacao.mp4) (1min53s): funcionalidades e principais decisões do projeto.
- Sprint 2: [`videos/sprint2-apresentacao.mp4`](./videos/sprint2-apresentacao.mp4) (1min53s): da transferência perdida na Sprint 1 à mensageria resiliente, fila dead-letter e relógio vetorial.
- Sprint 4: [`videos/sprint4-apresentacao.mp4`](./videos/sprint4-apresentacao.mp4) (7min18s): 2PC com os cinco testes de falha, persistência em volume, comprovantes no LocalStack e a Saga com compensação, tudo executado no Docker Compose.

## Arquitetura

```
 frontend Vue (5173)      app Flutter
          \                  /
           HTTP + JWT (qualquer agência)
          /         |          \
  Agência 0     Agência 1     Agência 2      FastAPI em containers, portas 4071-4073
  contas id%3=0 contas id%3=1 contas id%3=2  volume dados-<id> em /dados
       \            |            /
        2PC: a líder (Bully) coordena, as agências da origem e do destino participam
        rotas internas /2pc/* e /bully/* com cabeçalho x-token-interno
                    |
                    | (fora do caminho crítico) evento da decisão
                    v
  LocalStack: SNS -> SQS -> Lambda gerar-comprovante -> S3 + DynamoDB
              API Gateway GET /comprovantes/{txId} -> Lambda consultar-comprovante
```

- Cada agência é um processo FastAPI dono só das contas da sua partição (`id % 3`). Não há banco compartilhado. Contas, reservas e o estado das transações ficam em `estado-agencia-<id>.json`, gravado de forma atômica (temporário, `fsync`, `os.replace`) no `DATA_DIR` (no container, o volume `/dados`).
- Qualquer agência aceita qualquer requisição. Se a conta é de outra partição, a agência repassa a requisição para a dona.
- Transferência (Sprint 4): qualquer agência recebe o pedido e o repassa à líder, que coordena um 2PC. Na fase 1 a agência da origem reserva o valor e a do destino confirma que a conta existe, e cada uma grava o voto em disco antes de responder. Na fase 2 a líder grava a decisão (COMMIT só se todos votaram SIM; timeout conta como NAO) e a entrega, repetindo a cada 3 s até cada participante confirmar. Ao subir, a líder aborta o que ficou sem decisão (aborto presumido), e um participante em dúvida pergunta a decisão à coordenadora a cada 3 s. Respostas: 200 COMMIT, 422 ABORT com os motivos, 503 sem líder ou com a coordenadora fora do ar. O `operacaoId` vira o `txId`, então repetir o pedido devolve o resultado em vez de transferir de novo.
- Funcionalidade adicional do Sprint 4: com `"modo": "saga"`, a líder orquestra uma Saga em vez do 2PC. Ela executa transações locais em sequência (débito na origem, crédito no destino) e, se o crédito for recusado, estorna o débito. Não há reserva, mas o estado intermediário fica visível: com o destino fora do ar, a resposta é 202 e o dinheiro fica em trânsito até a agência voltar.
- A transferência assíncrona do Sprint 2 continua disponível com `"modo": "mensageria"` (exige `RABBITMQ_URL`), só para comparação: ela ainda debita sem garantir o crédito.
- Cada agência mantém um relógio vetorial e grava os eventos em `eventos-agencia-<id>.jsonl` no `DATA_DIR`. O `mesclar_logs.py` monta a linha do tempo causal a partir desses arquivos e o `transacoes.py` mostra o estado das transações 2PC em cada agência.
- As agências elegem uma líder pelo algoritmo Bully (vence o maior ID ativo) e checam a líder a cada 3 s. Se ela não responde, uma nova eleição começa.
- O app Flutter guarda o saldo e uma fila de depósitos e saques feitos sem conexão. Ao reconectar, ele envia cada operação com o vetor que conhecia, e a agência recusa com 409 se o vetor mudou desde então.

## Como rodar

Requisitos: Docker (com Compose), Python 3.12+, Node 20+ e, para o app, Flutter 3.50.1 (`mise install` na raiz instala a versão fixada no `mise.toml`).

### Com Docker Compose (Sprint 4)

1. Crie o `.env` a partir do modelo e troque os segredos (o `.env` não é versionado):

   ```
   cp .env.example .env
   ```

2. Suba as 3 agências e confira:

   ```
   docker compose up --build -d
   docker compose ps
   docker compose logs -f
   ```

3. Nuvem local (Parte F). Precisa de `LOCALSTACK_AUTH_TOKEN` no `.env`:

   ```
   sh serverless/empacotar.sh
   docker compose --profile nuvem up --build -d
   curl -s localhost:4566/_localstack/health
   docker compose exec localstack sh /scripts/init.sh   # a cada vez que o LocalStack subir
   ```

   O `init.sh` imprime a URL da API de comprovantes. Para ver o que a Lambda gerou:

   ```
   docker compose exec localstack awslocal s3 ls s3://iceibank-comprovantes/comprovantes/
   docker compose exec localstack awslocal dynamodb scan --table-name comprovantes
   ```

4. Para desligar tudo, mantendo os volumes com as contas:

   ```
   docker compose --profile nuvem down
   ```

   O LocalStack cria um container para cada Lambda, e o `down` não os remove. Se aparecer "Resource is still in use" na rede, apague-os com `docker rm -f $(docker ps -aq --filter network=iceibank_default)` e rode o `down` de novo. Para zerar as contas, use `down -v`.

Frontend e app continuam como na seção "Sem containers" (passos 4 e 5), nas mesmas portas 4071-4073.

### Sem containers (Sprints 1-3)

As agências também sobem como processos, como antes. Agora elas exigem `TOKEN_INTERNO` (o mesmo nas três) e o RabbitMQ só é necessário para o modo `mensageria`.

1. RabbitMQ local (ou uma instância gratuita no [CloudAMQP](https://www.cloudamqp.com/), plano Little Lemur):

   ```
   docker run -d --name rabbitmq-iceibank -p 5672:5672 -p 15672:15672 rabbitmq:3-management
   ```

2. Ambiente do backend, uma vez:

   ```
   cd agencia
   python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. As 3 agências, cada uma num terminal. As três precisam do mesmo segredo JWT:

   ```
   export RABBITMQ_URL="amqp://localhost"   # opcional desde o Sprint 4
   export TOKEN_INTERNO="troque-este-segredo"
   export ICEIBANK_JWT_SECRET="troque-por-uma-chave-com-32-bytes-ou-mais"
   AGENCIA_ID=0 python -m app.main   # 1 e 2 nos outros terminais
   ```

   As agências declaram a topologia do RabbitMQ ao subir. Se o broker tiver filas `fila-agencia-*` de uma versão antiga, sem dead-letter, apague-as uma vez no RabbitMQ Manager (http://localhost:15672, guest/guest).

4. Frontend web (http://localhost:5173):

   ```
   cd frontend && npm install && npm run dev
   ```

5. App Flutter:

   ```
   cd app_mobile && flutter pub get
   flutter run -d chrome                                   # ou -d linux
   flutter run --dart-define=AGENCIA_HOST=10.0.2.2         # emulador Android
   ```

## Cenários de teste

Os comandos abaixo rodam num terminal com a venv ativa, dentro de `agencia/` e com o mesmo `ICEIBANK_JWT_SECRET` das agências. Primeiro, crie duas contas em partições diferentes e faça login:

```
SVC=$(python mint_service_token.py)
for id in 7 8; do
  curl -s -X POST localhost:4071/contas -H "Authorization: Bearer $SVC" -H 'Content-Type: application/json' \
    -d "{\"id\":$id,\"nomeAluno\":\"Aluno $id\",\"senha\":\"demo123\",\"saldoInicial\":500}"
done
login() { curl -s -X POST localhost:4071/auth/login -H 'Content-Type: application/json' \
  -d "{\"idConta\":$1,\"senha\":\"demo123\"}" | python -c 'import sys,json;print(json.load(sys.stdin)["access_token"])'; }
T7=$(login 7); T8=$(login 8)
```

A conta 7 fica na agência 1 (7 % 3) e a 8 na agência 2, mesmo com tudo enviado para a agência 0.

### Contas e autenticação

| Cenário | Comando | Comportamento esperado |
|---|---|---|
| Consultar a própria conta por outra agência | `curl -s localhost:4071/contas/8 -H "Authorization: Bearer $T8"` | 200 com o saldo. A agência 0 repassa para a 2 |
| Consultar conta de outra pessoa | `curl -s localhost:4071/contas/7 -H "Authorization: Bearer $T8"` | 403 |
| Sem token | `curl -s localhost:4071/contas/8` | 401 |
| Senha errada | login com `"senha":"x"` | 401, "Credenciais inválidas." |
| Criar conta sem token de serviço | o `POST /contas` acima sem o header | 401 |
| Saque maior que o saldo | `curl -s -X POST localhost:4071/contas/8/sacar -H "Authorization: Bearer $T8" -H 'Content-Type: application/json' -d '{"valor":9999}'` | 422, "Saldo insuficiente.", saldo inalterado |

### Transferências com 2PC (Sprint 4)

Com Docker, gere o token de serviço dentro de um container: `SVC=$(docker compose exec -T agencia-0 python mint_service_token.py)`. Para as rotas internas, use `H="x-token-interno: <TOKEN_INTERNO do .env>"`.

| Cenário | Comando | Comportamento esperado |
|---|---|---|
| Rota interna sem token | `curl -s -i localhost:4071/2pc/transacoes` | 401. Com `-H "$H"`, 200 |
| Transferência entre agências | `curl -s -X POST localhost:4071/transferencias -H "Authorization: Bearer $T8" -H 'Content-Type: application/json' -d '{"idOrigem":8,"idDestino":7,"valor":100}'` | 200 com `resultado: COMMIT` e o `txId`. Os dois saldos já mudaram quando a resposta chega |
| Saldo insuficiente | o mesmo com `"valor":99999` | 422 com `resultado: ABORT` e o motivo. Nenhum saldo muda e nada fica reservado |
| Destino inexistente | o mesmo com `"idDestino":99` | 422, e o débito não é aplicado (no Sprint 2, esse dinheiro sumia) |
| Repetir a mesma transferência | duas vezes com o mesmo `"operacaoId":"t1"` | a mesma resposta e o mesmo `txId`, sem transferir de novo |
| Reinício preserva o estado | `docker compose restart agencia-2` e consulte a conta 8 | mesmo saldo de antes |
| Estado das transações | `TOKEN_INTERNO=... python transacoes.py` | coordenações na líder e participações nas agências, com o estado de cada uma |

### Testes de falha (Parte D)

Ative um ponto de falha numa agência e recrie os containers. Cada ponto dispara uma vez (fica um marcador no volume; apague com `docker compose exec agencia-N sh -c "rm -f /dados/falha-*"`):

```
FALHA_2PC_0=participante-apos-votar docker compose up -d
```

| Ponto (`FALHA_2PC_<id>`) | Onde | Comportamento esperado |
|---|---|---|
| participante fora do ar | `docker compose stop agencia-1` e transfira para uma conta dela | 422 ABORT por timeout, reserva da origem liberada |
| `participante-apos-votar` | agência da origem | o voto se perde, a líder decide ABORT; ao reiniciar, a agência pergunta, registra `2PC_RESOLVIDA_POR_CONSULTA` e libera a reserva |
| `participante-antes-de-aplicar` | agência do destino | COMMIT decidido; ao reiniciar, a reentrega da líder aplica o crédito |
| `coordenador-antes-de-decidir` | líder (2) | cliente recebe 503; ao reiniciar, a líder registra `2PC_ABORTO_PRESUMIDO` e os participantes liberam as reservas |
| `coordenador-apos-decidir` | líder (2) | cliente recebe 503, mas a decisão COMMIT estava gravada e é entregue quando a líder volta. Repetir com o mesmo `operacaoId` mostra o COMMIT |
| bloqueio | `coordenador-antes-de-decidir` com o reinício automático desligado (`docker update --restart=no iceibank-agencia-2-1`) | participantes registram `2PC_BLOQUEADA_AGUARDANDO_COORDENADOR`, a conta mostra `reservado > 0` e um saque acima do disponível dá 422, até a líder voltar |

Em todos, a soma dos saldos não muda e, depois que tudo se acalma, nenhuma reserva fica presa.

Os prints de cada cenário, com a saída real dos comandos, estão em [`evidencias/sprint4/`](./evidencias/sprint4/), e o relato completo, com trechos do log, está no [`RESPOSTAS.md`](./RESPOSTAS.md).

### Saga com compensação (funcionalidade adicional)

| Cenário | Comando | Comportamento esperado |
|---|---|---|
| Saga concluída | `transferencias` com `"modo":"saga"` entre contas de agências diferentes | 200 com `resultado: CONCLUIDA` |
| Saldo insuficiente | o mesmo com `"valor":99999` | 422 `FALHOU`, nada a compensar |
| Destino inexistente | o mesmo com `"idDestino":99` | 422 `COMPENSADA`: a origem foi debitada e estornada (`SAGA_ESTORNO_APLICADO` no log) |
| Destino fora do ar | pare a agência do destino e transfira | 202 `DEBITADA`: a origem já perdeu o valor. Ao voltar a agência, a retomada a cada 3 s aplica o crédito |
| Orquestradora cai no meio | `FALHA_2PC_2=orquestrador-apos-debitar` | ao reiniciar, a líder retoma a saga de onde parou e conclui |

### Transferências assíncronas (modo mensageria do Sprint 2)

Os cenários abaixo exigem `RABBITMQ_URL` e `"modo":"mensageria"` no corpo da transferência.

| Cenário | Comando | Comportamento esperado |
|---|---|---|
| Transferência entre agências | `curl -s -X POST localhost:4071/transferencias -H "Authorization: Bearer $T8" -H 'Content-Type: application/json' -d '{"idOrigem":8,"idDestino":7,"valor":100,"operacaoId":"t1","modo":"mensageria"}'` | 200 "publicada". A conta 8 cai para 400 na hora e a 7 sobe para 600 logo depois, ao consumir a fila |
| Repetir a mesma transferência | o mesmo comando, com o mesmo `operacaoId` | 200 com a mesma resposta, sem debitar de novo |
| Destino fora do ar | derrube a agência 1 e transfira de 8 para 7 com outro `operacaoId` | 200 "publicada". A mensagem fica na `fila-agencia-1` (veja no RabbitMQ Manager). Ao subir de novo, a agência 1 volta sem a conta 7, porque as contas ficam em memória, e o crédito vai para a `fila-mortas` |
| Linha do tempo causal | `python mesclar_logs.py` | Linha do tempo das 3 agências e a lista de pares de eventos concorrentes e causais, calculada pelo relógio vetorial |

### Eleição de líder (Bully)

| Cenário | Comando | Comportamento esperado |
|---|---|---|
| Subida das 3 agências | `curl -s localhost:4071/bully/lider` | `liderAtual: 2`. As três respondem a mesma líder |
| Líder cai | encerre a agência 2 (Ctrl+C) e espere uns 5 s | As agências 0 e 1 registram LIDER_NAO_RESPONDEU e a 1 vira líder |
| Líder antiga volta | suba a agência 2 de novo | A 2 retoma a liderança, porque tem o maior ID |
| Histórico | `python historico_lideranca.py` | Lista das trocas de liderança com horário |

### Sincronização offline-first

| Cenário | Comando | Comportamento esperado |
|---|---|---|
| Sincronizar com vetor atualizado | `V=$(curl -s localhost:4071/contas/8 -H "Authorization: Bearer $T8" \| python -c 'import sys,json;print(json.load(sys.stdin)["vetorAtual"])')` e depois `curl -s -X POST localhost:4071/contas/8/sincronizar -H "Authorization: Bearer $T8" -H 'Content-Type: application/json' -d "{\"tipo\":\"DEPOSITO\",\"valor\":50,\"vetorConhecido\":$V}"` | 200, depósito aplicado |
| Sincronizar com vetor antigo | repita o último comando sem atualizar `$V` | 409 com o `vetorAtual` e a `contaAtual` (saldo real). Nada é aplicado |

### App Flutter

| Cenário | Como fazer | Comportamento esperado |
|---|---|---|
| Painel de liderança | faça login e derrube a agência líder | Em até ~6 s o painel mostra a nova líder, e a troca aparece em "Histórico de líderes" |
| Operação sem conexão | ative o modo avião (ou pare as agências) e faça um depósito | Saldo marcado como "Provisório" e a operação listada como pendente |
| Reconexão | desative o modo avião | A fila é enviada sozinha e o saldo volta a ser confirmado |
| Conflito | offline, deposite pelo app; antes de reconectar, saque da mesma conta pelo curl | Cartão vermelho de conflito com o saldo real e os botões "Descartar" e "Aplicar mesmo assim" |

Os prints desses cenários estão em [`evidencias/`](./evidencias/).
