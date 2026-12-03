# Arquitetura

Os parâmetros e os procedimentos vigentes estão no [guia de operação do piloto](OPERACAO-PILOTO.md).

O agente coleta observações na rede autorizada e conserva estado e fila no SQLite. Envia dados por conexões HTTPS de saída para a API central. O protótipo da API será local; a etapa multi-tenant usará PostgreSQL com isolamento e auditoria antes do piloto. Dashboard e notificações consomem dados da API. O cliente dispensa portas de entrada e IP público.

```mermaid
flowchart LR
  D[Dispositivos autorizados] --> A[Agente Python]
  A --> S[(SQLite)]
  A -->|HTTPS de saída no piloto| B[API central]
  B --> P[(PostgreSQL na fase multi-tenant)]
  B --> W[Dashboard]
  B --> N[Alertas]
```

Uma falha ICMP indica ausência de resposta à sondagem. Após perda de comunicação com o agente, a API apresenta os dispositivos como desconhecidos e preserva a última observação. Mais tarde, falhas correlatas ao gateway serão agrupadas. Os limiares iniciais são três falhas e duas respostas consecutivas, com sondagem e heartbeat a cada 60 segundos e comunicação desatualizada após 180 segundos.

## Contratos propostos

A tabela descreve os campos expostos. IDs são UUIDs e horários são RFC 3339 em UTC. Campos são obrigatórios salvo indicação de opcional ou anulável. Requisições POST usam JSON com limite de 64 KiB para eventos e 4 KiB para heartbeat. Campos desconhecidos são rejeitados nas escritas. Respostas JSON de erro seguem `{"error":{"code":"validation_error","message":"Dados inválidos"}}`. As mensagens ficam livres de tokens e detalhes internos.

| Endpoint | Autenticação e entrada | Resposta de sucesso |
|---|---|---|
| `POST /v1/agents/heartbeat` | Bearer individual do agente. Objeto com `agent_version` (texto de 1 a 64 caracteres) | `200`, objeto com `received_at` (horário do servidor) |
| `POST /v1/agents/events` | Bearer individual do agente. Objeto `events` com 1 a 50 itens no formato abaixo | `200`, objeto com `acknowledged_ids` (UUIDs de itens processados, incluindo duplicatas idênticas) e `expired_ids` (IDs confirmados cujo detalhe expirou) |
| `POST /v1/agents/snapshots` | Bearer individual do agente. Objeto `snapshots` com 1 a 50 registros, um por dispositivo, até 64 KiB | `200`, objeto com `acknowledged_device_ids` |
| `GET /v1/devices` | Sessão de usuário com permissão de leitura. Filtro opcional `site_id` | `200`, página de dispositivos no formato abaixo |
| `GET /v1/incidents` | Sessão de usuário com permissão de leitura. Filtros opcionais `site_id` e `device_id` | `200`, página de incidentes no formato abaixo |
| `GET /health` | Sem autenticação. Sem parâmetros | `200` com `{"status":"ok"}` se a API puder consultar sua persistência, ou `503` se indisponível |

- **Evento** — `event_id`, `device_id`, `observed_at`, `type` (`status_changed`), `status` (`unknown`, `online`, `unavailable`, `degraded`).
- **Dispositivo** — `device_id`, `site_id`, `name` (texto), `ip_address` (IPv4 ou IPv6), `status`, `last_observed_at` (anulável), `latency_ms` (número não negativo ou nulo).
- **Incidente** — `incident_id`, `site_id`, `device_id`, `opened_at`, `closed_at` (anulável).

As listas retornam `items` e `next_cursor` (texto opaco ou nulo na última página). Aceitam `limit` inteiro opcional (padrão 25, faixa 1–100) e `cursor` opcional vinculado ao escopo e aos filtros. A ordem usa `device_id` para dispositivos e `opened_at` decrescente com `incident_id` como desempate para incidentes.

O servidor deriva agente, empresa e site da credencial. Nas consultas, deriva o escopo da sessão e das associações do usuário. Todos os itens do lote devem pertencer ao site vinculado ao agente. A ingestão valida e grava o lote em uma transação, com unicidade de `(tenant_id, agent_id, event_id)`. Uma repetição com o mesmo conteúdo recebe confirmação novamente. Um ID com conteúdo divergente retorna `409` e o lote não é aplicado. O agente só remove itens explicitamente confirmados e reutiliza o mesmo ID após falhas transitórias. O heartbeat usa o relógio do servidor; eventos atrasados podem compor histórico sem sobrescrever estado mais recente.

| Código | Condição |
|---|---|
| `400 invalid_json` | JSON malformado |
| `401 invalid_credentials` | Credencial ausente, inválida, expirada ou revogada |
| `403 forbidden` | Usuário autenticado sem permissão para a operação |
| `404 not_found` | Entidade referenciada inexistente ou fora do escopo |
| `409 event_conflict` | ID de evento reutilizado com conteúdo diferente |
| `413 payload_too_large` | Corpo excede o limite |
| `415 unsupported_media_type` | POST sem tipo JSON |
| `422 validation_error` | Campos, filtros, cursor ou tamanho do lote inválidos |
| `429 rate_limited` | Limite de requisições excedido, com `Retry-After` |
| `503 unavailable` | Dependência essencial indisponível |

## Ameaças e verificação prevista

| Ameaça | Controle proposto | Evidência esperada |
|---|---|---|
| Vazamento de token por configuração ou logs | Tokens individuais fortes e revogáveis, armazenar apenas digest no servidor, omitir credenciais de logs, TLS no piloto | Token revogado recebe 401; logs de erro sem credenciais |
| Acesso entre empresas ou sites | Escopo derivado no servidor, restrições compostas e autorização antes das consultas e escritas | Agente ou usuário de outro escopo não lê nem grava dados |
| Repetição ou reordenação de eventos | IDs estáveis, restrição única, confirmação transacional e proteção contra estado regressivo | Reenvio cria um único evento; evento atrasado preserva o estado recente |
| Abuso de ingestão ou fila cheia | Limites de corpo, lote e taxa, fila local limitada com backoff e jitter e sinalização de saturação | Lotes acima do limite são rejeitados; saturação fica visível |
| Exposição de dados de rede | Coletar apenas metadados necessários, evitar segredos e conteúdo de tráfego, limitar acesso e retenção | Relatórios e logs revisados com dados sintéticos antes do piloto |
| Alarme em massa por perda do agente | Heartbeat independente, estado desconhecido e preservação da última observação | Desligar o agente não gera incidente de queda para cada dispositivo |

Limites de taxa, política da fila cheia e detalhes de sessão serão fechados nas fases responsáveis antes de implementar os respectivos controles. A retenção inicial proposta é de 90 dias para eventos e 30 dias para métricas agregadas.

## Estado local implementado

A CLI mantém uma linha por dispositivo no SQLite. Cada observação simulada atualiza estado, sequência e horário na mesma transação. O incremento persiste apenas a observação mais recente e a sequência necessária para decidir a próxima transição. O histórico de incidentes e a fila de envio serão introduzidos nas etapas correspondentes.

O comando `run` resolve apenas os IDs fornecidos no SQLite e sonda esses endereços em sequência. A espera usa relógio monotônico. Respostas e falhas atualizam a mesma máquina de estados usada na simulação. Falhas locais de execução são emitidas como erro, preservando a última observação e a sequência. A sondagem ocorre fora da transação SQLite.

## Descoberta local

O comando `discover` verifica se a sub-rede autorizada está contida em um prefixo IPv4 da interface indicada. Usa uma sondagem ICMP com espera de um segundo para cada endereço elegível e consulta a tabela de vizinhos da interface. A saída diferencia resposta ICMP, IP da interface local e vizinho em cache. A descoberta apresenta candidatos sem alterar o cadastro.

## Diagnóstico de conectividade

O comando `diagnose` compara, conforme os destinos informados, ICMP ao gateway, TCP a um IP e porta de referência e resolução de um domínio pelo sistema. Cada observação tem seu próprio resultado. As hipóteses usam combinações de observações, com confiança baixa ou média. Uma falha de execução aparece como erro. A análise usa apenas os resultados daquele ciclo e não altera o cadastro ou estado persistido.

## Heartbeat implementado no protótipo

A API FastAPI recebe heartbeats em localhost. O operador provisiona ou revoga credenciais na CLI do backend. Cada token de 256 bits é vinculado a um UUID e armazenado apenas como digest SHA-256 no SQLite. A API autentica antes de ler o corpo, limita a leitura a 4 KiB e valida campos e tipos. O horário UTC e a versão ficam registrados no agente correspondente. A gravação verifica novamente a revogação dentro da transação. `GET /health` consulta a tabela de agentes e responde 503 se a persistência falhar. O vínculo de empresa e site está previsto para a fase multi-tenant.

O emissor `agent heartbeat` roda em um processo separado do monitoramento e usa a biblioteca padrão do Python. Ele envia a versão ao endereço fixo `127.0.0.1` e valida o recibo em UTC. Erros de conexão e respostas HTTP transitórias são registrados e o envio é tentado novamente no próximo intervalo. Rejeições permanentes, como 401, encerram o emissor. Heartbeats indicam comunicação atual e as tentativas perdidas não são enfileiradas.

## Fila e ingestão de eventos

Cada transição local atualiza o dispositivo e enfileira o evento na mesma transação SQLite. A fila mantém até 10.000 eventos e o envio ocorre em lotes de até 50, em ordem de registro. O agente remove o lote somente quando a resposta confirma seus IDs. Falhas de conexão, HTTP 408, 429 e 5xx são retentadas no modo contínuo. A espera cresce exponencialmente, tem variação aleatória e fica limitada a 60 s.

O operador vincula cada UUID de dispositivo a um agente antes da ingestão. No protótipo, a chave de deduplicação é `(agent_id, event_id)` e o servidor grava o lote em uma transação. O mesmo ID com conteúdo equivalente é confirmado novamente. Um evento fora do escopo ou com conteúdo conflitante invalida o lote inteiro. O servidor conserva o histórico recebido, e as consultas de estado atual e incidentes serão implementadas em seguida.

## Consultas no protótipo local

As rotas de leitura aceitam uma credencial própria, configurada no servidor para um agente específico. Sessões de usuários, vínculos de site e isolamento entre empresas são previstos na Fase 6. A resposta local usa `site_id: null`, e o filtro por site fica para essa fase. Nome e endereço podem ser informados no cadastro do vínculo. A migração do SQLite aceita registros anteriores sem esses atributos.

O dispositivo mostra a observação mais recente entre seu snapshot e suas transições. Após 180 s sem heartbeat, o estado exibido é `unknown` e a data da última observação é preservada. Sem duração disponível para a observação mais recente, `latency_ms` é nulo. A perda de heartbeat não cria incidentes. Os incidentes são reconstruídos por dispositivo em ordem de observação, abrindo com `unavailable` e fechando ao chegar a `online`. O cursor assinado é vinculado à rota, ao agente e ao filtro.

## Snapshots de sondagem

Cada snapshot contém `device_id`, `observed_at`, `status` e `latency_ms` (número finito não negativo ou nulo). O agente persiste a última sondagem por dispositivo, inclusive se o estado permanece igual. Ao confirmar o envio, a exclusão do snapshot local verifica a revisão que foi enviada para preservar uma sondagem concorrente. O backend valida o vínculo e mantém apenas o snapshot mais recente. Uma repetição antiga recebe confirmação sem sobrescrever o registro atual. O histórico de incidentes continua derivado das transições.

## Retenção de eventos

O backend executa a limpeza ao iniciar e a cada hora. O corte de 90 dias usa o horário de observação em UTC e pode ser ajustado por `MONITOR_EVENT_RETENTION_DAYS`. Em uma transação, a limpeza preserva a última observação anterior ao corte e o início do último período online ou indisponível. Isso permite manter incidentes abertos ou fechados dentro do período consultável, mesmo quando começaram antes do corte.

Eventos removidos deixam apenas o ID, o agente e uma impressão digital do conteúdo para idempotência. Um reenvio equivalente recebe confirmação com o ID em `expired_ids`, enquanto conteúdo divergente retorna 409. Um evento inédito, recebido com horário anterior ao corte aplicado, também recebe confirmação de expiração sem aparecer nas consultas. O corte é monotônico. Os resumos permanecem no protótipo e seu crescimento deve ser medido antes da operação comercial. A retenção de métricas agregadas será definida quando houver histórico de métricas.

## Dashboard local

Vue 3 renderiza disposições responsivas com busca, filtros, detalhes e incidentes. O navegador consulta apenas a mesma origem do Vite. O proxy local encaminha as rotas de leitura ao FastAPI em `127.0.0.1:8000` com uma credencial do processo. O frontend atualiza as consultas a cada 30 segundos e preserva a última leitura com aviso se a API ficar indisponível. A última observação do aparelho e a última atualização do painel são exibidas separadamente.

## Alertas simulados

Ao aceitar um evento inédito, a API registra a simulação e a transição na mesma transação SQLite. Um evento de queda tem chave única por agente e evento. A recuperação é vinculada à queda simulada correspondente. O lote é avaliado por horário de observação. Só uma transição recente, recebida com heartbeat atual, pode gerar alerta. Eventos atrasados ainda podem compor o histórico. A perda de heartbeat e os estados desconhecido e degradado não disparam alertas de queda. A CLI `backend alerts` consulta os resultados persistidos.

A CLI grava uma pausa temporária por dispositivo. A última janela vale para o horário de observação ou recebimento do evento. A pausa suprime a entrega simulada e preserva a transição no histórico. Uma recuperação durante a pausa encerra a associação com a queda, sem notificação tardia.

A CLI exporta HTML e CSV por agente a partir de uma leitura transacional do SQLite. O relatório reúne estado, horários UTC, duração disponível e incidentes retidos. HTML escapa texto de dispositivos e CSV protege campos que poderiam ser interpretados como fórmulas.

## Entrega Telegram

O emissor é iniciado explicitamente com um agente e um chat numérico. O SQLite registra o vínculo com o destino, a ativação e as tentativas. A entrega considera alertas recentes posteriores à ativação e respeita a pausa do dispositivo. Uma recuperação depende da confirmação da queda. A API externa recebe mensagens de texto com o nome do dispositivo, o sintoma e o horário UTC. O emissor usa HTTPS, carrega a credencial do ambiente e mantém o token fora dos registros.

O emissor respeita o intervalo informado pelo Telegram para respostas 429. Uma falha antes de enviar permite nova tentativa. Uma resposta ambígua ou um envio interrompido fica como entrega incerta para verificação manual. [Telegram Bot API](https://core.telegram.org/bots/api#sendmessage)

## Modelo PostgreSQL da Fase 6

O schema `monitor` contém empresas, usuários, associações, sites, agentes e dispositivos. O acesso usa a identidade da sessão do banco e um vínculo de empresa administrado no servidor. RLS aplica o escopo às leituras e escritas. Chaves estrangeiras compostas impedem que um dispositivo aponte para site ou agente de outra empresa. O papel de acesso do protótipo não pode ler digests de credenciais ou editar os vínculos. O primeiro recorte de sessões HTTP aplica permissões de leitura e cadastro de dispositivos por papel. [Row Security Policies no PostgreSQL 16](https://www.postgresql.org/docs/16/ddl-rowsecurity.html)

### Migração do SQLite

1. Ler uma cópia consistente do SQLite central e preparar uma tabela de correspondência revisada de agente para empresa e site. Criar empresas, sites e contas de destino explicitamente. Bloquear a importação se faltar vínculo, houver UUID inválido ou uma referência não puder ser resolvida.
2. Importar agentes e dispositivos em transação, preservando UUIDs e escopo. Reemitir credenciais dos agentes antes da troca, com validação de revogação e sem copiar tokens em texto. Vincular pessoas a empresas com papéis explícitos.
3. Quando o modelo operacional estiver pronto, migrar eventos, snapshots, confirmações de expiração e estados de alertas preservando a idempotência. Conciliar contagens por agente e dispositivo, verificar referências e comparar amostras da leitura antiga e da nova. Manter o SQLite como referência até aprovar a troca e testar restauração em uma instância separada.

A CLI `backend.pg_migrate` implementa os passos de leitura e importação dos vínculos. Ela lê o SQLite em modo somente leitura, aplica a classificação explícita por agente, valida referências e concilia a quantidade de entidades. A simulação executa o mesmo caminho com rollback. A reexecução com os mesmos dados não duplica registros e divergências abortam a transação. Revogações da origem são preservadas, usando o instante da migração como registro porque o SQLite guarda apenas um indicador. Os agentes novos recebem um digest aleatório sem credencial correspondente. A emissão de credenciais operacionais e a importação de eventos, snapshots e alertas continuam previstas.

A API PostgreSQL experimental é separada da API SQLite utilizada pelo dashboard. Um token de sessão inclui um UUID público para localizar a conexão de serviço configurada no servidor. A função do banco confere o digest, a validade, a revogação e o vínculo do usuário e devolve o escopo efetivo. O servidor usa esse escopo nas consultas, além da proteção RLS. A sessão fica em uma tabela protegida e o token é mostrado uma vez na emissão administrativa.

`GET /v1/sites/{site_id}/devices` permite leitura aos três papéis. `POST /v1/sites/{site_id}/agents/{agent_id}/devices` exige `owner` ou `technician`. Site ou agente fora do escopo retorna 404. O incremento usa emissão administrativa de sessões e cobre apenas essas rotas. Login por senha de usuário e migração da operação continuam pendentes.

### Heartbeat PostgreSQL

A API experimental recebe `POST /v1/agents/heartbeat` com token individual e corpo de até 4 KiB. O prefixo do token seleciona a conexão de serviço. A função SQL verifica o digest, o escopo da conexão e a ausência de revogação na mesma atualização que grava a versão do agente e a hora do banco. A CLI administrativa gera ou gira credenciais de agentes ativos e permite revogá-los. A revogação não é revertida pela rotação.

### Ingestão no PostgreSQL

A API experimental recebe lotes de eventos e snapshots com os contratos da API original. A transação verifica o token e bloqueia a linha do agente até terminar, serializando envios desse agente com rotação e revogação. A verificação do vínculo e as chaves compostas limitam o dispositivo à empresa, ao site e ao agente associados. O RLS também limita as tabelas de telemetria à empresa da conexão.

Reenviar o mesmo evento devolve confirmação sem inserir outra linha. Reutilizar o ID com conteúdo diferente retorna 409. Um dispositivo fora do escopo invalida o lote inteiro. Snapshots atrasados recebem confirmação sem substituir a observação mais nova. Eventos, snapshots e recibos de expiração podem ser importados em um ensaio separado. A retenção PostgreSQL é executada por um processo administrativo separado.

### Migração do histórico

O modo `--history` usa a mesma leitura consistente do SQLite e a mesma transação PostgreSQL para importar vínculos, eventos, snapshots e recibos de expiração. Eventos e seus resumos conservam as chaves originais. Reenviar um evento expirado retorna `expired_ids`; conteúdo divergente retorna 409. Se o destino já contém uma observação mais recente, o snapshot antigo não a substitui. A migração não inclui o corte de retenção, alertas ou tentativas de entrega.

### Operação e restauração no PostgreSQL

O proxy opcional do Vite usa a API PostgreSQL em loopback e resolve as rotas de dispositivo e incidente para um site configurado. A sessão permanece no processo do Vite. O navegador recebe o estado, os horários e a latência com os mesmos campos de leitura usados antes. O estado fica desconhecido após perda de heartbeat, e a leitura dos incidentes usa as transições por dispositivo.

Alertas novos usam a ingestão autenticada e uma transação que vincula a recuperação à queda. A pausa por dispositivo preserva a telemetria. O emissor Telegram tem vínculo por agente, guarda tentativas, respeita a confirmação da queda e mantém resultados ambíguos para conferência. A limpeza horária mantém as transições de referência e grava recibos para evitar reintroduzir eventos expirados.

A auditoria registra criação de dispositivo, emissão e revogação de sessão, rotação e revogação de agente. Guarda a identidade do usuário quando a ação é HTTP. Heartbeat, eventos e snapshots compartilham a cota de 120 requisições por minuto por agente, com HTTP 429 e `Retry-After`. As cotas e os limites de corpo são verificados no servidor.

O ensaio exporta papéis sem senhas e um dump de dados e schema, restaura em outra instância, reinsere senhas descartáveis, compara as tabelas e repete a consulta isolada com logins SCRAM. A API SQLite continua sendo a configuração padrão do projeto. O ensaio não migra tentativas antigas do Telegram.

## Empacotamento Linux

A instalação por usuário separa a versão do código, a configuração e o SQLite em diretórios XDG. O instalador prepara uma versão pelo hash dos arquivos e troca o link ativo de forma atômica. Um alvo systemd agrupa sondagens, heartbeat e sincronização em processos independentes. O lançador lê configuração JSON, usa o banco instalado e rejeita o token se o arquivo tiver permissões além de 0600 ou 0400. O journal registra diagnósticos sem o token. O modo local usa a API em loopback. Com host remoto configurado, o transporte usa HTTPS com validação de certificado e nome, e a fila aguarda confirmação mesmo após indisponibilidade. O instalador também prepara unidades para o gerenciador systemd do sistema, com uma conta Linux sem privilégios e configuração e banco fora do código.

O ensaio `check-local.sh --pilot` exercita o artefato instalado contra a API PostgreSQL por HTTPS. A API pode parar sem interromper a coleta local. Os eventos ficam no SQLite até a confirmação do servidor. A validação usa loopback, certificado descartável e um dispositivo fictício.

O inventário de descoberta local guarda evidências por interface e sub-rede. Colisões são sinalizadas e o alias do operador tem precedência sobre o nome resolvido. A integração com cadastro ativo e PostgreSQL será feita em incremento separado. O diagnóstico passivo consulta iproute2 e NetworkManager.

O cadastro monitorado pode ser ligado explicitamente a uma identidade descoberta. A descoberta seguinte aplica o IP novo quando confirma o mesmo MAC e conserva o ID do dispositivo. Antes de aceitar uma sondagem bem-sucedida, o agente confere o vizinho novamente. Um conflito impede a atribuição da sondagem. As atualizações de identidade são versionadas na fila local e enviadas ao PostgreSQL pelo agente autenticado. A GUI exibe MAC e incerteza de identidade e oferece renomeio quando configurada com permissão de edição.

O diagnóstico da GUI usa uma API PostgreSQL habilitada explicitamente na máquina que roda o agente. A requisição escolhe um UUID de dispositivo ou o relatório geral do site. O servidor verifica sessão, site, interface e rota direta, executa ferramentas com argumentos fixos e limita o diagnóstico a um por vez. O relatório geral inclui até seis aparelhos. A execução remota no agente de outra máquina ainda não está implementada.

### Validador de URL no piloto

O painel usa `POST /api/diagnostics/url`, encaminhado pelo Vite à rota autenticada `/v1/sites/{site_id}/diagnostics/url` da API PostgreSQL no notebook. A rota requer o mesmo site configurado para diagnóstico local e compartilha seu limite de uma execução simultânea. A API aceita destinos públicos e retorna a evidência de DNS IPv4, TCP, TLS e HTTP, com estado e mensagem por etapa, a lista de IPv4 públicos aceitos e o IPv4 usado na conexão TCP.

O diagnóstico consulta a rota local e executa ping, MTR e traceroute em paralelo com a verificação web ou TCP. As sondagens de rota usam o primeiro IPv4 público validado e o relatório identifica esse endereço separadamente do IPv4 que aceitou TCP. O intervalo de 20 pings é de 200 ms e os rastreios externos têm limite de 24 saltos.

O diagnóstico geral combina os tipos de interfaces ativas informados pelo Linux com as conexões ativas do NetworkManager. A consulta ao Wi-Fi usa o cache existente do NetworkManager. Para um destino público, a consulta de rota identifica qual interface o sistema escolheu para aquele endereço.

A capa consulta a rota autenticada `GET /v1/sites/{site_id}/diagnostics/internet` no worker local do piloto. O cache por processo limita a coleta a uma amostra por minuto e compartilha o resultado entre navegadores. Cada destino informa a rota e as métricas de ping observadas para seu próprio endereço.

A consulta de saída guarda em memória apenas o IPv4 público observado, ASN, organização e a rota selecionada para o serviço de medição.

A seção **Portas da rede** consulta `GET /v1/sites/{site_id}/diagnostics/ports` para listar o inventário elegível e envia até quatro UUIDs na mesma rota via POST, com uma porta TCP opcional. O servidor resolve os UUIDs no inventário do site e confere a sub-rede e a rota local antes das sondagens.

O piloto usa arquivos SQLite privados para preferências por empresa e usuário, incluindo a cor RGB do painel e para pausas de monitoramento por dispositivo. A ação de pausa exige permissão de escrita no site. O processo de sondagem local consulta o controle a cada ciclo, antes de iniciar novas sondagens e antes de gravar a observação.

A rota de portas externas aceita IPv4 públicos cadastrados no site ou confirmados pela medição de saída do agente e encaminha a solicitação autenticada ao verificador HTTPS configurado. O verificador próprio deve operar em outra rede e aplicar sua própria autorização dos destinos.

O reconciliador local do piloto concilia a descoberta com o site e o agente no PostgreSQL pelo socket privado e publica o registro no SQLite após o cadastro central. O processo de sondagem em modo `--all-registered` relê o inventário em cada ciclo.

O piloto deriva o escopo IPv4 de uma interface Ethernet ou Wi-Fi ativa ao iniciar. MACs confirmados dão continuidade ao UUID do inventário, e a troca de IP atualiza o dispositivo pelo UUID. A sondagem contínua verifica a identidade de vizinhança antes de registrar estado de dispositivos com MAC.

O diagnóstico interno recebe o protocolo TCP ou UDP e mantém a validação de inventário e rota local. As sondagens UDP enviam um datagrama unicast para o endereço selecionado.

Os destinos públicos adicionais da saúde da internet são persistidos em `monitor.internet_targets`, com chave por empresa e local e política de isolamento no PostgreSQL. A edição exige papel operacional. O processo do piloto usa a mesma configuração e grava os alertas de qualidade na fila existente, com as medições do evento.

O acesso opcional pela LAN tem um servidor HTTPS separado que publica o build do painel, autentica o navegador, restringe a origem à sub-rede local e encaminha apenas as rotas de API do painel. A sessão operacional PostgreSQL permanece no proxy local.

O menu Tutorial faz parte do frontend Vue servido pelo piloto local e pelo acesso HTTPS na LAN. Os diagramas e os passos são renderizados no navegador.

A visão para TV compartilha a coleta periódica do painel e usa os mesmos totais e incidentes em aberto. A seleção da vista é local ao navegador.

A sondagem adicional de ICMP do piloto viaja como campo opcional nos snapshots existentes. O PostgreSQL mantém o estado de deduplicação por equipamento e insere o evento de perda parcial na mesma fila Telegram.

O gateway HTTPS da LAN emite sessões PostgreSQL individuais para colaboradores com papel técnico. Os hashes scrypt dos colaboradores são isolados no cadastro do piloto e a redefinição revoga as sessões na mesma transação. As operações de gerenciamento exigem a credencial administrativa no gateway.

O gateway LAN usa cookies de sessão seguros e mantém as sessões do navegador em memória. Operações de escrita verificam a origem HTTPS. Revogação e reset invalidam as sessões do colaborador no gateway e no PostgreSQL.

O gateway HTTPS oferece uma rota de leitura para a situação inicial de faturamento e exige uma sessão administrativa.


## Arquitetura proposta para produção

```mermaid
flowchart LR
    C[Cliente no navegador] --> W[Landing page e portal]
    W --> API[API central]
    M[App Android ou iOS] --> API
    A[Agente na rede do cliente] -->|HTTPS de saída| API
    API --> DB[(PostgreSQL privado)]
    W -->|Checkout| P[Provedor de pagamento]
    P -->|Webhook validado| API
    API -->|Liberação de download| D[Armazenamento de instaladores]
```

O [plano de produção](PRODUCAO.md) detalha a sequência. O servidor central autentica contas e agentes, recebe dados e gerencia assinaturas. O agente executa as sondagens na rede autorizada. Um checkout confirmado e uma credencial temporária de ativação vinculam o instalador ao local do cliente. A API central precisa ser desacoplada das rotinas de diagnóstico que hoje rodam junto ao agente no piloto.

A [preparação para Mercado Pago](MERCADO-PAGO.md) preserva o faturamento demonstrativo e propõe conciliação no backend central, sem dependência do MCP em execução.

O faturamento de teste do gateway LAN usa o Access Token do arquivo local de sandbox, verifica a identidade vendedora e grava uma chave estável de idempotência e a Order no SQLite do piloto. As consultas usam a API oficial diretamente.

A saúde da internet enriquece o IPv4 observado consultando localmente a base DB-IP ASN Lite no servidor central. O resultado conserva a fonte do IPv4 e identifica a fonte do ASN.
