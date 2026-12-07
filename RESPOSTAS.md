# Respostas do Sprint 1

## Parte B: Relógio de Lamport

**Por que `max(local, recebido) + 1` e não adotar o recebido diretamente?** Porque o relógio precisa refletir todo o histórico causal que o processo já viu, não só a mensagem mais recente. Se eu adotasse o valor recebido, um evento local que já aconteceu antes de eu receber a mensagem, e que tem timestamp maior que o recebido, passaria a ter timestamp maior que um evento que veio depois dele causalmente. Isso quebraria a garantia de que causa vem antes de efeito. O `+1` garante que o evento de recepção seja estritamente posterior aos dois: ao que eu já tinha visto e à mensagem que acabei de receber.

**Agência 0 no contador 10 recebe timestamp 3, qual o novo valor?** `max(10, 3) + 1 = 11`. O contador da agência mais rápida não recua nunca: ela ignora timestamps atrasados na prática, já que o `max` os torna irrelevantes, e segue avançando a partir de si mesma. Uma agência que processa muitos eventos rapidamente puxa o relógio lógico do sistema para frente; uma agência lenta que manda uma mensagem atrasada não consegue arrastar as outras para trás. Por construção, o relógio de Lamport nunca diminui.

## Parte D: Transferências

**Por que a transferência local não usa `ao_enviar()`/`ao_receber()`?** Porque essas duas operações existem para carimbar uma mensagem que atravessa a fronteira de um processo, é assim que o relógio de Lamport propaga causalidade entre processos diferentes. Numa transferência local, débito e crédito acontecem dentro do mesmo processo, na mesma thread, sem nenhuma mensagem sendo enviada a lugar nenhum: os dois são só `evento_local()`. Só existe enviar e receber quando duas agências, com relógios lógicos independentes, precisam sincronizar via uma chamada de rede.

**A falha conhecida foi reproduzida (ver `evidencias/sprint1/falha-conhecida.png`): o saldo foi revertido?** Não. Derrubei a Agência 1 e tentei transferir R$5 da conta 0 (Agência 0) para a conta 1. A resposta foi 502 e o saldo da conta 0 caiu de 50 para 45: o débito ficou aplicado, o crédito nunca aconteceu porque a chamada remota falhou, e nada desfez o débito. Em termos de consistência bancária, o sistema perdeu a propriedade de atomicidade da transação (tudo ou nada). R$5 saíram de uma conta e não entraram em nenhuma outra, dinheiro sumiu do sistema como um todo. Isso é inaceitável num banco real, mas é o gap que este sprint deixa aberto de propósito.

**Duas formas de corrigir isso no Sprint 4 (alto nível):**

1. **Two-Phase Commit (2PC):** a agência de origem não debita direto. Ela pergunta primeiro às agências envolvidas se conseguem confirmar a operação (fase de preparação), só aplica o débito e o crédito depois que todas confirmarem, e desfaz tudo (rollback) se qualquer uma disser que não pode ou não responder.
2. **Saga (compensação):** a operação é dividida em passos locais independentes, cada um com uma ação compensatória definida. Por exemplo, se o crédito remoto falhar, dispara-se automaticamente um evento `TRANSFERENCIA_COMPENSACAO` que credita de volta a conta de origem. Em vez de travar as duas agências esperando confirmação mútua, aceita-se a inconsistência temporária e ela é corrigida logo em seguida por um passo compensador.

## Parte E: Linha do tempo

Rodando `mesclar_logs.py` sobre os logs gerados pelos testes da Parte D apareceu um empate real, sem eu precisar forçar nada. `[Lamport 7]` aparece duas vezes: uma para `agencia-0 TRANSFERENCIA_DEBITO` (o débito de R$5 da segunda transferência, que depois falhou) e outra para `agencia-1 TRANSFERENCIA_CREDITO_REMOTO` (o crédito de R$30 da primeira transferência, que já tinha sido bem-sucedida). São eventos concorrentes. A Agência 0 debitando para uma operação nova não tem relação causal nenhuma com a Agência 1 creditando o resultado de uma operação anterior já concluída. Cada relógio chegou em 7 pelo seu próprio caminho, por coincidência. Comparando `horaParede`, o evento da Agência 1 tem timestamp físico anterior (16:17:45.675) ao da Agência 0 (16:17:46.744), quase um segundo antes, mesmo com Lamport empatado. Mesmo quebrando o empate pela hora de parede, isso não teria significado causal nenhum, porque são dois eventos que não se comunicaram entre si. O empate no relógio lógico só reflete que nenhum aconteceu antes do outro, não que aconteceram ao mesmo tempo real.

**O que isso significa na prática ao ver dois timestamps diferentes (não empatados) na linha do tempo?** `timestamp(A) < timestamp(B)` só diz que B pode ter acontecido depois de A causalmente, ou que não têm relação alguma. O relógio de Lamport nunca prova a ausência de causalidade, só a garante quando ela existe. Vendo dois timestamps diferentes, não dá para distinguir só com esse número se A causou B ou se A e B são concorrentes e por acaso o contador de quem gerou B já estava mais adiantado.

**O relógio de Lamport sozinho seria suficiente para distinguir com certeza concorrência de precedência causal?** Não, e o empate acima é a prova prática disso: dois eventos sem relação nenhuma caíram no mesmo número. O inverso também falha, já que dois eventos concorrentes podem receber timestamps diferentes sem que isso signifique que um causou o outro. Um contador escalar colapsa toda a informação causal num único inteiro, perdendo a estrutura de quem viu o quê. Essa ambiguidade é o que motiva o relógio vetorial do Sprint 2: em vez de um inteiro, cada processo mantém um vetor com o conhecimento causal de todos os outros, permitindo comparar dois eventos e saber com certeza se um precede o outro ou se são concorrentes.

## Parte F: Autenticação JWT

**Formato das credenciais:** `id_conta` + `senha`, com a senha adicionada à própria Conta e o hash calculado com PBKDF2-HMAC-SHA256 mais salt aleatório via `hashlib`, sem dependência nova. A Conta é a identidade: não existe um "Cliente" separado nesta arquitetura, já que as agências não compartilham estado entre si. Ver [ADR 0001](docs/adr/0001-conta-is-the-jwt-principal.md).

**Expiração:** 20 minutos para tokens de conta, usados pelo frontend, e 24 horas para tokens de serviço, usados entre processos (ver abaixo). Nenhum dos dois é eterno.

**Chamada `creditar-remoto` entre agências, mesmo JWT do usuário ou tratamento próprio?** Tratamento próprio. Um token de serviço, com `tipo: servico` no payload e sem `sub`, assinado com o mesmo segredo compartilhado pelas 3 agências, representa "esta chamada vem de uma agência parceira confiável", não "esta chamada vem do usuário X". Reusar o JWT do usuário acoplaria uma chamada interna de sistema à sessão de uma pessoa sem necessidade. Essa mesma credencial de serviço também protege `POST /contas`. Como toda rota que cria ou modifica uma conta precisa de um token válido, e criar conta é logicamente anterior a qualquer pessoa conseguir logar (ainda não existe usuário para emitir um token de conta), tratei a criação de conta como uma operação de provisionamento do sistema, não uma ação de autoatendimento. O token de serviço para isso é gerado localmente com `python mint_service_token.py`. Ver [ADR 0002](docs/adr/0002-service-credential-for-inter-agencia-calls.md).

**Autenticação vs. autorização, a implementação verifica as duas?** Sim. Autenticação é `principal_atual()`: prova que o token é válido, não expirou e foi assinado com o segredo certo, 401 se falhar. Autorização é o passo seguinte, em `exigir_dono_da_conta()`: mesmo com um token de conta válido, comparo `sub` do token com o `id` da conta que a rota está tentando acessar, 403 se não bater. Testei ao vivo: um token da conta 0 tentando sacar da conta 1 recebe 403, mesmo sendo um token válido.

**Por que não é preciso consultar banco a cada requisição para validar o JWT?** Porque a assinatura HMAC é verificável matematicamente com o mesmo segredo que a gerou. Se o token não foi alterado desde que a agência o assinou, a verificação local com `jwt.decode` já garante isso, sem round-trip nenhum a um armazenamento externo. Isso é o que permite cada agência validar tokens de forma totalmente independente, sem tabela de sessões compartilhada entre elas. Aqui isso é obrigatório, porque as 3 agências não compartilham nenhum estado.

**Se o segredo do JWT vazasse:** qualquer pessoa poderia forjar um token válido para qualquer conta, bastando assinar `{"sub": "<qualquer id>", "tipo": "conta"}` com o segredo vazado. Pior, também daria para forjar tokens de serviço, contornando a proteção de `criar-conta` e `creditar-remoto`.

## Parte G: Frontend

**Como o frontend reenvia o token depois do login?** Um objeto reativo simples (`src/auth.js`, exportado como `auth`) guarda `token`, `contaId` e `agencia`, sincronizado com `localStorage` via `watch()`. Uma função central `api()` (`src/api.js`) é usada por todos os componentes para chamar o backend: ela lê `auth.token` e injeta `Authorization: Bearer <token>` no cabeçalho de toda chamada que precisa de autenticação. Não usei Axios nem Pinia, um `fetch` nativo com essa função de uma dezena de linhas cobre o que interceptors fariam, sem dependência nova.

**Se o token expirar no meio do uso, o que acontece?** A função `api()` verifica `resposta.status === 401` antes de qualquer outra coisa. Se acontecer, ela limpa o token (`logout()`), o que faz o `App.vue` trocar automaticamente do Dashboard de volta para a tela de login, de forma reativa, sem precisar de reload, e lança um erro com uma mensagem legível ("Sessão expirada, faça login novamente.") que o componente exibe na tela.

**Onde ficam Model, View e Controller no frontend?** `src/auth.js` é o Model do lado de autenticação, guardando estado e persistência. Os dados de saldo e nome vivem como `ref()` dentro do próprio componente que os usa, então o Model está parcialmente misturado com a View, já que não criei uma camada de modelo separada para "Conta" no frontend (ela só existe como resposta de uma chamada, sem estado complexo próprio). `LoginView.vue` e `Dashboard.vue` são a View. O Controller é `src/api.js`: toda a lógica de comunicação com o backend, tratamento de erro e formatação de request/response fica ali, fora dos componentes, que só chamam `api(...)` e reagem ao resultado. A separação entre Controller e View é real, mas o Model é o ponto mais fraco: para telas mais complexas eu criaria um módulo de domínio próprio em vez de deixar os dados como `ref()` local do componente.

## Funcionalidade adicional

**Idempotência de transferências.** `POST /transferencias` e `POST /contas/{id}/creditar-remoto` aceitam um campo opcional `operacaoId`, uma string gerada pelo cliente (por exemplo um UUID). Cada agência guarda em memória (`app.state.operacoes_vistas`) o resultado já produzido para cada `operacaoId` visto. Se a mesma requisição chegar de novo com o mesmo `operacaoId`, seja por reenvio de timeout do cliente, retry de rede ou duplo clique no frontend, a agência devolve a resposta já registrada em vez de reaplicar o débito ou crédito.

**Por que escolhi essa:** é a funcionalidade da lista que mais se conecta ao resto do projeto. A limitação conhecida da Parte D, débito sem reversão automática, é sobre uma operação falhar parcialmente. Idempotência é sobre o outro lado do mesmo problema de rede não confiável: uma operação que pareceu falhar por timeout, mas só demorou a responder, levando o cliente a tentar de novo. Sem uma chave de idempotência, esse retry dobraria o valor transferido. É o tipo de garantia que o Sprint 4 vai precisar para implementar 2PC/Saga corretamente, já que cada passo compensador só é seguro de reexecutar se for idempotente.

**Evidência:** validei via curl enviando a mesma transferência entre agências duas vezes com `operacaoId=op-1`. A segunda chamada devolveu a mesma mensagem de sucesso sem debitar de novo (saldo da conta de origem ficou em 70, não 40). Print em `evidencias/sprint1/funcionalidade-adicional.png`.

# Respostas do Sprint 2

## Parte B: Relógio vetorial

**Com 10 agências, o que acontece com o tamanho do vetor anexado a cada mensagem? É um problema?** O vetor cresce linearmente com o número de processos: com 10 agências, cada mensagem e cada evento do log carregam 10 inteiros em vez de 3. Para 10 isso é irrelevante, são algumas dezenas de bytes num JSON que já carrega valor, ids e origem. O problema aparece em escala: o vetor é O(N) por mensagem, e N tem que ser conhecido de antemão por todo mundo (aqui ele vem de `NUMERO_AGENCIAS` em `config.py`). Num sistema com milhares de processos, ou em que processos entram e saem dinamicamente, o custo de banda e de armazenamento cresce junto e o vetor de tamanho fixo deixa de funcionar. Por isso existem variações como vetores esparsos (só as posições não-zero) e *version vectors* por réplica em vez de por cliente.

**V1 = [3, 1, 0] e V2 = [3, 2, 0]:** V1 aconteceu antes de V2. Posição a posição: 3 <= 3, 1 <= 2, 0 <= 0, todas `<=`, e os vetores são diferentes (posição 1). V2 já "viu" tudo o que V1 viu, mais um evento da agência 1. O autoteste de `vector_clock.py` cobre esse caso (`comparar(...) == "ANTES"`).

**V1 = [3, 1, 0] e V2 = [1, 3, 0]:** são concorrentes. Na posição 0, V1 > V2 (3 > 1); na posição 1, V2 > V1 (3 > 1). Nenhum dos dois é `<=` ao outro em todas as posições: cada um conhece eventos que o outro não conhece, então nenhum pode ter causado o outro. Também coberto pelo autoteste (`"CONCORRENTES"`).

## Parte C: Publish/Subscribe

**O que aconteceu quando a Agência 1 voltou?** Com a conta 1 criada e já tendo recebido R$30, derrubei a Agência 1 e transferi R$5 da conta 0 para a conta 1. A resposta foi 200 ("Transferência publicada... entrega assíncrona") e o saldo da conta 0 caiu de 70 para 65. Com a agência fora do ar, `rabbitmqctl list_queues` mostrou `fila-agencia-1` com 1 mensagem retida. Ao subir a Agência 1 de novo, o log mostrou `[mensageria] consumindo fila-agencia-1` e, logo em seguida, `[Vetor [5, 1, 0]] CREDITO_REMOTO_FALHOU {'idConta': 1, 'valor': 5.0, 'origemAgencia': 0, 'motivo': 'conta não encontrada'}`. A mensagem foi entregue, então a mensageria funcionou. O crédito não foi aplicado porque a conta 1 vivia só na memória do processo que morreu, e o login com ela passou a dar 401. Um detalhe que também aparece nesse log: o vetor da Agência 1 recomeçou do zero. Antes de cair, ela estava em `[3, 3, 0]` e voltou com a própria posição em 1. O relógio também é estado em memória, então o reinício quebra até a monotonicidade do contador da própria agência. Antes da dead-letter (funcionalidade adicional), a mensagem levava ack e sumia. Agora ela vai para `fila-mortas`.

**Comparação com o Sprint 1:** o que melhorou é que a falha de rede ou de disponibilidade deixou de perder a mensagem. No Sprint 1, a chamada REST falhava na hora, com 502, e o crédito nunca era tentado de novo. Agora a fila durável com mensagem persistente segura o crédito até a agência voltar, e quem transfere nem precisa saber que ela caiu. O que continua aberto é que "a mensagem não se perde" não é o mesmo que "o sistema está correto": o débito foi aplicado na origem, o crédito não teve onde ser aplicado no destino e nada devolve os R$5. A atomicidade continua quebrada, só que agora sem o 502 avisando o cliente, que recebe 200 e só descobriria olhando os saldos. Fechar isso exige persistência das contas e uma ação compensatória de volta para a origem (Saga), que é o assunto do Sprint 4.

**O consumidor processa créditos sem verificar JWT: é um problema?** Hoje, no meu ambiente, quem consegue publicar na exchange é quem tem a `RABBITMQ_URL`, que leva usuário e senha da instância. Ela só existe nas variáveis de ambiente das três agências, então a credencial do broker faz o papel da credencial de serviço do Sprint 1 (ver ADR 0002, atualizado). Mas qualquer um com essa URL publica `{"idConta": X, "valor": 1000000, ...}` em `agencia.N.creditar` e cria dinheiro do nada, porque o consumidor confia cegamente no conteúdo. A mensagem não é assinada, e o `origemAgencia` é só um campo que qualquer um preenche. Em produção eu usaria um usuário do RabbitMQ por agência com permissão de escrita restrita, mais uma assinatura HMAC da mensagem (o mesmo segredo compartilhado que já assina os tokens de serviço), verificada no consumidor antes de aplicar o crédito.

## Parte D: Linha do tempo causal

**O que torna a comparação confiável no relógio vetorial?** O vetor guarda, por agência, quantos eventos dela já influenciaram o evento atual, em vez de colapsar tudo num inteiro só. Com isso, "A aconteceu antes de B" passa a ser equivalente a `V(A) <= V(B)` posição a posição, nos dois sentidos: se A causou B, o vetor de B domina o de A, e se o vetor de B domina o de A, então existe uma cadeia de mensagens levando A até B. No Lamport só valia a ida. Por isso a ausência de dominância em qualquer direção prova que os eventos são concorrentes, que é o que `comparar()` em `vector_clock.py` verifica.

**Um par concorrente do meu teste:** `[agencia-1] CRIAR_CONTA [0, 1, 0]` (conta 4) x `[agencia-2] CRIAR_CONTA [0, 0, 1]` (conta 5). Faz sentido: são duas contas criadas em agências diferentes, sem nenhuma mensagem trocada entre a Agência 1 e a Agência 2. O vetor da Agência 1 tem 0 na posição 2 (nunca soube de nada da Agência 2), e o da Agência 2 tem 0 na posição 1. Cada um só conhece o próprio evento. Pela hora de parede, uma foi criada cerca de 70ms depois da outra, e o script corretamente ignora isso. Outro par concorrente do mesmo teste é menos óbvio: `[agencia-1] TRANSFERENCIA_CREDITO_REMOTO [3, 3, 0]` x `[agencia-0] TRANSFERENCIA_DEBITO [4, 0, 0]`. A Agência 0 debitou a segunda transferência sem ter recebido nenhuma mensagem da Agência 1 (posição 1 em 0), então o crédito da primeira não influenciou esse débito, mesmo tendo acontecido antes no tempo real. Já o par débito `[agencia-0] TRANSFERENCIA_DEBITO [2, 0, 0]` → `[agencia-1] TRANSFERENCIA_CREDITO_REMOTO [3, 3, 0]` aparece na lista de pares causais, e não na de concorrentes, porque o crédito só existiu por causa da mensagem enviada após o débito.

**O(n²) seria um problema com milhões de eventos?** Seria: 10^6 eventos dão ~5·10^11 comparações de vetor, inviável para um script. Algumas saídas: comparar só eventos dentro de uma janela (de tempo ou de N eventos por agência), já que concorrência interessa entre eventos próximos; aproveitar que os eventos de uma mesma agência já são totalmente ordenados pela própria posição do vetor, o que permite, para cada evento, achar por busca binária na sequência de cada outra agência a fronteira entre "antes", "concorrente" e "depois", em vez de comparar com todos; ou contar os pares concorrentes em vez de listá-los, já que a lista em si é O(n²) no pior caso.

## Funcionalidade adicional: fila dead-letter

**O que é:** as filas `fila-agencia-0..2` são declaradas com `x-dead-letter-exchange = iceibank.mortas`, uma exchange fanout ligada à fila durável `fila-mortas`. O consumidor confirma (ack) a mensagem só se o crédito foi aplicado. Se `aplicar_credito_remoto` devolve `False` (conta não encontrada) ou o processamento lança exceção (mensagem malformada), ele faz `basic_nack(requeue=False)`, e o RabbitMQ move a mensagem para `fila-mortas` com o conteúdo original intacto, em vez de descartá-la.

**Por que escolhi essa:** ela fecha o buraco exato que o teste de resiliência da Parte C expôs. Sem ela, o crédito de R$5 para a conta que sumiu com o reinício levava ack e desaparecia: a única prova de que existiu era uma linha de log. Com ela, o dinheiro "em trânsito" fica retido e inspecionável no broker (`idConta`, `valor`, `vetorEnvio`, `origemAgencia`, `idOrigem`), e pode ser reprocessado ou usado para estornar a origem. É o ponto de partida natural para a compensação da Saga no Sprint 4. Também protege o consumidor de *poison messages*: sem o nack, uma mensagem malformada derrubaria o consumo e voltaria para a fila a cada reconexão.

**Evidência:** no mesmo cenário da Parte C, depois que a Agência 1 voltou, `fila-mortas` ficou com 1 mensagem, `{"idConta": 1, "valor": 5.0, "vetorEnvio": [5, 0, 0], "origemAgencia": 0, "idOrigem": 0, ...}`, e as três filas das agências ficaram vazias. Print em `evidencias/sprint2/funcionalidade-adicional.png`.

# Respostas do Sprint 3

## Parte A: Mensagens de eleição e coordenador

**Por que o Bully elege o maior ID, e não o menor? O resultado mudaria com a regra invertida?** A regra só precisa ser uma ordem total que todas as agências conheçam de antemão, para que todas cheguem à mesma resposta sem negociar. "Maior ID vence" é a convenção do artigo do Garcia-Molina. Com "menor ID vence", o algoritmo continuaria correto: cada agência mandaria a eleição para as de ID menor, e a agência 0 seria a líder sempre que estivesse no ar, com todas concordando sobre isso do mesmo jeito.

**Mais de uma agência declarou TORNOU_LIDER na subida. É bug ou comportamento esperado?** No meu teste (`evidencias/sprint3/eleicao-inicial.png`) só a agência 2 declarou TORNOU_LIDER, mas declarou três vezes nos primeiros segundos, e a agência 0 recebeu três anúncios de coordenador. É esperado. Cada agência dispara a própria eleição ao subir, e cada eleição recebida de alguém menor também dispara uma nova eleição. A agência 2 não tem ninguém acima dela, então toda eleição que ela roda termina com ela anunciando de novo. Se a agência 1 tivesse subido segundos antes da 2, ela teria se declarado líder antes de a 2 existir, e depois a 2 tomaria o lugar. O algoritmo converge porque a regra é a mesma para todo mundo, e o maior ID ativo sempre anuncia por último.

**O `/bully/eleicao` não tem autenticação. Isso é um problema real?** Neste projeto o risco é pequeno, porque as agências rodam na minha máquina e as portas não ficam expostas. Mas o problema existe. Qualquer processo que conheça a URL pode mandar eleições em loop e manter as agências ocupadas, e o `/bully/coordenador` é pior, porque um POST com `{"liderId": 0}` faz uma agência aceitar uma líder falsa até o próximo heartbeat. Quando a líder passar a coordenar transações no Sprint 4, isso vira um problema sério. A correção é a mesma das chamadas entre agências do Sprint 1: exigir o token de serviço nas rotas `/bully/*`.

## Parte B: Heartbeat e failover automático

**Intervalo muito curto (100 ms) ou muito longo (60 s)?** Com 100 ms, cada agência faria 10 GETs por segundo na líder, e a líder, com mais agências, passaria boa parte do tempo respondendo heartbeat. Uma resposta atrasada por um pico de carga também dispararia eleições sem a líder ter caído. Com 60 s, a líder poderia ficar fora do ar por até um minuto sem ninguém perceber. Com os 3 s que usei, a detecção no teste levou cerca de 3 s: derrubei a agência 2 às 14:24:41 e as agências 0 e 1 registraram LIDER_NAO_RESPONDEU às 14:24:44.

**A agência derrubada volta e toma a liderança de volta. Isso é desejável?** Não costuma ser. No teste, a agência 2 voltou e a liderança saiu da 1 para a 2 sem nenhum problema com a 1. Isso é uma eleição a mais, com troca de mensagens, por um motivo que não melhora nada. Se essa troca acontecer no meio de uma transação coordenada pela líder (2PC no Sprint 4), a líder antiga pode ter mandado o "prepare" e a nova não saber disso, deixando participantes travados esperando um commit que ninguém vai mandar. O Raft, por exemplo, não troca de líder enquanto a atual responde, e usa um número de mandato (term) para descartar ordens de uma líder antiga.

**E se a rede estiver lenta e a resposta passar de 1 s?** A agência trataria uma líder viva como morta. Ela marcaria LIDER_NAO_RESPONDEU e começaria uma eleição. Se a lentidão for para a agência de maior ID, as menores podem não receber resposta dela a tempo e se declarar líderes, e o sistema fica com duas líderes até a resposta da maior chegar e ela anunciar de novo. O timeout de 1 s não distingue "caiu" de "está lento". Num sistema real ele seria configurado com base na latência medida, ou exigiria algumas falhas seguidas antes de declarar a líder morta.

## Parte C: Observando a eleição

**Quantas vezes a liderança mudou de mãos durante a subida? Isso tem custo?** Nenhuma. A agência 2 foi a líder desde o primeiro TORNOU_LIDER, mas o anunciou três vezes, e a saída do `historico_lideranca.py` mostra três linhas "Agência 2 é a líder" no mesmo segundo (17:22:17 UTC). O resultado final não muda, mas cada repetição custa mensagens: cada TORNOU_LIDER manda um POST `/bully/coordenador` para as outras duas agências, então foram 6 anúncios onde 2 bastariam, mais as mensagens de eleição que causaram cada um. Cada eleição também espera até 1 s por agência que não responde, o que atrasa a convergência na subida.

## Parte D: App Flutter

**Com que frequência o app consulta `/bully/lider`, e qual foi o trade-off?** A cada 3 s, o mesmo intervalo do heartbeat do backend. Consultar mais rápido não adianta, porque o backend leva cerca de 3 s para perceber a queda e eleger outra líder. No teste, derrubei a líder e o painel mudou para a Agência 1 cerca de 3 s depois (14:23:44 no backend, 14:23:47 no app). Num celular de verdade, uma consulta pequena a cada 3 s com a tela aberta me pareceu aceitável.

**E se duas agências responderem líderes diferentes durante a transição?** O app mostra o que a agência consultada respondeu, junto com o nome dela ("segundo a Agência 0"). Ele continua consultando a mesma agência enquanto ela responder, então o painel não fica alternando entre respostas de agências diferentes. Se essa agência ainda não souber da nova eleição, o painel mostra a líder antiga por um ou dois ciclos e corrige na consulta seguinte, assim que o anúncio de coordenador chegar nela. Para o painel isso não é um problema. Seria um problema se o app usasse a líder para decidir para onde mandar uma operação, o que ele não faz.

**O que deu para reaproveitar do frontend web e o que mudou no mobile?** A estrutura é a mesma do Sprint 1. O `auth.js` virou a classe `Sessao`, e o `api.js` virou o `ApiClient`, que injeta o token, trata 401 voltando para o login e transforma o `detail` da API em mensagem na tela. O que mudou:
- O token fica no `shared_preferences` em vez do `localStorage`.
- O app não tem um seletor de agência. Ele tenta as 3 em sequência, porque num celular a rede cai com mais frequência. Para não aplicar uma operação duas vezes, ele só repete um POST noutra agência se a conexão foi recusada.
- No Android, `localhost` é o próprio celular, então o endereço das agências é configurável (`10.0.2.2` no emulador), e o manifesto precisou liberar HTTP sem TLS.
- O modo offline da Parte F não tem equivalente no frontend web.

## Parte E: Sincronização offline-first no backend

**Por que comparar o vetor inteiro, e não só ver se o saldo mudou?** Porque o saldo pode voltar ao mesmo valor depois de várias operações. Se alguém deposita R$50 e saca R$50 enquanto o app está offline, o saldo é o mesmo, mas o app não sabe que essas operações aconteceram, e a decisão dele (um saque, por exemplo) foi tomada sem elas. O vetor avança a cada evento da agência, então qualquer operação no meio aparece na comparação. No teste (`conflito-sincronizacao.png`), o depósito de R$50 levou o vetor de `[15,28,14]` para `[15,29,14]`, e a sincronização com o vetor antigo recebeu 409.

**Qualquer mudança no vetor da agência vira conflito, mesmo de outra conta. Por que essa simplificação, e como deixar a detecção por conta?** O relógio vetorial é da agência, e uma operação em qualquer conta da partição avança o mesmo vetor. No meu código, até as mensagens do Bully avançam o vetor, porque `receber_coordenador` chama `ao_receber`. Então uma troca de líder enquanto o app está offline também gera 409, mesmo sem ninguém mexer na conta. A simplificação existe porque o vetor já estava pronto do Sprint 2 e não exige guardar nada novo. Para detectar por conta, cada conta precisaria de uma versão própria, um contador que só avança em operações daquela conta e é devolvido junto com o saldo. O app mandaria essa versão no lugar do vetor, e a agência recusaria só se a versão da conta tivesse mudado.

**O que o app deve fazer com o 409: descartar, tentar de novo sozinho ou perguntar?** Escolhi perguntar. A operação offline foi decidida em cima de um saldo que não existe mais. No meu teste, o app achava que a conta tinha R$580 e, por fora, alguém sacou R$200. Reaplicar sozinho poderia executar um saque que a pessoa não faria se soubesse do saldo real, e descartar sozinho faria um depósito sumir sem aviso. Por isso o app mostra o saldo real e deixa a pessoa escolher entre "Descartar" e "Aplicar mesmo assim".

## Parte F: App Flutter, modo offline-first

**Qual biblioteca de armazenamento local, e por quê?** Hive, pelo pacote `hive_ce`, que é a versão mantida pela comunidade. Eu precisava guardar dois tipos de dado pequenos: o último saldo lido de cada conta (com o vetor) e a fila de operações pendentes. O Hive guarda mapas sem gerar código nem definir esquema, e funciona igual no Android, no Linux e na web, onde usa IndexedDB. Isso me deixou testar o modo offline no Chrome. Considerei o `sqflite`, que não roda na web, e o Drift, que exige definir tabelas e gerar código, o que é demais para uma fila. O `shared_preferences` eu já usava para o token, mas ele não serve para uma lista de operações que muda o tempo todo.

**O que apareceu na tela quando a sincronização foi recusada?** Com o app sem conexão, fiz um depósito de R$50, e o saldo provisório foi para R$630. Antes de reconectar, saquei R$200 da mesma conta direto na agência, com curl. Quando a conexão voltou, o app tentou sincronizar e recebeu 409. Apareceu um cartão vermelho "Conflito de sincronização" dizendo que o depósito de R$50 não foi aplicado, com o saldo real (R$380) e os botões "Descartar" e "Aplicar mesmo assim". A fila pausa até a decisão, porque as operações seguintes foram feitas sobre o mesmo saldo errado. Cliquei em "Aplicar mesmo assim" e o saldo foi para R$430. O print está em `evidencias/sprint3/app-conflito.png`.

Para os testes no Chrome, simulei a perda de rede com um proxy entre o app e as agências. Desligar o proxy corta a conexão do app sem derrubar as agências, que perderiam as contas por guardarem tudo em memória.

**Que risco a UI otimista traz para um app bancário, e como o design reduz esse risco?** A pessoa vê um saldo que ainda não existe e pode tomar decisões com base nele, como contar com um depósito que depois é recusado. Para reduzir isso:
- O saldo provisório tem a etiqueta "Provisório", e logo abaixo aparece o valor confirmado pela agência.
- Cada operação pendente aparece numa lista própria.
- Um saque offline só é aceito se couber no saldo provisório.
- Transferência sem conexão é recusada, porque o backend não sincroniza transferências.
- Um conflito nunca é resolvido sozinho.

## Funcionalidade adicional: histórico de líderes no app

**O que é:** o painel de liderança guarda as últimas 10 trocas de líder que o app viu, com a hora de cada uma, num item expansível "Histórico de líderes". A lista é montada pelas próprias consultas a `/bully/lider`: cada vez que a líder informada muda, o app registra a nova líder e a hora.

**Por que escolhi essa:** o painel só mostra o estado atual, e uma troca rápida de líder pode passar despercebida entre duas olhadas na tela. Com o histórico, dá para conferir no app a mesma sequência que o `historico_lideranca.py` monta a partir dos logs. No teste, o app mostrou 2 → 1 → 2 → 1 → 2, a mesma ordem dos logs.

**Evidência:** `evidencias/sprint3/funcionalidade-adicional.png`.

## Uso de IA

Usei o Claude (Anthropic) como apoio na implementação e na revisão do código e destes textos, conforme a nota de transparência do roteiro. Executei e validei os testes descritos acima e sou capaz de explicar cada trecho entregue.

No Sprint 3, usei o Claude Code para trocar o `request.app.state` por um serviço com lock, implementar o Bully, o heartbeat, o endpoint de sincronização e o app Flutter, e para rodar os testes e capturar os prints. Revisei o código e os resultados dos testes.


# Respostas do Sprint 4

O roteiro traz o código de referência em Node. Meu backend continua em Python/FastAPI, então adaptei cada parte mantendo as rotas e o formato das mensagens (`/2pc/preparar`, `/2pc/decidir`, `/2pc/status/{txId}`, cabeçalho `x-token-interno`). As principais diferenças da adaptação:
- As rotas do FastAPI rodam num pool de threads, e a reentrega do coordenador e a resolução de dúvida rodam em threads próprias. Por isso todo o estado da agência fica sob um único `RLock`, e `preparar`, `decidir` e `salvar()` só mexem no estado com ele adquirido. As chamadas de rede acontecem fora do lock.
- Mantive as portas 4071 a 4073 dos sprints anteriores no Docker, para o frontend e o app continuarem funcionando sem mudança.
- O `operacaoId` que o frontend e o app já mandavam vira o `txId` (um UUID derivado da conta de origem e do `operacaoId`). Repetir um pedido devolve o resultado da transação em vez de transferir de novo.
- A transferência assíncrona do Sprint 2 continua disponível com `"modo": "mensageria"`, só para comparação. O padrão agora é o 2PC.
- As duas Lambdas foram escritas em Python, com boto3.

## Parte A: Persistência, containers e rotas internas protegidas

**Por que gravar num temporário e renomear, em vez de sobrescrever direto?** Porque sobrescrever não é atômico. O `open(..., "w")` trunca o arquivo na hora, e a escrita acontece aos poucos. Se a agência cair no meio, o disco fica com um arquivo vazio ou com um JSON cortado, e na próxima subida o `json.loads` falha e a agência perde todas as contas e todas as promessas do 2PC. Com o temporário, o arquivo definitivo só é trocado pelo `os.replace`, que é atômico no mesmo sistema de arquivos: quem lê vê o arquivo antigo inteiro ou o novo inteiro. O `fsync` antes do rename garante que o conteúdo do temporário já está no disco, e não só no cache do sistema operacional, quando o nome muda.

**E se o volume for removido e os containers recriados?** As contas somem. Sem o volume, `/dados` fica na camada gravável do container, que é apagada no `docker compose down`, e a agência volta como no Sprint 3, vazia. No meio de um 2PC o problema é pior. Um participante que votou SIM esqueceria a promessa e a reserva. Se a decisão for COMMIT, quando ela chegar o `decidir` responde "transação desconhecida" e o crédito ou débito daquela agência nunca é aplicado, enquanto a outra agência aplica a parte dela: dinheiro criado ou destruído. Se a coordenadora perder o disco, ela esquece decisões COMMIT já gravadas e passa a responder ABORT (aborto presumido) para participantes em dúvida, enquanto outros participantes já podem ter aplicado o COMMIT.

**O relógio vetorial reinicia em zero. Isso pode violar a causalidade registrada nos logs?** Pode. A posição da própria agência volta a 0, então os eventos novos dela recebem números que já foram usados antes da queda. Um cenário: antes de cair, a agência 0 registra um 2PC_VOTO_SIM com `[12,4,30]`. Ela reinicia, recebe uma mensagem da líder com `[3,4,31]` e registra o próximo evento com `[4,4,31]`. Para o `mesclar_logs.py`, o evento de antes da queda e o de depois parecem concorrentes (12 > 4 na posição 0, mas 30 < 31 na posição 2), quando na verdade um aconteceu antes do outro no mesmo processo. Pior, um evento antigo e um novo podem receber vetores iguais. Isso apareceu nos testes: no cenário 3, a líder registrou 2PC_INICIO com `[0, 0, 5]` e, depois de reiniciar, 2PC_ABORTO_PRESUMIDO da mesma transação com `[0, 0, 1]`, um vetor menor para um evento que aconteceu depois. Correção simples: gravar o vetor no `estado-agencia-<id>.json` junto com o resto e carregá-lo na subida. Mais barato ainda: na subida, ler a última linha do `eventos-agencia-<id>.jsonl` e começar a partir do vetor dela.

**Quais os limites do token interno compartilhado?** O token prova só que quem chamou conhece o segredo. Todas as agências usam o mesmo, então uma agência comprometida pode se passar por qualquer outra, e quem ler o `.env`, as variáveis do container ou os logs de um proxy ganha acesso a todas as rotas internas, inclusive `/2pc/decidir`, que move dinheiro. O token viaja em HTTP puro, então qualquer um na mesma rede consegue capturá-lo, e não há como revogá-lo de uma agência só sem trocar o segredo das três. Também não há proteção contra repetição: uma chamada capturada pode ser reenviada. Seria mais seguro usar TLS mútuo, com um certificado por agência (cada uma prova quem é, e o tráfego fica cifrado), deixar as rotas internas numa rede privada sem porta publicada (no compose, uma rede interna e só as rotas públicas expostas) ou assinar cada mensagem com uma chave por agência e um nonce.

## Parte B: O participante do 2PC

**Por que gravar a promessa antes de responder SIM?** Porque depois que o SIM sai, a coordenadora pode decidir COMMIT com base nele. Se o participante respondesse primeiro e caísse antes de gravar, ele voltaria sem saber que prometeu e sem a reserva. Aí duas coisas podem dar errado: o COMMIT chega e ele responde "transação desconhecida", sem aplicar o débito, enquanto o crédito do outro lado é aplicado (dinheiro criado); ou, antes de o COMMIT chegar, um saque usa o dinheiro que deveria estar reservado, e quando o COMMIT chega não há saldo. Gravar antes torna o SIM uma promessa que sobrevive à queda. O cenário 2 da Parte D mostra o caso inverso, que é seguro: a agência gravou e caiu antes de responder, e ao voltar ainda sabia que estava em dúvida.

**O que significa ser idempotente aqui, e por que a rede torna isso obrigatório?** Receber a mesma mensagem duas vezes tem o mesmo efeito que receber uma. No `preparar`, uma participação que já existe devolve o mesmo voto sem reservar de novo. No `decidir`, só o que ainda está PREPARADO é aplicado. É obrigatório porque, quando uma resposta não chega, quem enviou não sabe se a mensagem se perdeu na ida ou se a resposta se perdeu na volta, e a única saída é reenviar. A reentrega da coordenadora faz isso a cada 3 s, e a resolução de dúvida chama `decidir` de novo para o mesmo `txId`. Sem idempotência, cada reenvio debitaria ou creditaria de novo.

**Por que o participante não pode abortar sozinho por timeout depois de votar SIM?** Porque ele não sabe o que a coordenadora decidiu. Votar SIM entrega a decisão à coordenadora. Se ela decidiu COMMIT e já entregou ao outro participante, que aplicou o crédito, um aborto unilateral aqui libera a reserva e o débito nunca acontece: o dinheiro aparece no destino sem sair da origem. Esperar é a única opção segura, e é exatamente o que causa o bloqueio do cenário 5. Antes do voto, ele pode recusar à vontade, porque um NAO força ABORT.

**Por que reservar em vez de debitar na fase 1?** Porque na fase 1 ainda não se sabe se a transação vai acontecer. Debitar direto exigiria desfazer o débito num ABORT, e nesse meio tempo o saldo mostrado e usado por outras operações estaria errado. Com a reserva, o saldo não muda até o COMMIT, mas o valor deixa de estar disponível. Sem reserva, duas transferências simultâneas de R$800 de uma conta com R$1000 receberiam SIM, porque cada `preparar` veria R$1000 disponíveis. As duas fariam COMMIT e o saldo terminaria em -R$600. Com a reserva, o primeiro SIM deixa R$200 disponíveis e o segundo `preparar` vota NAO por saldo insuficiente. O mesmo vale para saques, que olham o saldo disponível: no cenário 5, a conta 6 tinha saldo 860,00, mas só 800,00 disponíveis enquanto os R$60 estavam reservados.

## Parte C: O coordenador, a recuperação e a nova transferir

**Por que a coordenadora grava a decisão antes de comunicá-la?** Porque a decisão gravada é o ponto sem volta, e ela precisa sobreviver a uma queda. Se a ordem fosse inversa e a coordenadora caísse depois de mandar COMMIT para a agência 0 e antes de gravar, ela voltaria sem registro de decisão, aplicaria o aborto presumido e responderia ABORT para a agência 1, que estava em dúvida. A agência 0 já teria debitado e a 1 descartaria o crédito: dinheiro destruído. No cenário 4 aconteceu o caminho correto: a coordenadora caiu depois de gravar COMMIT e, ao voltar, entregou essa mesma decisão.

**Por que o aborto presumido é seguro, e presumir COMMIT não seria?** Uma transação que ficou em PREPARANDO nunca teve decisão gravada, e a coordenadora só envia a decisão depois de gravá-la. Então ninguém recebeu COMMIT e ninguém aplicou nada. No máximo, alguns participantes reservaram e estão em dúvida, e um ABORT só libera reservas. Presumir COMMIT não é seguro porque a coordenadora não sabe como os participantes votaram: algum pode ter votado NAO (saldo insuficiente, conta inexistente) ou nem ter recebido o `preparar`. Mandar COMMIT para ele seria pedir para aplicar algo que ele nunca prometeu, e o `decidir` responderia "transação desconhecida" enquanto o outro lado aplicava a parte dele.

**A mesma agência pode ser coordenadora e participante. Isso é um problema?** Para o protocolo, não. Os dois papéis usam estruturas diferentes no mesmo estado durável (`coordenacoes` e `participacoes`), e a coordenadora fala com a parte participante dela pela mesma rota HTTP que usa com as outras agências, com o mesmo timeout. No caso da conta de destino estar na líder, ela vota e grava como qualquer participante. A chave da participação é `txId:tipo`, o que também cobre o caso em que as duas contas estão na mesma agência e ela participa duas vezes da mesma transação (no teste da Parte E, a transferência da conta 6 para a 99 teve as duas participações na agência 0). O que muda é a falha: se essa agência cai, os dois papéis caem juntos, mas cada um se recupera do próprio registro (aborto presumido na coordenadora, consulta de dúvida no participante, que pergunta a si mesma depois de voltar).

**Comparando com o Sprint 2: que garantia o 2PC dá e que custo ele traz?** O Sprint 2 debitava e depois publicava a mensagem de crédito. Se a conta de destino não existisse, o crédito ia para a `fila-mortas` e o dinheiro sumia da origem. O 2PC garante atomicidade: ou as duas operações acontecem, ou nenhuma. No teste, a transferência para a conta 99 recebeu 422 e a conta 6 não perdeu nada. O custo:
- Latência: são duas idas e voltas pela rede, com gravação em disco a cada passo, e a resposta só sai depois do COMMIT. No Sprint 2, a resposta saía assim que a mensagem era publicada.
- Disponibilidade: se qualquer participante estiver fora do ar, a transferência aborta (cenário 1). No Sprint 2, a mensagem esperava na fila.
- Bloqueio: se a coordenadora cair na hora errada, o dinheiro fica reservado até ela voltar (cenário 5).
- Dependência da líder: sem líder eleita, nenhuma transferência acontece.

## Parte D: Testes de falha

Todos os cenários rodaram no Docker Compose, com as contas 6 (agência 0), 7 (agência 1) e 8 (agência 2), cada uma começando com R$1000. A líder foi a agência 2 do começo ao fim. O invariante foi conferido no fim de cada cenário com a soma dos saldos das três contas, que precisa dar R$3000,00, e com o total reservado, que precisa voltar a zero. Os horários dos eventos estão em UTC (o container) e os dos comandos em horário de Brasília.

**Cenário 1: participante fora do ar na fase 1.**
- O que fiz: `docker compose stop agencia-1` e uma transferência de R$50 da conta 6 para a 7.
- O que eu esperava: a líder não recebe o voto da agência 1 dentro de 2 s, conta como NAO e decide ABORT. A conta 6 não perde nada.
- O que observei: HTTP 422 com `"motivos":["Agência 1 não respondeu a tempo."]` e `"pendentesDeConfirmacao":[1]`. A conta 6 continuou com saldo 900,00 e reservado 0,00. A agência 1 ficou na lista de pendentes porque a líder ainda precisa entregar o ABORT a ela, o que a reentrega fez quando ela voltou.
- Invariante: soma 3000,00, reservado 0,00.

**Cenário 2: participante cai depois de votar SIM.**
- O que fiz: subi a agência 0 com `FALHA_2PC_0=participante-apos-votar` e transferi R$70 da conta 6 para a 7, com o pedido entrando pela agência 1.
- O que eu esperava: a agência 0 grava o SIM e cai antes de responder. A líder decide ABORT por timeout. O Docker reinicia a agência 0, que encontra a participação PREPARADO no disco, pergunta a decisão e libera a reserva.
- O que observei: HTTP 422, "Agência 0 não respondeu a tempo". No log do container, `[FALHA INJETADA] participante-apos-votar: derrubando a agência 0 agora`. Nos eventos:
  ```
  agencia-0 | [Vetor [53, 55, 102]] 2PC_VOTO_SIM {'txId': '0a1b89ba-...', 'operacao': {'tipo': 'DEBITO', 'idConta': 6, ...
  agencia-2 | [Vetor [50, 59, 105]] 2PC_VOTO_TIMEOUT {'txId': '0a1b89ba-...', 'agencia': 0}
  agencia-0 | [Vetor [3, 0, 0]] 2PC_RESOLVIDA_POR_CONSULTA {'txId': '0a1b89ba-...', 'decisao': 'ABORT'}
  agencia-0 | [Vetor [4, 0, 0]] 2PC_ABORT_APLICADO {'txId': '0a1b89ba-...', 'tipo': 'DEBITO', 'valor': 70.0}
  ```
  O `docker compose ps` mostrava a agência 0 "Up 9 seconds", ou seja, reiniciada pelo `restart: on-failure`. O vetor `[3, 0, 0]` depois da queda é o problema discutido na Parte A.
- Invariante: soma 3000,00, reservado 0,00.

**Cenário 3: coordenador cai antes de decidir.**
- O que fiz: subi a agência 2 com `FALHA_2PC_2=coordenador-antes-de-decidir` e transferi R$30 da conta 6 para a 7.
- O que eu esperava: os dois participantes votam SIM e reservam. A líder cai sem gravar decisão. Ao voltar, aplica o aborto presumido e os participantes, que estavam em dúvida, liberam a reserva.
- O que observei: HTTP 503 com "Coordenadora indisponível. Se a transferência chegou a ser decidida, ela será concluída; repita com o mesmo operacaoId para saber o resultado." Logo depois, a conta 6 mostrava saldo 900,00, reservado 30,00 e disponível 870,00. Dez segundos depois:
  ```
  agencia-2 | [Vetor [0, 0, 5]] 2PC_INICIO {'txId': '74a6ddc2-...', 'idOrigem': 6, 'idDestino': 7, 'valor': 30.0}
  agencia-2 | [Vetor [0, 0, 1]] 2PC_ABORTO_PRESUMIDO {'txId': '74a6ddc2-...'}
  agencia-0 | [Vetor [72, 85, 125]] 2PC_ABORT_APLICADO {'txId': '74a6ddc2-...', 'tipo': 'DEBITO', 'valor': 30.0}
  agencia-1 | [Vetor [67, 88, 125]] 2PC_RESOLVIDA_POR_CONSULTA {'txId': '74a6ddc2-...', 'decisao': 'ABORT'}
  agencia-1 | [Vetor [67, 89, 125]] 2PC_ABORT_APLICADO {'txId': '74a6ddc2-...', 'tipo': 'CREDITO', 'valor': 30.0}
  ```
  O ABORTO_PRESUMIDO tem vetor menor que o INICIO, apesar de ter acontecido depois, de novo porque o vetor zerou na reinicialização.
- Invariante: soma 3000,00, reservado 0,00.

**Cenário 4: coordenador cai depois de decidir COMMIT.**
- O que fiz: subi a agência 2 com `FALHA_2PC_2=coordenador-apos-decidir` e transferi R$40 da conta 6 para a 7 com `"operacaoId":"cenario-4"`. Depois repeti exatamente o mesmo pedido.
- O que eu esperava: a líder grava COMMIT e cai antes de avisar os participantes. Ao voltar, entrega o COMMIT. O primeiro pedido recebe erro, e a repetição devolve o resultado da transação original sem transferir de novo.
- O que observei: o primeiro pedido recebeu HTTP 503. Nos eventos:
  ```
  agencia-2 | [Vetor [85, 106, 138]] 2PC_DECISAO_COMMIT {'txId': 'a6bb5668-...'}
  agencia-2 | [Vetor [0, 0, 5]] 2PC_DECISAO_ENVIADA {'txId': 'a6bb5668-...', 'para': 0, 'decisao': 'COMMIT'}
  agencia-2 | [Vetor [93, 111, 137]] 2PC_DECISAO_ENVIADA {'txId': 'a6bb5668-...', 'para': 1, 'decisao': 'COMMIT'}
  agencia-2 | [Vetor [93, 117, 139]] 2PC_CONCLUIDA {'txId': 'a6bb5668-...', 'decisao': 'COMMIT'}
  ```
  A repetição respondeu HTTP 200 com `"resultado":"COMMIT"` e o mesmo `txId` a6bb5668. Os saldos ficaram 860,00 na conta 6 e 1140,00 na 7, ou seja, R$40 saíram uma vez só.
- Invariante: soma 3000,00, reservado 0,00.

**Cenário 5: o bloqueio.**
- O que fiz: subi a agência 2 com `FALHA_2PC_2=coordenador-antes-de-decidir`, desliguei o reinício automático dela (`docker update --restart=no`) e transferi R$60 da conta 6 para a 7. Depois de observar, religuei o reinício e subi a agência 2.
- O que eu esperava: os participantes votam SIM e ficam presos em PREPARADO, sem poder decidir, enquanto a líder estiver fora.
- O que observei: HTTP 503, a agência 2 "Exited (1)" e a conta 6 com saldo 860,00, reservado 60,00 e disponível 800,00. O `transacoes.py` mostrou:
  ```
  === Agência 0 (http://agencia-0:4071) ===
    [participante] 4be47058 DEBITO  conta 6 valor 60.0 estado=PREPARADO coordenador=2
  === Agência 1 (http://agencia-1:4072) ===
    [participante] 4be47058 CREDITO conta 7 valor 60.0 estado=PREPARADO coordenador=2
  === Agência 2 (http://agencia-2:4073) ===
    fora do ar
  ```
  As duas agências registraram `2PC_BLOQUEADA_AGUARDANDO_COORDENADOR` com `'coordenador': 2`. Enquanto isso, o Bully elegeu a agência 1 (TORNOU_LIDER às 15:58:29), e isso não destravou a transação, porque a decisão só existe no disco da agência 2. Quando a agência 2 voltou (15:58:42), ela retomou a liderança, aplicou o aborto presumido e a reserva sumiu: saldo 860,00, reservado 0,00.
- Invariante: soma 3000,00, reservado 0,00 depois da volta da coordenadora. Durante o bloqueio, a soma também era 3000,00: a reserva tira o dinheiro de circulação, mas não muda saldo nenhum.

**Um problema que os testes revelaram.** Numa execução anterior dos cenários, uma falha passageira de rede entre os containers fez as agências 0 e 1 se declararem líderes enquanto a 2 também era líder, e as três ficaram assim por mais de um minuto. O heartbeat de uma agência que se acha líder não verificava nada, então ninguém voltava atrás, e um pedido podia ser coordenado por agências diferentes dependendo de onde entrasse. Corrigi em `bully.py`: no heartbeat, a líder consulta as agências de ID maior e, se alguma responder, registra `LIDER_MAIOR_DETECTADA` e começa uma eleição, que devolve a liderança à maior. A execução registrada acima já roda com a correção. Para o 2PC isso não chega a quebrar a atomicidade, porque cada transação tem uma coordenadora só, gravada nos participantes, mas é exatamente o tipo de falha que o Bully com timeout não consegue evitar sozinho.

**No cenário 2, a coordenadora decidiu ABORT por timeout, mas o participante tinha votado SIM em disco. Por que isso não gera inconsistência?** Porque o SIM do participante não decide nada sozinho, só autoriza a coordenadora a decidir COMMIT. Quem decide é a coordenadora, e ela decidiu ABORT porque o voto não chegou dentro do prazo. O participante, ao voltar, está em dúvida e pergunta. A resposta é a decisão gravada, ABORT, e ele libera a reserva. O que o participante gravou é a disposição de aceitar COMMIT, não um COMMIT. A coordenadora "vence", e o participante fica sabendo pela consulta a `/2pc/status/{txId}` que a resolução de dúvida faz a cada 3 s.

**No cenário 5, o dinheiro fica preso. É uma falha de segurança (safety) ou de disponibilidade (liveness)?** De liveness. Nada de errado acontece: nenhum valor é criado ou destruído, a reserva impede que o dinheiro seja gasto duas vezes, e quando a coordenadora volta a transação termina do jeito certo. O que falta é progresso: a transação não termina e os R$60 ficam indisponíveis enquanto a coordenadora estiver fora. O 2PC escolhe segurança em vez de progresso, e é isso que motiva o 3PC e os protocolos de consenso como Paxos e Raft, que conseguem decidir com a maioria dos participantes.

**No cenário 4, o cliente recebeu erro, mas a transferência aconteceu. Isso é aceitável para um banco?** Não do jeito que está, porque a pessoa pode concluir que a transferência falhou e fazer outra. O erro precisa ser tratado como "resultado desconhecido", e a API precisa de uma forma de descobrir o resultado real. Na minha implementação, a mensagem do 503 avisa isso, e repetir o pedido com o mesmo `operacaoId` devolve o resultado da transação original, sem transferir de novo. No cenário 4, a repetição respondeu 200 com COMMIT. O comprovante da Parte F é a outra forma: com o `txId`, o cliente consulta `GET /comprovantes/{txId}`. Também daria para expor um `GET /transferencias/{txId}` público, que consulta o estado na coordenadora.

**Se a líder cair e o Bully eleger outra, quem resolve as transações da líder antiga?** No código do roteiro, e no meu, ninguém além da própria líder antiga quando ela voltar. As coordenações ficam no disco dela. A nova líder começa a coordenar transações novas, mas não conhece as antigas, e os participantes em dúvida continuam perguntando para a coordenadora gravada na participação, que está fora do ar. Se perguntassem para a nova líder, ela responderia ABORT para uma transação desconhecida, o que pode estar errado se a antiga gravou COMMIT. Então as transações ficam bloqueadas até a líder antiga voltar, como no cenário 5 (lá a agência 1 virou líder enquanto a 2 estava parada, e isso não destravou nada). Faltaria guardar o registro da coordenação num lugar que a nova líder consiga ler, replicado ou compartilhado, e um número de mandato para que a nova líder assuma as transações pendentes sem conflitar com a antiga se ela voltar.

## Parte E: Observabilidade das transações

O equivalente do `transacoes.js` é o `agencia/transacoes.py`. Ele consulta `/2pc/transacoes` e `/saga/sagas` de cada agência, com o token interno, e mostra o vetor atual, as coordenações (só na líder, com o voto de cada participante) e as participações, com o estado de cada uma. Uma agência que não responde aparece como "fora do ar". Para rodar dentro da rede do compose:

```bash
docker compose exec -T agencia-0 python transacoes.py
```

Trecho da saída depois dos testes de commit e abort (print `transacoes-js.png`):

```
=== Agência 2 (http://agencia-2:4073) ===
  vetor atual: [42, 49, 75]
  [coordenador]  89a9eab7 6->7 valor 100.0 estado=CONCLUIDA decisao=COMMIT  votos: ag0=SIM, ag1=SIM
  [coordenador]  86eb2283 7->8 valor 99999.0 estado=CONCLUIDA decisao=ABORT  votos: ag1=NAO, ag2=SIM
  [coordenador]  71549f42 6->99 valor 50.0 estado=CONCLUIDA decisao=ABORT  votos: ag0=SIM, ag0=NAO
```

A terceira linha mostra a mesma agência participando duas vezes da mesma transação: a conta 99 cairia na agência 0 (99 mod 3 = 0), que votou SIM no débito da conta 6 e NAO no crédito da conta 99. No cenário 5, foi o `transacoes.py` que mostrou as duas participações presas em PREPARADO e a coordenadora fora do ar.

**O estado das transações só cresce. Isso é um problema num sistema real?** É. O arquivo inteiro é regravado a cada mudança, então cada transferência fica mais lenta que a anterior, e o `/2pc/transacoes` devolve tudo de uma vez. A política que eu proporia: o participante pode apagar uma participação COMMITADO ou ABORTADO depois de um tempo, porque já aplicou o resultado. A coordenadora só pode apagar uma coordenação CONCLUIDA, porque todos os participantes já confirmaram. O cuidado com o aborto presumido é com a coordenação apagada antes da hora: se uma transação COMMIT for apagada enquanto algum participante ainda estiver em dúvida, a consulta dele vai receber "desconhecida", e a resposta para desconhecida é ABORT. Por isso só se apaga o que tem confirmação de todos (CONCLUIDA), e uma coordenação DECIDIDA nunca é apagada. Um banco real moveria esses registros para um histórico em vez de apagar.

**Em que situação o vetor ajuda a entender uma falha do 2PC que o horário de parede não ajudaria?** Quando os eventos acontecem em containers diferentes quase ao mesmo tempo. No cenário 2, a agência 0 registrou 2PC_VOTO_SIM com `[53, 55, 102]` e a líder registrou 2PC_VOTO_TIMEOUT com `[50, 59, 105]`. Pelo horário de parede, não dá para afirmar se a líder desistiu antes ou depois de o voto ser gravado, e um relógio adiantado num dos containers inverteria a ordem. Pelo vetor, os dois são concorrentes (53 > 50 na posição 0, mas 55 < 59 na posição 1): nenhuma mensagem da agência 0 chegou à líder depois do voto, então a líder decidiu sem ter visto o SIM. No caso normal, o vetor mostra o contrário: o 2PC_DECISAO_COMMIT da transferência de R$100, `[28, 38, 29]`, domina os dois votos SIM, `[27, 31, 25]` e `[19, 37, 26]`, o que prova que a decisão veio depois dos dois votos. O teste também mostrou o limite: depois de reiniciar, a agência 0 registrou 2PC_RESOLVIDA_POR_CONSULTA com `[3, 0, 0]`, que não domina a decisão ABORT da líder, embora tenha sido causado por ela. É a perda do vetor discutida na Parte A, somada ao fato de que a consulta de status não carrega vetor.

## Parte F: Nuvem local com LocalStack

**Onde está a idempotência da Lambda gerar-comprovante, e quando a mesma mensagem chega duas vezes?** No `put_item` do DynamoDB, com `ConditionExpression="attribute_not_exists(txId)"`: a segunda gravação do mesmo `txId` lança `ConditionalCheckFailedException`, que a função trata como "já registrado" e segue. O `put_object` no S3 usa a chave `comprovantes/<txId>.json`, então reescrever o mesmo comprovante não cria um segundo. Um cenário concreto: a Lambda processa o lote, grava o comprovante e o índice, e o container dela é encerrado antes de devolver a resposta (ou passa do tempo limite). O SQS não recebe a confirmação, a mensagem volta a ficar visível depois do visibility timeout e é entregue de novo. Outro: duas instâncias da Lambda recebem a mesma mensagem, o que o SQS padrão permite.

**Por que usar batchItemFailures em vez de lançar exceção?** Uma exceção faz o lote inteiro falhar, e todas as mensagens voltam para a fila, inclusive as que já tinham virado comprovante. Elas seriam processadas de novo (seguro só por causa da idempotência, mas trabalho repetido), e uma mensagem com defeito permanente faria o lote inteiro voltar até o limite de tentativas. Com `batchItemFailures`, só os ids listados voltam. No teste com o moto, mandei um lote de quatro mensagens: um evento, a reentrega do mesmo evento, uma mensagem que não era JSON e um segundo evento. A função devolveu `{'batchItemFailures': [{'itemIdentifier': 'm3'}]}`, só a inválida, e o DynamoDB terminou com 2 itens, um por `txId`, então a reentrega não duplicou nada.

**Se a coordenadora cair entre gravar a decisão e publicar o evento, o comprovante não existe. Isso é aceitável? Como o padrão outbox resolveria?** Para um banco, não. A transferência aconteceu e a pessoa não consegue o comprovante. O mesmo acontece com a nuvem fora do ar, como no print `nuvem-fora-do-ar.png`: com o LocalStack parado, a transferência de R$10 respondeu 200 (o 2PC levou 40 ms, de 2PC_INICIO a 2PC_CONCLUIDA), a publicação falhou com `EndpointConnectionError` e, depois que o LocalStack voltou, `GET /comprovantes/{txId}` respondeu 404. O registro da falha só apareceu 8 s depois do COMMIT, porque com o container parado a busca pelo nome `localstack` demora e o `connect_timeout` do boto3 não cobre a resolução de nome. Como a publicação roda numa thread separada, isso não atrasou a transferência. No padrão outbox, o evento é gravado junto com a decisão, na mesma escrita atômica. Aqui seria uma lista `outbox` no `estado-agencia-<id>.json`, preenchida no mesmo `salvar()` que grava `estado: DECIDIDA`. Uma thread separada lê a outbox, publica no SNS e só remove o evento depois que o SNS confirmar. Se a agência cair, a outbox está no disco e a publicação continua quando ela voltar. Se o LocalStack estiver fora, a thread tenta de novo depois. A publicação passa a ser "pelo menos uma vez", e a idempotência da Lambda já cobre as duplicatas.

**Containers para a coordenação e serverless para o comprovante: o que cada modelo facilita ou dificulta?**
- Estado: a coordenação precisa de estado durável local (promessas, decisões, reservas) e de um processo vivo, com threads de reentrega e resolução de dúvida rodando o tempo todo. Container com volume resolve isso. Uma Lambda não tem disco que sobreviva entre invocações nem processo rodando entre eventos.
- Escala: a Lambda escala sozinha com o tamanho da fila, e o comprovante é um trabalho independente por mensagem, sem estado. Os containers das agências não escalam assim, porque cada um é dono de uma partição.
- Custo: a Lambda custa por invocação e fica parada de graça. O container custa enquanto estiver no ar, mas a agência precisa estar sempre no ar para responder ao heartbeat e ao 2PC.
- Latência: no teste, o comprovante da transferência de R$25 foi emitido 2,6 s depois da decisão (`decididaEm` 15:59:00.22, `emitidoEm` 15:59:02.81), somando SNS, SQS, a espera do lote e a execução da Lambda. Para um comprovante isso não importa. Num 2PC, o voto tem prazo de 2 s.

O 2PC dentro de uma função serverless seria uma má ideia porque o protocolo depende de lembrar promessas e decisões entre mensagens e de um processo que continue tentando entregar a decisão. A função pode ser encerrada no meio da fase 2, não tem onde gravar o voto antes de responder (teria que usar um banco externo para tudo), e o tempo limite e a partida a frio fariam votos estourarem o prazo e virarem NAO.

**Um aspecto em que a AWS real se comportaria diferente do LocalStack.** Permissões. No LocalStack, o papel `lambda-role` foi criado sem nenhuma política, e mesmo assim a Lambda gravou no S3 e no DynamoDB e leu a fila, porque o IAM não é aplicado por padrão. Na AWS real, a mesma função falharia com AccessDenied até o papel receber permissões de `s3:PutObject`, `dynamodb:PutItem`, `sqs:ReceiveMessage`/`DeleteMessage` e de escrita no CloudWatch Logs. A assinatura do SNS na fila também precisaria de uma política na fila autorizando o tópico a enviar mensagens, e o API Gateway precisaria da permissão de invocar a Lambda, que no `init.sh` eu adicionei mas que o LocalStack não verifica. Também mudam a latência (rede real entre os serviços), os limites (concorrência da Lambda, tamanho de lote) e o custo, que no LocalStack é zero.

## Funcionalidade adicional: Saga com compensação

Escolhi a primeira sugestão do roteiro: a Saga como alternativa ao 2PC, selecionável por transferência com `"modo": "saga"` no corpo do `POST /transferencias`. O padrão continua sendo o 2PC.

**Como funciona.** A líder orquestra três transações locais, cada uma aplicada e gravada na hora pela agência dona da conta, sem reserva:
1. DEBITO na agência da conta de origem. Se for recusado (saldo insuficiente, conta inexistente), a saga termina como FALHOU e nada precisa ser desfeito.
2. CREDITO na agência da conta de destino. Se for aplicado, a saga termina como CONCLUIDA.
3. ESTORNO, a compensação: se o crédito for recusado, a agência de origem devolve o valor. A saga passa por COMPENSANDO e termina como COMPENSADA.

Os estados são INICIADA, DEBITADA, CONCLUIDA, COMPENSANDO, COMPENSADA e FALHOU, e ficam no `estado-agencia-<id>.json` da líder. Cada passo é idempotente pela chave `sagaId:passo`: um passo repetido devolve o resultado gravado sem aplicar de novo. A agência só aceita um ESTORNO se o DEBITO daquela saga foi aplicado nela, para uma compensação nunca criar dinheiro. Se um passo não tem resposta (agência fora do ar), a saga fica no estado em que está e a líder tenta de novo a cada 3 s, inclusive depois de reiniciar. A resposta HTTP é 200 para CONCLUIDA, 422 para COMPENSADA ou FALHOU e 202 quando ainda está em andamento. O resultado final também vai para o SNS, então a saga gera comprovante como o 2PC.

O código está em `agencia/app/services/saga.py` e as rotas internas em `agencia/app/routers/saga.py` (`/saga/passo`, `/saga/orquestrar`, `/saga/sagas`).

**O que os testes mostraram.** No Docker (print `funcionalidade-adicional.png` e as duas últimas cenas do vídeo):
- R$20 da conta 6 para a 7: HTTP 200, CONCLUIDA.
- R$35 da conta 6 para a conta 99, que não existe: HTTP 422, COMPENSADA. Os eventos mostram o débito aplicado, o crédito recusado e o estorno:
  ```
  agencia-2 | [Vetor [131, 148, 197]] SAGA_INICIO {'sagaId': 'd87a28eb-...', 'idOrigem': 6, 'idDestino': 99, 'valor': 35.0}
  agencia-0 | [Vetor [133, 148, 198]] SAGA_DEBITO_APLICADO {'sagaId': 'd87a28eb-...', 'idConta': 6, 'valor': 35.0, ...
  agencia-2 | [Vetor [134, 148, 200]] SAGA_DEBITADA {'sagaId': 'd87a28eb-...', 'motivo': None}
  agencia-0 | [Vetor [136, 148, 201]] SAGA_CREDITO_RECUSADO {'sagaId': 'd87a28eb-...', 'idConta': 99, ...
  agencia-2 | [Vetor [137, 148, 203]] SAGA_COMPENSANDO {'sagaId': 'd87a28eb-...', 'motivo': 'Conta 99 não encontrada.'}
  agencia-0 | [Vetor [139, 148, 204]] SAGA_ESTORNO_APLICADO {'sagaId': 'd87a28eb-...', 'idConta': 6, 'valor': 35.0, ...
  agencia-2 | [Vetor [140, 148, 206]] SAGA_COMPENSADA {'sagaId': 'd87a28eb-...', 'motivo': None}
  ```
  Aqui o vetor conta a história inteira: cada evento domina o anterior.
- R$15 da conta 6 para a 7 com a agência 1 parada: HTTP 202 com `"resultado":"DEBITADA"`, e a conta 6 já mostrava 790,00. A líder registrou `SAGA_PASSO_SEM_RESPOSTA` para o crédito duas vezes. Quando a agência 1 voltou, o crédito foi aplicado e a saga terminou como CONCLUIDA, sem nenhum pedido novo do cliente.
- A soma no fim foi 3000,00, com reservado 0,00.

Nos testes locais com três processos, também derrubei a líder com `FALHA_2PC_2=orquestrador-apos-debitar`, logo depois de o débito ser aplicado. Ao voltar, ela encontrou a saga DEBITADA no disco, retomou pelo crédito e concluiu. O débito não foi repetido, por causa da chave `sagaId:passo`.

**Comparação com o 2PC.**
- Bloqueio: a saga não bloqueia. Nenhum participante fica esperando uma decisão, porque cada passo é definitivo assim que é aplicado. Se a orquestradora cai, ela retoma do disco, e os participantes não ficam com nada preso. No cenário 5 do 2PC, os R$60 ficaram indisponíveis até a coordenadora voltar.
- Isolamento: a saga perde. O estado intermediário fica visível. No teste com a agência 1 parada, os R$15 saíram da conta 6 e ainda não tinham chegado à 7: durante esses segundos, a soma das contas era 2985,00. No 2PC, a soma nunca muda, nem durante o bloqueio. Na saga, o invariante só vale quando todas as sagas terminam.
- Desfazer: no 2PC, um ABORT só libera uma reserva, e para o cliente é como se nada tivesse acontecido. Na saga, a compensação é uma operação nova. O extrato mostraria o débito e o estorno, e nesse meio tempo o dinheiro podia ter sido gasto, porque a conta 6 ficou com R$35 a menos entre o débito e o estorno. Por isso o ESTORNO só credita e nunca pode ser recusado por saldo.
- Disponibilidade: com a agência de destino fora do ar, o 2PC aborta (cenário 1) e o cliente precisa tentar de novo. A saga aceita o pedido, debita e conclui o crédito quando a agência voltar.
- Resposta ao cliente: no caminho feliz, as duas fazem um número parecido de chamadas. Com falha, o 2PC responde com um resultado final (ABORT), e a saga pode responder 202, deixando o cliente sem saber o resultado até consultar de novo.

Para um banco, eu deixaria o 2PC nas transferências entre contas, onde o cliente espera ver o resultado na hora e uma soma momentaneamente errada é inaceitável, e usaria a saga em operações longas que passam por sistemas que não podem reservar (um pagamento que depende de um parceiro externo, por exemplo).

## Uso de IA

Usei o Claude (Anthropic), pelo Claude Code, como apoio neste sprint, conforme a nota de transparência do roteiro. Ele leu o roteiro, adaptou o código de referência em Node para o backend em Python, implementou a Saga, escreveu os scripts de teste que sobem as 3 agências e injetam as falhas, executou os cenários no Docker e no LocalStack, gerou os prints a partir da saída real dos comandos e montou o vídeo. Revisei o código, os resultados dos testes e estes textos, e sou capaz de explicar cada trecho entregue.
