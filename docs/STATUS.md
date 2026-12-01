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

## Fase 3 — Consultas de dispositivos e incidentes

- Consultas autenticadas e paginadas disponíveis em localhost, com credencial de leitura restrita a um agente. Estado fica desconhecido após 180 s sem heartbeat. Perda do agente não abre incidentes de dispositivos.
- Dezoito testes do agente e nove do backend passaram. As consultas cobrem escopo, paginação, dado desatualizado e reconstrução após eventos fora de ordem.

## Fase 3 — Snapshots de sondagem

- Cada dispositivo mantém a última sondagem pendente. O servidor recebe horário, estado e duração mesmo quando o estado permanece igual. Snapshots atrasados não substituem registros mais recentes.
- Dezenove testes do agente e onze do backend passaram. Em loopback, duas sondagens feitas com a API fora do ar geraram uma transição e um snapshot. Após a sincronização, a API mostrou o horário e a duração da segunda sondagem.

## Fase 3 — Retenção de eventos

- Limpeza automática ao iniciar a API e a cada hora, com janela padrão de 90 dias. O histórico conserva a observação e a transição necessárias no limite da janela.
- Vinte testes do agente e quinze do backend passaram. A limpeza foi validada em bancos temporários com incidentes abertos, incidentes que atravessam o corte, reenvio de eventos expirados e conflito de conteúdo.
- Fase 3 concluída no protótipo local. Medir o crescimento dos resumos de deduplicação antes da operação comercial. A retenção de métricas agregadas depende da criação de um histórico de métricas.

## Fase 4 — Primeiro dashboard local

- Dashboard em Vue 3, Vite e TypeScript, com busca, filtro por estado, última observação e ações por equipamento. Os incidentes aparecem em aberto ou em uma lista de até dez casos recentes.
- A leitura usa proxy local do Vite e credencial retida no servidor. A interface distingue falta de resposta de observação sem confirmação.
- Dois testes de lógica e o build passaram. O Chrome validou com dados sintéticos a integração da API, a busca, os detalhes, os incidentes e o layout em 1280, 390 e 320 px. Falta validar a compreensão com uma pessoa sem conhecimento técnico.
- O usuário abriu o dashboard no notebook e autorizou o ensaio com seis dispositivos reais. Todos responderam às sondagens iniciais. O painel recebeu seis transições e seis snapshots. O ensaio usou bancos temporários e mantém os IPs individuais fora do repositório.
- A saúde da internet e do agente poderá ser detalhada quando a API expuser a telemetria correspondente.

## Fase 5 — Alertas simulados

- Queda e recuperação geram registros simulados no SQLite, acessíveis pela CLI. Eventos repetidos, históricos ou recebidos fora de ordem e perda do heartbeat não geram uma nova queda.
- Vinte testes do agente e dezenove do backend passaram. O ensaio local da CLI confirmou uma queda e uma recuperação após reabrir o banco e reenviar o mesmo lote.

## Fase 5 — Pausa e relatórios

- A CLI aplica ou encerra pausas por dispositivo. Eventos continuam no histórico e alertas suprimidos durante a pausa não são reenviados.
- Exportação de relatório técnico HTML/CSV por agente com horários UTC, evidências, observações e limitações.
- Vinte testes do agente e vinte e três do backend passaram. O ensaio com banco temporário conferiu os comandos de pausa e os dois formatos.

## Fase 5 — Canal Telegram

- Implementado emissor HTTPS opcional com vínculo por agente, registro de tentativas, respeito a pausas e tratamento de 429 ou entrega incerta. Vinte testes do agente e vinte e oito do backend passaram.
- O usuário confirmou em 30/11/2026 a chegada de um alerta de queda e um de recuperação no Telegram. O emissor registrou `sent` para os dois eventos fictícios. A Fase 5 foi concluída no protótipo local.

## Fase 6 — Modelo e isolamento no banco

- Schema PostgreSQL implementado para empresas, sites, usuários, associações, agentes e dispositivos. O ensaio com duas empresas confirmou consultas isoladas, escrita cruzada bloqueada, vínculo cruzado rejeitado e acesso negado sem empresa associada.
- Duas conexões independentes autenticaram por SCRAM. A senha de uma empresa foi rejeitada no login da outra. Vinte testes do agente e trinta testes do backend SQLite passaram.
- O teste usou PostgreSQL 16.15 extraído em `/tmp`, sem instalação global ou serviço persistente. O plano de migração está em `docs/ARCHITECTURE.md`.

## Fase 6 — Sessões HTTP e papéis

- API PostgreSQL experimental com sessão emitida pelo operador, validade e revogação. Os papéis proprietário e técnico podem cadastrar dispositivos. O papel leitor pode consultá-los.
- Três testes HTTP integrados ao PostgreSQL passaram com duas empresas fictícias. Confirmaram leitura e escrita próprias, bloqueio de acesso cruzado, restrição por papel e rejeição de sessões ausentes, forjadas, vencidas e revogadas.
- A API operacional do dashboard permanece no SQLite. Login de usuário, revogação de tokens de agente no PostgreSQL, migração, auditoria, limites, backup e restauração seguem pendentes.

## Fase 6 — Migração dos vínculos

- CLI migra agentes e dispositivos de uma cópia SQLite com mapeamento de empresa e site explícito. A simulação é o padrão. O relatório apresenta totais conciliados por escopo.
- Quatro testes PostgreSQL com dados sintéticos passaram. Confirmaram rollback, reexecução sem duplicatas, rejeição de vínculo cruzado, preservação de revogação e leitura de cadastro legado sem metadados. Nenhum banco em uso recebeu dados.
- A migração de histórico, a troca da API operacional para PostgreSQL e a emissão e revogação dos tokens de agente no PostgreSQL ainda estão pendentes.

## Fase 6 — Tokens de agente e heartbeat PostgreSQL

- CLI administrativa emite e gira tokens de agentes ativos e permite revogá-los. A API experimental grava horário e versão pelo endpoint de heartbeat.
- Quatro testes HTTP com PostgreSQL passaram. O heartbeat atualizou apenas o agente autenticado e recusou a credencial após rotação ou revogação.
- O dashboard operacional continua no SQLite. Faltam ingestão e migração do histórico, auditoria, limites, backup e restauração.

## Fase 6 — Ingestão PostgreSQL

- Eventos e snapshots entram pela API experimental com autorização por agente e limites de lote. As tabelas de telemetria usam RLS e referências compostas.
- Cinco testes HTTP com PostgreSQL passaram. A suíte confirmou reenvio concorrente sem duplicatas, conflito, rollback, rejeição de outro agente da mesma empresa, rejeição de outra empresa e snapshot fora de ordem.
- O dashboard operacional continua no SQLite. A retenção central, os incidentes e os alertas ainda precisam ser integrados ao fluxo PostgreSQL.

## Fase 6 — Migração do histórico

- O modo `--history` migra eventos, snapshots e recibos de expiração. Cinco testes de migração e cinco testes HTTP com PostgreSQL descartável passaram.
- Reexecução e reenvio preservam o histórico sem duplicatas. A confirmação de expiração mantém eventos removidos fora da lista ativa. Nenhum banco em uso recebeu dados.

## Fase 6 — Operação e restauração

- Dashboard conectado à API PostgreSQL pelo proxy local do Vite em ensaio sintético. Dispositivos, incidentes e alertas foram consultados com sessão restrita à empresa e ao site.
- A ingestão PostgreSQL gera alertas e respeita pausa. O emissor Telegram foi validado com transporte simulado. O envio real do Telegram já foi validado no backend SQLite da Fase 5.
- Retenção, auditoria de credenciais e cadastro, e cota de 120 requisições por minuto por agente verificadas. Backup restaurado em uma segunda instância e conciliado com a origem. Logins SCRAM restaurados preservaram o isolamento.
- O dashboard em uso permanece no SQLite. A troca operacional com dados em uso e um teste real do Telegram via PostgreSQL seguem como validações de implantação. O acesso local à API PostgreSQL usa sessões emitidas pelo operador.

## Fase 7 — Instalador e serviço Linux

- Instalador por usuário com atualização por versão e remoção preservando configuração e banco. As unidades foram verificadas com systemd 255. Dois testes de empacotamento passaram junto com os outros vinte testes do agente.
- Ensaio descartável com unidades transitórias e API fictícia em loopback. O systemd reiniciou a sondagem com novo PID, e o agente conservou o estado no SQLite, enviou heartbeat e esvaziou a fila de eventos e snapshots. A ativação persistente no perfil do usuário não foi exercitada.

## Fase 7 — HTTPS e serviço de boot

- O agente conecta a destinos remotos por HTTPS validado. Ensaio local com certificado descartável aceitou a cadeia confiável, rejeitou CA desconhecida e nome divergente, preservou a fila durante a indisponibilidade e sincronizou após a volta. Vinte e quatro testes do agente passaram.
- Unidades de sistema com conta não privilegiada passaram por instalação e validação estática em diretório descartável. A tentativa de iniciar uma unidade no gerenciador de sistema exigiu autenticação administrativa. O perfil testado não tem linger habilitado e sua configuração foi preservada.
- Próximo passo: ensaiar o boot sem login em uma máquina autorizada com acesso administrativo e validar a API HTTPS de teste. O piloto também depende de estabelecimento autorizado e acompanhamento definido.
