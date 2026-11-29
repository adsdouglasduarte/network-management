# Projeto — Monitoramento inteligente de redes para pequenas empresas

## 1. Missão e contexto
Construir um Micro SaaS independente da Sintercom, de baixo custo, para pequenas empresas sem TI dedicado. Traduzir sintomas técnicos em linguagem acessível, reduzir tempo de diagnóstico e facilitar chamados a técnicos. Não prometer substituir TI nem diagnosticar causas sem evidências.
Objetivos simultâneos: aprendizado prático, portfólio e validação comercial. Não usar infraestrutura, credenciais, dados ou clientes da empregadora sem autorização expressa.

## 2. Instruções permanentes ao Codex
- Leia este arquivo antes de atuar. Inspecione o repositório e o ambiente antes de alterar arquivos.
- Trabalhe em incrementos pequenos, explicando decisões e comandos em português. Ensine o desenvolvedor a reproduzir cada etapa; não apenas gere código.
- Antes de cada fase, apresente plano, critérios de aceite, riscos e dependências. Aguarde autorização para iniciar nova fase ou contratar serviços.
- Não faça mudanças destrutivas, varreduras externas, instalações globais, deploy público ou despesas sem autorização.
- Prefira ferramentas abertas, simples e com licenças compatíveis com uso comercial. Registre versões e licenças.
- Não invente resultados de testes. Execute testes e registre falhas e limitações.
- Mantenha README.md, docs/ARCHITECTURE.md, docs/DECISIONS.md e docs/STATUS.md atualizados. Registre pendências e próximo passo. Use Git com commits pequenos, sem segredos.
- Ambiente inicial informado: Linux Mint, notebook com 8 GB de RAM; confirme recursos reais. Não exija Docker ou serviços pesados no primeiro incremento.

## 3. Público e hipótese comercial
Padarias, lojas, clínicas, escritórios e prestadores de suporte técnico. Monitorar PDVs, desktops, impressoras, câmeras, balanças, catracas e infraestrutura IP.
Hipótese inicial: R$49,90/mês por estabelecimento com até 50 dispositivos; preço e limite não validados. Não construir cobrança antes de validar disposição a pagar.
Entrevistar pelo menos cinco potenciais clientes independentes; identificar incidentes reais, frequência, custo da paralisação, soluções atuais e disposição a pagar. Investigar concorrentes (Zabbix, PRTG, Checkmk, Uptime Kuma, ferramentas MSP) e suas licenças, preços e limitações antes de posicionar o produto. Não tratar reclamações isoladas como demanda comprovada.

## 4. Arquitetura proposta (decisões revisáveis)
```mermaid
flowchart LR
  D[Dispositivos LAN e WLAN] --> A[Agente Python local]
  A --> S[(SQLite: fila e estado)]
  A -->|HTTPS de saída| B[API FastAPI central]
  B --> P[(PostgreSQL)]
  B --> W[Dashboard web]
  B --> N[Motor de alertas]
  N --> T[Telegram / e-mail]
  U[Empresário ou técnico] --> W
```
Agente local coleta e envia dados; servidor compartilhado multi-tenant autentica, persiste, apresenta e notifica. Sem IP público no cliente, sem redirecionamento de portas. O servidor central precisa de endpoint HTTPS acessível ao agente. Não expor interfaces administrativas locais.
Stack proposta: Python 3, FastAPI, SQLite no agente, PostgreSQL central na fase multi-tenant, Vue 3 + TypeScript + Vite no frontend (preferência inicial, confirmar), pytest e testes de frontend. Git. Grafana/Zabbix opcionais posteriormente, não dependências do MVP. Telegram inicialmente; WhatsApp apenas após análise de custos e regras oficiais.
O protótipo roda no notebook, com API em localhost. Para piloto remoto, usar endpoint seguro autorizado, com TLS, autenticação e disponibilidade adequada; não expor diretamente a rede residencial.

## 5. Escopo do MVP
- Cadastro manual de equipamentos e descoberta autorizada em sub-redes explicitamente permitidas, com limites de taxa.
- Identificação por nome, IP, tipo, MAC quando disponível e local. Não presumir que IP ou MAC sejam identidade permanente.
- Verificação ICMP e TCP configurável; SNMP somente leitura, opcional, preferindo SNMPv3 quando suportado.
- Estado online, indisponível, desconhecido e degradado, última observação, latência e histórico de incidentes.
- Dashboard responsivo: saúde da internet, agente, dispositivos críticos, incidentes e última atualização.
- Alertas de queda e recuperação, deduplicação, intervalo de silêncio e relatório técnico exportável.
- Diagnóstico básico: comparar gateway, destinos externos autorizados e DNS; mostrar hipóteses com evidências e grau de confiança.
- Não incluir acesso remoto, correção automática, captura de tráfego, IA generativa, faturamento ou WhatsApp no MVP.

## 6. Regras técnicas
- Valores iniciais ajustáveis: sondagem a cada 60 s; três falhas consecutivas para indisponibilidade; duas respostas para recuperação; heartbeat a cada 60 s; agente sem comunicação após 180 s. Testar e calibrar.
- Falha de ping não prova que dispositivo está desligado. TCP acessível não prova que serviço funciona integralmente. Uptime do dispositivo exige fonte confiável (SNMP ou agente específico); não confundir com tempo observado online.
- Se agente estiver offline, marcar dispositivos como estado desconhecido/desatualizado, não como todos offline. Se gateway falhar, agrupar alertas correlatos para evitar tempestade.
- Loops, falhas WLAN, saturação e problemas físicos podem exigir telemetria de switches/APs gerenciáveis. Não afirmar causa raiz apenas por ping.
- Fila SQLite persistente com IDs únicos, timestamps UTC, retentativas com backoff e jitter, limite de armazenamento e confirmação de entrega. API idempotente; sincronizar após retorno da internet.
- Enviar heartbeat, eventos e snapshots consolidados, evitando persistir cada ping indefinidamente. Política inicial: eventos 90 dias, métricas agregadas 30 dias, ajustável e sujeita a teste.
- Monitorar apenas redes autorizadas. Não coletar conteúdo de comunicações nem senhas de dispositivos desnecessariamente.

## 7. Modelo de dados e contratos
Entidades propostas: tenants, users, memberships, sites, agents, devices, checks, device_status, incidents, alert_rules, notification_deliveries, audit_events.
Toda entidade de cliente deve ter vínculo verificável com tenant; índices e restrições compostas quando aplicáveis. Autorização no servidor, nunca confiar no tenant_id enviado pelo navegador.
API inicial versionada: POST /v1/agents/heartbeat; POST /v1/agents/events; GET /v1/devices; GET /v1/incidents; GET /health. Definir schemas, autenticação, limites de payload, paginação e erros antes de implementar. Tokens individuais de agentes, revogáveis; senhas com hash robusto, TLS e segredos fora do Git.

## 8. Roadmap e critérios de aceite
### Fase 0 — Preparação
Inspecionar ambiente, criar repositório e documentação, definir contratos e ameaças, validar hipóteses com entrevistas em paralelo. Aceite: plano e decisões registrados, ambiente reproduzível, nenhum custo contratado.

### Fase 1 — Agente local
Criar CLI Python com cadastro manual, sondagens ICMP/TCP, scheduler e SQLite. Simular falhas e recuperação. Aceite: detectar mudanças com regras configuráveis, sobreviver a reinício, testes unitários passando. Começar com 3 dispositivos próprios.

### Fase 2 — Descoberta e diagnóstico
Descoberta limitada à rede autorizada; gateway, DNS e conectividade externa; classificação de sintomas. Aceite: descoberta não bloqueia rede, falsos positivos documentados, mensagens distinguem fato de hipótese.

### Fase 3 — API e sincronização
FastAPI local, contratos versionados, heartbeat, fila, idempotência e ingestão. Aceite: interromper conexão, coletar offline, reconectar sem duplicar eventos; autenticação do agente testada.

### Fase 4 — Dashboard
Vue/TypeScript (confirmar stack), visão simples, estados, filtros, detalhes e histórico. Aceite: usuário leigo identifica equipamento afetado, última atualização e ação recomendada sem conhecer protocolos.

### Fase 5 — Alertas e relatórios
Telegram e relatório técnico (HTML/CSV inicialmente). Aceite: alerta único de queda e recuperação, silêncio configurável, relatório com horário, evidências e limitações; nenhuma notificação falsa de todos os hosts quando agente perde conexão.

### Fase 6 — Multi-tenancy e segurança
PostgreSQL, cadastro de empresas, sites, usuários, papéis e agentes; isolamento, auditoria, limites, backups e restauração. Aceite: testes negativos de acesso cruzado, tokens revogados rejeitados, restauração testada. Concluir antes de piloto com dados reais externos.

### Fase 7 — Empacotamento e piloto
Instalador/serviço Linux (systemd), Windows posteriormente conforme demanda. Documentar atualização, desinstalação e diagnóstico. Pilotar em uma ou duas empresas autorizadas por 30 dias, com consentimento e condições de serviço claras. Medir disponibilidade, alertas úteis, falsos positivos, tempo de diagnóstico, esforço de suporte e disposição a pagar. Aceite: evidência de utilidade e decisão explícita de continuar, ajustar ou parar.

### Fase 8 — Produção comercial
Somente após validação e orçamento aprovado: VPS independente, HTTPS, domínio, backups externos, observabilidade do próprio SaaS, política de retenção, privacidade/LGPD, resposta a incidentes, termos e cobrança. Não usar infraestrutura da empregadora. Definir SLA realista; não prometer disponibilidade sem redundância e medições.

### Fase 9 — Escala
Testes de carga com 10, 50, 100 e 500 empresas simuladas; medir CPU, RAM, disco, latência, fila, tráfego e custo. Otimizar antes de escalar; separar serviços apenas quando métricas justificarem. Avaliar multi-site e painel MSP, SNMP avançado e WhatsApp conforme demanda.

## 9. Dimensionamento e economia
Estimativas, não benchmarks: agente para 50 hosts com 1 núcleo disponível, 256–512 MB de RAM e 1 GB de disco; validar no hardware real. VPS inicial sugerida: 2 vCPU, 4 GB RAM, 40 GB SSD. Faixa preliminar R$30–80/mês não cotada; verificar preço real, backups, impostos, suporte e domínio.
Com 100 empresas e um lote por minuto por agente: 100 requisições/minuto em média, fora eventos e consultas. Se cada lote contiver 50 observações, são 7,2 milhões de observações/dia; agregação e retenção são essenciais. Não inferir capacidade apenas por requisições.
Receita bruta hipotética: 2 clientes = R$99,80; 10 = R$499; 100 = R$4.990/mês. Não equivale a lucro. Não contratar VPS apenas porque dois clientes cobrem o aluguel; considerar todos os custos e confiabilidade.

## 10. Organização sugerida
```text
project/
  AGENTS.md
  README.md
  docs/
    ARCHITECTURE.md
    DECISIONS.md
    STATUS.md
  agent/
  backend/
  frontend/
  tests/
  scripts/
  .gitignore
  .env.example
```
Não criar serviços vazios ou dependências antecipadamente; estrutura evolui com as fases.

## 11. Qualidade e aprendizado
Testar falha/recuperação, ICMP bloqueado, DNS falho, internet caída, agente desligado, IP alterado, reinício, duplicatas, fila cheia, isolamento entre clientes e restauração. Medir recursos em 3, 10 e 50 hosts. Usar fixtures e simulações antes de redes reais.
A cada etapa explicar conceito, implementar, testar, pedir ao desenvolvedor que reproduza e registrar aprendizado. Priorizar código legível e segurança em vez de complexidade prematura.

## 12. Primeiro comando de trabalho ao Codex
Leia AGENTS.md integralmente. Inspecione o diretório atual e o ambiente local sem alterações destrutivas. Informe o que existe, recursos disponíveis e riscos. Proponha somente a Fase 0 e o primeiro incremento da Fase 1, com arquivos, comandos, testes e critérios de aceite. Não instale dependências, contrate serviços ou execute varreduras antes de minha aprovação. Nome comercial ainda indefinido.
