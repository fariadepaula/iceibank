<p align="center">
  <img src="docs/assets/logo.svg" alt="ICEIBank" width="420">
</p>

<p align="center">
  <b>Um banco de brinquedo dividido em três agências que não perdem dinheiro, nem quando caem no meio de uma transferência.</b><br>
  Projeto da disciplina de Laboratório de Desenvolvimento de Aplicações Móveis e Distribuídas (PUC Minas).
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Vue-3-42b883?logo=vuedotjs&logoColor=white" alt="Vue 3">
  <img src="https://img.shields.io/badge/Flutter-app-02569B?logo=flutter&logoColor=white" alt="Flutter">
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white" alt="Docker Compose">
  <img src="https://img.shields.io/badge/LocalStack-AWS%20local-4d29b4" alt="LocalStack">
</p>

<p align="center">
  <img src="docs/assets/frontend.gif" alt="Login e transferências no frontend web" width="760">
</p>

## Sobre

Cada agência é um serviço separado, com as suas próprias contas e o seu próprio disco. Não existe banco de dados compartilhado. Quando a conta de origem está numa agência e a de destino em outra, as duas precisam concordar, e é aí que mora a graça do projeto: a rede falha, containers caem, mensagens chegam duas vezes, e a soma de todos os saldos tem que continuar a mesma.

O projeto foi construído em quatro sprints, cada uma resolvendo um problema que a anterior deixou:

| Sprint | O que entrou |
|---|---|
| 1 | API REST com FastAPI, login com JWT, relógio de Lamport e frontend em Vue |
| 2 | Transferências por mensageria (RabbitMQ), fila dead-letter e relógio vetorial |
| 3 | Eleição de líder (Bully), sincronização offline-first e app Flutter |
| 4 | Two-Phase Commit, Saga, estado em disco, Docker Compose e nuvem local com LocalStack |

## Sumário

- [Funcionalidades](#funcionalidades)
- [Arquitetura](#arquitetura)
- [Como rodar](#como-rodar)
- [Testes de falha](#testes-de-falha)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Documentação](#documentação)
- [Perguntas frequentes](#perguntas-frequentes)

## Funcionalidades

### Transferências atômicas com Two-Phase Commit

Qualquer agência aceita o pedido e o repassa para a líder, que coordena um 2PC. Na primeira fase, a agência da origem reserva o valor e a do destino confirma que a conta existe. Só se as duas disserem SIM a líder decide COMMIT. Caso contrário, ninguém perde nada.

<p align="center">
  <img src="docs/assets/2pc.gif" alt="Transferência concluída e transferência abortada" width="100%">
</p>

### Sobrevive a falhas no meio do protocolo

Votos e decisões são gravados em disco antes de qualquer resposta. Se uma agência cai depois de votar, o Docker a reinicia, ela encontra a promessa no disco, pergunta à líder o que foi decidido e termina o que estava pela metade. No exemplo abaixo, a agência 0 é derrubada de propósito logo depois de votar.

<p align="center">
  <img src="docs/assets/falha.gif" alt="Agência cai depois de votar e se recupera" width="100%">
</p>

### Saga com compensação

Com `"modo": "saga"`, a transferência vira uma sequência de passos locais: débito, crédito e, se o crédito falhar, estorno do débito. Ninguém fica bloqueado esperando a líder, mas o dinheiro pode ficar alguns segundos "em trânsito".

<p align="center">
  <img src="docs/assets/saga.gif" alt="Saga compensada para conta inexistente" width="100%">
</p>

### Comprovante gerado na nuvem (local)

Cada decisão é publicada num tópico SNS. Uma fila SQS aciona uma Lambda que grava o comprovante no S3 e no DynamoDB, e uma segunda Lambda o expõe por API Gateway. Tudo roda no LocalStack, e fora do caminho crítico: com a nuvem desligada, a transferência continua funcionando.

<p align="center">
  <img src="docs/assets/nuvem.gif" alt="Comprovante consultado pela API e transferência com a nuvem parada" width="100%">
</p>

### App Flutter que funciona sem conexão

O app mostra quem é a agência líder, guarda depósitos e saques feitos sem rede e os envia quando a conexão volta. Se o saldo mudou enquanto ele estava offline, o relógio vetorial detecta o conflito e o app pergunta o que fazer.

| Líder atual | Sem conexão | Conflito |
|:---:|:---:|:---:|
| <img src="evidencias/sprint3/app-lider-atual.png" alt="Painel de liderança" width="260"> | <img src="evidencias/sprint3/app-offline.png" alt="Operações pendentes offline" width="260"> | <img src="evidencias/sprint3/app-conflito.png" alt="Conflito de sincronização" width="260"> |

### E mais

- **Eleição de líder**: as agências escolhem a líder pelo algoritmo Bully e trocam de líder sozinhas quando ela cai.
- **Relógio vetorial**: todo evento é registrado com um vetor, e `mesclar_logs.py` monta a linha do tempo causal das três agências.
- **Rotas internas protegidas**: as chamadas entre agências exigem o cabeçalho `x-token-interno`.
- **Pedidos idempotentes**: repetir uma transferência com o mesmo `operacaoId` devolve o resultado original em vez de transferir de novo.

## Arquitetura

```mermaid
flowchart TB
    web["Frontend Vue"] --> ag
    app["App Flutter"] --> ag
    subgraph ag["Agências (FastAPI em containers)"]
        direction LR
        a0["Agência 0<br/>contas id % 3 = 0"]
        a1["Agência 1<br/>contas id % 3 = 1"]
        a2["Agência 2 (líder)<br/>contas id % 3 = 2"]
    end
    a2 -. "2PC / Saga" .-> a0
    a2 -. "2PC / Saga" .-> a1
    a2 -- "decisão" --> sns
    subgraph nuvem["LocalStack"]
        direction LR
        sns["SNS"] --> sqs["SQS"] --> lambda["Lambda<br/>gerar-comprovante"] --> s3["S3 + DynamoDB"]
        api["API Gateway"] --> consulta["Lambda<br/>consultar-comprovante"] --> s3
    end
```

- Cada agência é dona das contas da sua partição (`id % 3`) e guarda tudo em `/dados/estado-agencia-<id>.json`, num volume próprio. A gravação é atômica: arquivo temporário, `fsync` e `rename`.
- O pedido pode entrar por qualquer agência. Se a conta é de outra, o pedido é repassado.
- A líder é a agência de maior ID que está no ar. É ela quem coordena as transferências.

## Como rodar

Requisitos: Docker com Compose. Para o frontend, Node 20+. Para o app, Flutter (`mise install` instala a versão fixada).

**1. Suba as agências**

```bash
cp .env.example .env
docker compose up --build -d
```

**2. Crie três contas de teste** (uma em cada agência)

```bash
SVC=$(docker compose exec -T agencia-0 python mint_service_token.py)
for id in 6 7 8; do
  curl -s -X POST localhost:4071/contas -H "Authorization: Bearer $SVC" -H 'Content-Type: application/json' \
    -d "{\"id\":$id,\"nomeAluno\":\"Aluno $id\",\"senha\":\"demo123\",\"saldoInicial\":1000}"
done
```

**3. Abra o frontend** em http://localhost:5173 e entre com a conta 6 e a senha `demo123`.

```bash
cd frontend && npm install && npm run dev
```

**4. Desligue** quando terminar. As contas continuam nos volumes. Para zerá-las, use `down -v`.

```bash
docker compose down
```

<details>
<summary><b>Nuvem local (LocalStack)</b></summary>

Precisa de um `LOCALSTACK_AUTH_TOKEN` no `.env`, gerado na sua conta do LocalStack.

```bash
sh serverless/empacotar.sh
docker compose --profile nuvem up --build -d
docker compose exec localstack sh /scripts/init.sh
```

O `init.sh` cria o tópico, a fila, o bucket, a tabela e as duas Lambdas, e no fim imprime a URL da API de comprovantes. Rode-o de novo sempre que o LocalStack reiniciar, porque ele volta vazio.

O LocalStack cria um container para cada Lambda, e o `down` não os remove. Se a rede ficar presa ("Resource is still in use"):

```bash
docker rm -f $(docker ps -aq --filter network=iceibank_default)
```

</details>

<details>
<summary><b>App Flutter</b></summary>

```bash
cd app_mobile && flutter pub get
flutter run -d chrome                              # ou -d linux
flutter run --dart-define=AGENCIA_HOST=10.0.2.2    # emulador Android
```

</details>

<details>
<summary><b>Sem Docker</b></summary>

```bash
cd agencia
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export TOKEN_INTERNO="troque-este-segredo"
export ICEIBANK_JWT_SECRET="troque-por-uma-chave-com-32-bytes-ou-mais"
AGENCIA_ID=0 python -m app.main   # 1 e 2 em outros terminais
```

O modo `mensageria` do Sprint 2 também exige um RabbitMQ e a variável `RABBITMQ_URL`.

</details>

## Testes de falha

Cada agência aceita uma variável `FALHA_2PC_<id>` que a derruba num ponto exato do protocolo, uma única vez:

```bash
FALHA_2PC_0=participante-apos-votar docker compose up -d agencia-0
```

| Ponto | O que acontece | Como termina |
|---|---|---|
| participante fora do ar | a líder não recebe o voto | ABORT por timeout, nada é debitado |
| `participante-apos-votar` | a agência grava o SIM e cai | volta, pergunta à líder e libera a reserva |
| `participante-antes-de-aplicar` | a agência cai antes de aplicar o COMMIT | volta e recebe o COMMIT de novo |
| `coordenador-antes-de-decidir` | a líder cai sem decidir | ao voltar, aborta o que ficou pendente |
| `coordenador-apos-decidir` | a líder cai depois de gravar COMMIT | ao voltar, entrega o COMMIT |
| `orquestrador-apos-debitar` | a líder cai no meio de uma Saga | ao voltar, continua de onde parou |

Em todos os casos, a soma dos saldos não muda e nenhuma reserva fica presa. Para ver o estado das transações em cada agência:

```bash
docker compose exec -T agencia-0 python transacoes.py
```

O relato de cada cenário, com trechos reais do log, está no [`RESPOSTAS.md`](./RESPOSTAS.md#parte-d-testes-de-falha).

## Estrutura do repositório

```
iceibank/
├── agencia/              # backend FastAPI de cada agência
│   ├── app/services/     # 2PC, Saga, Bully, relógio vetorial, persistência
│   ├── transacoes.py     # estado das transações em cada agência
│   └── mesclar_logs.py   # linha do tempo causal
├── frontend/             # web em Vue 3
├── app_mobile/           # app Flutter
├── serverless/           # as duas Lambdas (Python)
├── localstack/init.sh    # cria os recursos na nuvem local
├── docker-compose.yml
├── evidencias/           # prints de cada sprint
└── videos/               # vídeos de apresentação
```

## Documentação

- [`RESPOSTAS.md`](./RESPOSTAS.md): respostas às questões de cada sprint e os registros dos testes.
- [`CONTEXT.md`](./CONTEXT.md): glossário do domínio.
- [`docs/adr/`](./docs/adr/): decisões de design.
- Vídeos: [Sprint 1](./videos/sprint1-apresentacao.mp4), [Sprint 2](./videos/sprint2-apresentacao.mp4) e [Sprint 4](./videos/sprint4-apresentacao.mp4).
- Slides: [Sprint 3](./docs/sprint3-apresentacao.pdf) e [Sprint 4](./docs/sprint4-apresentacao.pdf).
- Prints: [`evidencias/`](./evidencias/), separados por sprint.

## Perguntas frequentes

**Por que o dinheiro fica reservado quando a líder cai?**
Porque, depois de votar SIM, a agência não pode decidir sozinha: a líder pode ter decidido COMMIT. Ela espera a líder voltar. Esse é o bloqueio clássico do 2PC, provocado de propósito no cenário 5 dos testes. A Saga não tem esse problema, mas deixa o estado intermediário visível.

**Preciso do LocalStack para usar o banco?**
Não. Sem ele, as transferências funcionam normalmente. Só os comprovantes deixam de ser gerados.

**Preciso do RabbitMQ?**
Só para o modo `mensageria`, mantido para comparar com o Sprint 2. O padrão é o 2PC.

**Onde ficam os segredos?**
No `.env`, que não é versionado. O `.env.example` mostra quais variáveis existem.
