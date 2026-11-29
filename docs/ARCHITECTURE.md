# Arquitetura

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
| `POST /v1/agents/events` | Bearer individual do agente. Objeto `events` com 1 a 50 itens no formato abaixo | `200`, objeto com `acknowledged_ids` (UUIDs de itens aceitos, incluindo duplicatas idênticas) |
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
