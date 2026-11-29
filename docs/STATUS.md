# Situação do projeto

## Fase 0

- Ambiente verificado em Linux Mint 22.3, x86-64, com 8 CPUs lógicas, 7,5 GiB de RAM e 9,6 GiB livres em disco na inspeção de 29/11/2026. A partição estava com 96% de ocupação.
- Python, SQLite e `unittest` disponíveis. A consulta SQLite em memória retornou `1`. `pytest` estava ausente e nenhuma instalação foi necessária.
- Documentação do ambiente, contratos propostos, ameaças e decisões registrada. Nenhum serviço contratado.
- Primeiro commit `41f4eaf` registrado em `main`, com remoto `origin` configurado.
- Entrevistas realizadas nesta fase: 0 de 5. Pesquisa de concorrentes pendente antes de posicionar o produto.

## Roteiro de validação comercial

Recrutar pelo menos cinco potenciais clientes independentes, entre pequenos estabelecimentos ou prestadores de suporte, sem usar contatos ou dados da empregadora sem autorização expressa. Registrar perfil, evidências e objeções de forma resumida e sem dados técnicos identificáveis.

1. Conte sobre a última vez em que um equipamento de rede atrapalhou seu trabalho. O que parou e quem percebeu?
2. Quanto tempo levou para descobrir o que aconteceu, chamar ajuda e voltar a operar? Quantas vezes aconteceu nos últimos três meses?
3. Que vendas, atendimentos ou horas de trabalho foram afetados? Qual foi o custo aproximado, se souber?
4. Como você detecta e resolve isso hoje? Quem recebe o chamado e que informações costuma pedir?
5. Depois de entender o processo atual, apresentar a hipótese de R$ 49,90 por mês por estabelecimento com até 50 dispositivos. Quem decidiria a compra? O que teria de acontecer em um piloto para justificar esse gasto?

Registrar separadamente o relato de incidentes, as estimativas de impacto e a disposição declarada a pagar. Comparar Zabbix, PRTG, Checkmk, Uptime Kuma e ferramentas MSP quanto a licença, preço, limites e esforço de operação antes de posicionar o produto.

## Fase 1 — Primeiro incremento

- CLI local com cadastro manual de IPv4 e IPv6, listagem JSON e observações simuladas. SQLite persiste identidade, estado, sequência e horário em UTC.
- Limiar padrão de três falhas e duas respostas consecutivas. A bateria automatizada verifica três dispositivos fictícios, sequências interrompidas, limiares personalizados, entradas inválidas e reabertura do banco em processos distintos.
- A montagem de `.git` nesta sessão é somente leitura. As alterações deste incremento estão no diretório de trabalho.

## Fase 1 — Sondagens e scheduler

- A CLI executa ICMP ou TCP para dispositivos informados por ID. O modo contínuo repete ciclos e o modo `--once` facilita diagnóstico.
- Os sete testes automatizados passaram. Em loopback com permissão local, ICMP respondeu e TCP retornou sucesso com uma porta aberta e falha após o fechamento da porta. O sandbox padrão bloqueou a abertura de sockets.
- Ensaio curto com o roteador e dois dispositivos da rede própria. Foram três ciclos ICMP em intervalos de 5 s, com nove respostas ao todo. Os três chegaram a `online` no segundo ciclo e permaneceram nesse estado ao reabrir o SQLite.
- O processo do ensaio usou 0,13 s de CPU em 13,01 s de execução e atingiu 16.640 KiB de memória residente. Os números são de uma única execução curta com três alvos.
- Em um ensaio separado, um serviço TCP temporário em loopback confirmou a transição para `unavailable` na terceira falha e a recuperação na segunda resposta. O estado `online` permaneceu no SQLite após encerrar o agente.
- Permanecem pendentes as medições com 10 e 50 dispositivos e a reprodução controlada de ICMP filtrado em equipamento físico.

## Fase 2 — Primeiro incremento de descoberta

- Descoberta IPv4 implementada para interface e sub-rede explicitamente autorizadas. Nove testes automatizados passaram.
- Uma passagem autorizada na rede Wi-Fi /24 terminou em 26,4 s. Encontrou o notebook, o roteador e três endereços adicionais com resposta ICMP. Um sexto endereço apareceu apenas na tabela de vizinhos. Os IPs individuais do ensaio ficam fora da documentação versionada.
- Na repetição feita pelo usuário, os seis endereços apareceram. O endereço que antes constava apenas no cache também respondeu por ICMP. O inventário informado foi notebook, interruptor Wi-Fi, Roku, TV Box, celular e roteador. O vínculo entre os IPs e os quatro aparelhos além do notebook e do roteador ainda está pendente.

## Fase 2 — Diagnóstico de conectividade

- Diagnóstico pontual implementado com evidências por verificação e hipóteses com confiança explícita.
- Doze testes automatizados passaram. O gateway respondeu à verificação real por ICMP. TCP externo e resolução de domínio também passaram no teste integrado autorizado com google.com.br, youtube.com.br, netflix.com e cloudflare.com. O teste abriu uma conexão TCP na porta 443 por domínio e verificou a resolução pelo sistema.
- O ensaio curto pendente com três aparelhos foi executado e está registrado na Fase 1.

## Fase 3 — Primeiro incremento

- API FastAPI em localhost com `POST /v1/agents/heartbeat`, `GET /health`, provisionamento e revogação individuais. O SQLite guarda o digest do token, a versão do agente e o horário UTC recebido.
- Quatro testes automatizados do backend e doze testes do agente passaram. O ensaio HTTP com Uvicorn confirmou 200 para a credencial válida e 401 para credenciais ausentes, inválidas e revogadas. A revogação ocorreu com o servidor em execução.
- Dependências instaladas apenas em `.venv` e versões fixadas no arquivo de requisitos. O teste usou um banco temporário e credenciais descartáveis.

## Fase 3 — Emissor de heartbeat

- O agente envia heartbeats manualmente com `--once` ou continuamente, com intervalo padrão de 60 s e token fora do código.
- Dezesseis testes do agente e quatro do backend passaram. No ensaio em localhost, o emissor registrou a API indisponível, enviou dois heartbeats periódicos quando a API subiu, confirmou o modo `--once` e encerrou ao receber 401 após a revogação.

## Fase 3 — Fila e ingestão idempotente

- Transições locais entram na fila SQLite e são sincronizadas pela CLI. A API autentica o agente, verifica o vínculo do dispositivo e confirma os UUIDs gravados.
- Ensaio com a API fora do ar e reiniciada confirmou a retenção de dois eventos. Um recibo foi descartado de propósito. O reenvio esvaziou a fila e deixou somente os dois registros originais no servidor.
- Dezoito testes do agente e seis do backend passaram. Os testes cobrem fila cheia, recibo incompleto, repetição, conflito, lote inválido e dispositivo fora do escopo.

## Próximo incremento

Implementar as consultas autenticadas de dispositivos e incidentes e a política de retenção. A sincronização de snapshots segue pendente.
