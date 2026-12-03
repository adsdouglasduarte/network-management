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

## Fase 7 — Ensaio ponta a ponta

- O agente instalado em diretório temporário usou a API PostgreSQL real por HTTPS em loopback. Na interrupção, a queda ficou na fila local. Ao religar a API, a fila foi confirmada e esvaziada. O PostgreSQL guardou a sequência disponível, sem resposta e recuperado, o snapshot final e dois alertas pendentes.
- Boot sem login validado no notebook em 30/11/2026. O serviço de sistema iniciou e registrou uma sondagem bem-sucedida em loopback às 23:36:05, antes da abertura da sessão gráfica às 23:36:07 (horário local). O ensaio de boot cobriu somente a sondagem.
- Telegram via PostgreSQL validado em 30/11/2026. O usuário confirmou o recebimento dos dois alertas fictícios no chat autorizado, queda às 23:40 e recuperação às 23:41 (horário local). O ensaio usou um banco descartável.
- Ambiente persistente do piloto local preparado no notebook com PostgreSQL, API e dashboard em loopback. Na primeira referência após conciliar o cadastro, seis dispositivos tinham observações, cinco estavam disponíveis e um estava sem resposta, com incidente em aberto.
- No piloto local, o usuário escolheu confirmar queda e recuperação na primeira sondagem correspondente, mantendo a coleta a cada 60 s. A fila verifica envio a cada segundo quando ociosa e a GUI consulta a API a cada 5 s. O Telegram do piloto retornou HTTP 403 para um destino diferente do chat validado no ensaio. Foi preparada a troca explícita do destino para alertas novos. Em 01/12/2026, queda e recuperação de um dispositivo real foram recebidas no Telegram às 00:25 e 00:26 (horário local). O PostgreSQL confirmou as duas entregas com estado `sent`.
- Após um reboot do notebook, o banco persistente conservou o cadastro, mas os processos temporários e os binários PostgreSQL em /tmp ficaram indisponíveis. A GUI foi restaurada e um serviço systemd de usuário foi habilitado para iniciar PostgreSQL, API, coletor e Vite no próximo login. Um reinício do próprio serviço confirmou a retomada com os seis dispositivos e suas observações.
- Em 01/12/2026, o usuário confirmou que o painel voltou após reiniciar o notebook e entrar no Linux. O emissor do Telegram ficou desligado nesse ensaio e continua com ativação manual. Antes de um piloto externo, confirmar o estabelecimento autorizado e a disponibilidade do endpoint HTTPS nesse ambiente.

## Plano de piloto de 30 dias

1. Confirmar o estabelecimento, os equipamentos autorizados, o responsável técnico e o canal de suporte. Definir a janela de manutenção e a forma de suspender a coleta usando o serviço Linux.
2. Antes de começar, validar a inicialização sem login, a conexão HTTPS, o isolamento e uma restauração da instância autorizada. Registrar uma referência inicial com três dispositivos e revisar os alertas gerados.
3. Durante 30 dias, registrar horas monitoradas, incidentes confirmados, alertas úteis, falsos positivos, tempo até diagnóstico e esforço de suporte. Ao encerrar, revisar com o responsável a utilidade, a disposição a pagar e a decisão de continuar, ajustar ou parar.

### Piloto local em andamento

- Início em 01/12/2026 às 00:38 e revisão prevista para 31/12/2026 às 00:38, no horário de São Paulo.
- Referência de início: seis dispositivos com observação, quatro disponíveis, dois sem resposta e dois incidentes em aberto. Esse retrato é apenas a referência inicial.
- O acompanhamento atual usa a GUI e o histórico. O Telegram está com ativação manual e ficou fora da referência inicial. Registre períodos em que o notebook ficou desligado ou suspenso, além de incidentes confirmados e falsos alarmes.
- A sessão do painel é renovada a cada 12 horas. Foi verificado que o painel continua lendo os dados após a substituição da credencial e a revogação da sessão anterior.

Para repetir a leitura do piloto pela API local do painel, execute na raiz do projeto:

```sh
python3 scripts/pilot-report.py --since 2026-12-01T00:38:06-03:00
```

O primeiro relatório, às 00:39 de 01/12/2026, encontrou dois incidentes abertos antes do começo do piloto e nenhum novo desde o início. Quatro dos seis dispositivos estavam disponíveis. As durações são calculadas a partir das transições observadas. Falsos positivos e tempo de diagnóstico dependem de confirmação humana.

O piloto externo ainda não começou.

## Capacidades atuais do piloto em 02/12/2026

Os tempos vigentes, as regras de alerta e os procedimentos de uso estão no [guia de operação do piloto](OPERACAO-PILOTO.md).

| Área | Situação |
|---|---|
| Descoberta e DHCP | O piloto deriva a LAN de uma interface física ativa, redescobre a cada dois minutos e inclui novos dispositivos automaticamente. A migração de identidade foi aplicada. MAC confirmado mantém UUID, nome e histórico durante troca de IP. O `192.168.18.15` apareceu automaticamente e teve o MAC confirmado no piloto. A troca e a reutilização de IP foram validadas em simulação. |
| Controle de dispositivos | Pausa e retomada do monitoramento, arquivamento manual de aparelhos sem resposta e restauração com preservação de histórico. |
| Diagnóstico local e público | Diagnóstico geral, por equipamento, URL e IPv4 público. O painel mostra rota, ICMP, MTR, traceroute, perda, RTT e jitter quando disponíveis. O diagnóstico de URL acrescenta DNS, TCP, TLS e HTTP. |
| VPN, Wi-Fi e saúde da internet | Rotas padrão, túneis detectados, Wi-Fi do cache, Google e Cloudflare por destino e IPv4, ASN e organização de saída pelo IPinfo. A saída observada pelo agente pode ser a VPN. |
| Portas internas | Até quatro dispositivos elegíveis do inventário, com TCP ou UDP, porta específica ou conjunto padrão. Há 16 portas TCP e cinco UDP nos conjuntos padrão. Uma consulta real ao DNS UDP do roteador foi reportada como inconclusiva por falta de resposta. |
| Portas externas | O piloto usa a API pública HTTPS do PortChecker.io para TCP. A lista acompanha o IPv4 e ASN observados e inclui WANs cadastradas. A medição é refeita antes da chamada. |
| Perfil | Foto, capa, tema e cor escolhida no retângulo cromático, com preferências locais por conta. |

### Pendências para depois da revisão

- Arquivamento automático de visitantes após 30 dias, usando a última presença confirmada. O arquivamento manual está disponível.
- Cobertura integral de redes maiores que /24 e validação do vínculo de identidade em ambientes com MAC aleatório ou compartilhado.
- Medição individual de cada WAN e comparação do IPv4 WAN do roteador com a saída pública para analisar NAT a montante ou possíveis cenários de CGNAT.
- Execução sob demanda no agente quando ele estiver em outra máquina que a API. O piloto atual co-localiza esses componentes.

### Próximos incrementos solicitados para o piloto

1. **Telegram**. Manter queda e recuperação por equipamento com seu nome no texto. Planejar alertas de latência e perda na saída observada, perda persistente em dispositivo monitorado e primeira descoberta com MAC confirmado e IPv4. Cada alerta deve apresentar a evidência medida e ser deduplicado. Correlacionar falha externa com heartbeat recente, gateway alcançável e múltiplos destinos. Registrar a indisponibilidade observada localmente quando faltar internet para transmitir. Para afirmar a queda de uma WAN específica, exigir evidência daquela WAN.
2. **Tutorial**. Criar slides com diagramas para switch gerenciável e VLAN de gerenciamento, roteador com switch não gerenciável, e FortiGate ou MikroTik multi-WAN. Incluir operação contínua do agente, acesso autenticado e diagnóstico da porta local em Linux, Windows e macOS. O acesso autenticado pela LAN já foi validado em outro dispositivo.
3. **Responsividade**. Validar navegação e formulários em celular e desktop e legibilidade do painel em TV.
4. **Contas**. Definir administrador e colaborador por empresa, criação e redefinição de senha de colaboradores pelo administrador, e autorização do financeiro no servidor. Validar isolamento entre empresas.
5. **Faturamento**. Reservar uma área genérica visível ao administrador. Definir cobrança, planos e regras de liberação em etapa comercial futura.

### Primeiro incremento do Telegram em 02/12/2026

- Queda, recuperação e descoberta têm ícones distintos e incluem nome, IP, MAC e horário de Brasília. O IP e o MAC vêm do inventário na preparação da mensagem. Identificadores ausentes são indicados no texto.
- Novas descobertas entram na fila quando o MAC é confirmado. Uma redescoberta ou mudança de IP de um MAC conhecido não gera outro aviso. Equipamentos já cadastrados antes do incremento não geram aviso retroativo.
- Os alertas seguintes foram entregues nos incrementos abaixo.

### Aviso de retorno da internet

O piloto agora monitora a saída a cada 30 s em processo próprio e gera um resumo no Telegram ao restabelecer a conexão após uma indisponibilidade confirmada. O teste na ONT confirmou a entrega ao retornar, com duração observada de 1 min 25 s.

### Qualidade da internet e destinos adicionais

O Telegram pode avisar sobre latência média alta e perda parcial persistente nos destinos públicos. O painel permite editar dois serviços adicionais por local. Limiar, supressão de repetição e conversão das amostras foram validados em simulação. O usuário confirmou a entrega real para Registro.br, com 20% de perda.

O piloto passou a oferecer acesso HTTPS pela LAN com credencial local dedicada, mantendo o servidor de desenvolvimento em loopback. O usuário confirmou o acesso a partir de um segundo aparelho.

### Tutorial no painel

O menu **Tutorial** reúne três diagramas de instalação e instruções para operação contínua, acesso autenticado pela LAN e teste da porta. A validação visual em diferentes telas segue em andamento.

A visão para TV está disponível e o painel recebeu ajustes de navegação e formulários para telas estreitas. Falta validar a interação em uma TV e em um celular reais.

O alerta de perda parcial por equipamento foi implementado no piloto, com cinco pings adicionais e duas amostras consecutivas. A ficha da mensagem e as regras de deduplicação foram testadas com dados simulados. A entrega real ao Telegram ainda precisa ser confirmada.

O piloto pela LAN ganhou o menu **Colaboradores**, acessível ao administrador. A criação, a redefinição de senha e a revogação da sessão anterior foram verificadas no PostgreSQL em transação revertida.

O painel HTTPS da LAN agora tem login com sessão, botão **Sair**, troca de senha pelo próprio usuário e gestão de revogação e reset pelo administrador. A senha temporária exige troca antes do acesso às ferramentas.

### Faturamento no piloto

O administrador pode abrir o menu **Faturamento** pela LAN. A página indica cobrança por configurar e plano a definir. O servidor rejeita acesso de colaboradores. Métodos de pagamento, valores e regras comerciais serão definidos em etapa posterior.


## Preparação da produção comercial

O [roteiro de produção](PRODUCAO.md) descreve a landing page, o cadastro por e-mail, o checkout hospedado, a liberação de downloads, a VPS, os instaladores para Linux, Windows e macOS e os apps Android e iOS.

A revisão do piloto local está prevista para 31/12/2026. A confirmação no Telegram do aviso de perda parcial por equipamento e a validação visual em celular e TV continuam pendentes. O piloto externo ainda depende de um local autorizado e de um endpoint HTTPS de homologação. O faturamento atual é uma tela administrativa demonstrativa. O próximo marco proposto é fechar o piloto, aprovar o orçamento e homologar cadastro, assinatura e ativação de um agente Linux.

Em 03/12/2026, o MCP confirmou acesso à aplicação Monitor-redes. A [configuração de sandbox](MERCADO-PAGO.md) foi preparada. A consulta de leitura autenticada à API retornou HTTP 200 com boleto e cartão de crédito. O identificador Pix não apareceu nessa consulta. Checkout sandbox, disponibilidade de Pix e API de Assinaturas continuam pendentes.

O faturamento HTTPS do piloto passou a oferecer uma Order de R$ 10,00 em sandbox. A criação e a consulta foram validadas no serviço local e a segunda solicitação retornou a mesma Order. A versão atual aceita uma Order de teste por instalação.

O piloto passou a consultar DB-IP ASN Lite localmente para completar ASN e organização, inclusive quando a Cloudflare mede o IPv4.
