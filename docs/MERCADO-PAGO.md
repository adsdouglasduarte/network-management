# Mercado Pago em sandbox

## Validação de 03/12/2026

O MCP oficial respondeu à consulta autenticada `application_list`. A aplicação **Monitor-redes** apareceu como **Checkout Pro (Orders)**, ainda sem homologação de pagamentos e elegível à automação de contas de teste. A consulta de documentação pelo MCP também respondeu. O MCP serve ao desenvolvimento. O sistema em execução usará a API oficial via backend.

| Função | Ferramentas identificadas |
| --- | --- |
| Aplicações e credenciais | `application_list`, `create_application`, `get_credentials` |
| Usuários de teste | `create_test_user`, `add_money_test_user` |
| Orders e diagnóstico | `list_test_orders`, `search_order_logs`, `simulate_test_order_status` |
| Webhooks | `save_webhook`, `notifications_history` |
| Homologação | `form_homologation`, `quality_checklist`, `quality_evaluation` |
| Documentação | `search_documentation` |

Foram usadas somente a listagem de aplicações e a busca de documentação. A autenticação do MCP é independente da futura autenticação do backend com o Access Token de teste.

## Configuração manual

1. No Mercado Pago Developers, abra **Suas integrações → Monitor-redes → Credenciais de teste**.
2. Abra `.env.mercadopago.test` **na raiz do projeto** e preencha `MERCADO_PAGO_TEST_PUBLIC_KEY` com a **Public Key** e `MERCADO_PAGO_TEST_ACCESS_TOKEN` com o **Access Token** da mesma seção de teste. Mantenha `MONITOR_BILLING_MODE=sandbox`. Deixe as variáveis do webhook vazias até a homologação.
3. Em outras cópias do projeto, crie o arquivo com `(umask 077; cp -n .env.example .env.mercadopago.test)`. O Git ignora `.env.mercadopago.test` e demais variantes locais `.env.*`. `.env.example` é o modelo versionável com campos vazios.
4. O backend futuro deverá carregar esse arquivo explicitamente. Deixe o Access Token e o segredo de webhook no servidor, fora do frontend, do histórico de comandos e dos logs. A Public Key pode ser consumida pelo frontend se uma integração futura exigir. Para identificar credenciais de teste, use a seção do painel e a origem da conta, pois o prefixo por si só é insuficiente.

## Compatibilidade

- **Checkout Pro com Orders.** A aplicação existente corresponde ao produto documentado para checkout hospedado e pagamentos avulsos por Pix, boleto e cartão. A disponibilidade e o comportamento de cada método em sandbox precisam de teste funcional. Use a documentação de **Checkout Pro com Orders** para a aplicação encontrada. [Checkout Pro com Orders](https://www.mercadopago.com.br/developers/pt/docs/checkout-pro-orders/overview) · [Credenciais de teste](https://www.mercadopago.com.br/developers/pt/docs/checkout-pro-orders/integration-test-introduction)
- **Cartão recorrente.** A recorrência deverá usar **API de Assinaturas** e seus recursos de preapproval e cobrança autorizada. O cadastro como Checkout Pro confirma somente esse produto. Ainda é necessário verificar a habilitação de Assinaturas no painel ou com o suporte e executar testes próprios. O fluxo de teste de Assinaturas pode exigir uma aplicação separada em conta de vendedor de teste. Se a aplicação existente não habilitar o produto no fluxo documentado, pedir autorização antes de criar outra aplicação. [API de Assinaturas](https://www.mercadopago.com.br/developers/pt/reference/online-payments/subscriptions/overview) · [Orientação de teste para assinaturas pendentes](https://www.mercadopago.com.br/ajuda/35888)
- **Webhooks.** Homologar endpoint HTTPS de teste separado depois. Validar assinatura conforme o produto, consultar o recurso correspondente e reconciliar idempotentemente. O retorno do navegador é apenas informativo. [Notificações de Checkout Pro com Orders](https://www.mercadopago.com.br/developers/en/docs/checkout-pro-orders/notifications) · [Webhooks e tópicos de assinaturas](https://www.mercadopago.com.br/developers/pt/docs/checkout-pro-orders/resources/notifications/webhooks)

## Integração futura no projeto

O gateway FastAPI local oferece `GET /api/pilot-billing` para administradores. O Vue renderiza a resposta em `frontend/src/PilotBilling.vue`. A rota atual retorna apenas situação demonstrativa. A integração futura preserva esse ponto de entrada do painel e concentra escrita e reconciliação na API central. Usar PostgreSQL com empresa, fatura mensal, tentativa de pagamento, eventos recebidos, permissão de acesso e trilha de auditoria. O agente de rede segue independente do provedor.

| Regra definida | Comportamento proposto |
| --- | --- |
| SaaS B2B mensal | Uma fatura por empresa e competência. Checkout Pro para Pix, boleto e cartão avulso. Assinaturas para cartão recorrente. Conciliar tentativas da mesma fatura e tratar pagamentos duplicados. |
| Tolerância | Cinco dias úteis após o vencimento, com relógio e calendário explícitos. Definir calendário de feriados e horário de corte antes de implementar. |
| Inadimplência e regularização | Bloquear automaticamente após a tolerância e reativar após confirmação do pagamento. Preservar histórico e acesso administrativo ao faturamento para regularização. |
| Confirmação do Pix | Liberar assim que a API confirmar pagamento válido da fatura, conferindo empresa, valor, moeda e referência. |
| Compensação do boleto | Liberar definitivamente quando a API confirmar a compensação. Boleto emitido, pendente ou comprovante enviado não quitam a fatura. |
| Comprovante de boleto | Upload privado, com escopo por empresa, limites de formato/tamanho e auditoria. Pode ser usado na análise administrativa de liberação provisória. |
| Liberação de confiança | Uma concessão, com janela de elegibilidade/frequência e duração a definir. Registrar responsável, justificativa e expiração. A liberação provisória também pode vir de análise administrativa autorizada e não altera o estado de pagamento. |

Aceite do próximo incremento, sujeito a autorização: criar uma fatura fictícia, confirmar Pix e boleto em cenários sandbox, testar cartão recorrente separadamente, rejeitar webhook inválido, reprocessar duplicatas e eventos fora de ordem, validar feriados e limite de carência, revogar acesso e reativar após quitação. Até esse incremento, o arquivo local é apenas preparação e nenhuma credencial foi usada pela aplicação.

## Validação de leitura da API

Em 03/12/2026, o Access Token configurado para sandbox foi aceito em `GET /v1/payment_methods` (HTTP 200). A lista incluiu boleto e cartão de crédito. O identificador `pix` não apareceu na resposta. Isso confirma a autenticação dessa consulta, mas a disponibilidade de Pix no Checkout Pro e a recorrência exigem homologação específica. A Public Key foi conferida quanto à presença no arquivo. Nenhuma transação foi criada. [Consulta de meios de pagamento](https://www.mercadopago.com.br/developers/pt/reference/online-payments/checkout-pro-orders/overview)

## Onde acompanhar os testes

Em **Mercado Pago Developers → Suas integrações → Monitor-redes**, selecione **Teste** no topo e abra **Início → Pagamentos de teste**. A aba mostra as operações já realizadas no sandbox. Para testar cartão, consulte **Cartão de teste**, crie uma Order de teste pela integração e abra o `checkout_url` retornado. A orientação da versão Orders é usar janela anônima e os dados de cartão de teste. Para Pix e boleto, valide os meios na Order e confira os detalhes do pagamento nessa mesma aba. A listagem geral de meios de pagamento não substitui a homologação do fluxo real de sandbox. [Dados da integração](https://www.mercadopago.com.br/developers/pt/docs/checkout-pro-orders/resources/your-integrations/application-details) · [Teste de cartão para Checkout Pro (Orders)](https://www.mercadopago.com.br/developers/pt/docs/checkout-pro-orders/integration-test/test-purchase-with-card)

O primeiro incremento no painel proposto é **Faturamento → Sandbox** para administradores. O backend carregará a configuração de teste, registrará uma cobrança fictícia vinculada ao piloto, criará a Order com chave de idempotência e consultará o status pela API. O painel exibirá o estado e o link do checkout quando disponíveis. O aceite é acompanhar o mesmo estado no painel local e em **Pagamentos de teste**, com proteção contra repetição e sem liberar ou bloquear contas reais. A conciliação inicial por consulta funciona localmente. Webhooks exigem uma URL HTTPS de homologação acessível ao provedor e podem ficar para a etapa seguinte.

Em 03/12/2026, um ensaio de Checkout Pro com Orders confirmou a conta vendedora de teste antes da escrita. A criação manual retornou HTTP 201 e a consulta retornou HTTP 200 para a Order de sandbox `ORDTST01M8YD6N3YFJVX06FTGT9XW08N`, de R$ 10,00 fictícios. O status era `created`, com zero pagamentos associados. O ensaio foi feito diretamente pela API. A integração do botão no painel continua pendente.

A compra com cartão de teste da mesma Order foi concluída em 03/12/2026. A consulta autenticada confirmou HTTP 200, Order e pagamento com status `processed`, detalhe `accredited` e R$ 10,00 de saldo simulado. O ensaio validou o checkout hospedado com cartão à vista, sem movimentação real. Pix, boleto, recorrência e integração no painel seguem para testes próprios.

## Checkout pelo painel do piloto

O administrador vê **Criar cobrança de teste**, **Abrir checkout de teste** e **Atualizar situação** em **Faturamento**. A integração usa uma única Order fictícia de R$ 10,00 por instalação do piloto. A chave de idempotência e o identificador ficam em `.env.pilot/billing-sandbox.sqlite3`. Repetir a criação reutiliza a mesma Order. O status é atualizado por consulta à API, sem webhook.

O ensaio via painel criou a Order `ORDTST01M8YF592DXBCY2HG8G34X84ZE` com status `created`. Uma segunda chamada devolveu o mesmo identificador. O checkout está disponível para pagamento com cartão de teste. A função exige sessão administrativa e valida a conta de teste antes de criar uma Order.
