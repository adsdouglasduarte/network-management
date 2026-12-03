# Plano de produção e distribuição

Revisado em 02/12/2026. Este roteiro parte do piloto local documentado no [guia de operação](OPERACAO-PILOTO.md). As etapas abaixo são propostas. A Fase 8 depende da revisão do piloto, da validação comercial e da aprovação do orçamento.

## Jornada do cliente

1. A pessoa abre a landing page, vê o que o monitoramento entrega, os requisitos do agente, as condições do plano e como obter suporte. A página usa demonstrações fictícias.
2. Ela cria uma conta com e-mail e senha, confirma o e-mail por link expirável e cadastra a empresa e o primeiro local. Torna-se administradora dessa empresa.
3. No portal, escolhe o plano. O servidor cria a solicitação e direciona ao checkout hospedado. Ao voltar, a tela mostra a confirmação ou que o pagamento está em análise.
4. Após confirmação do provedor, o portal habilita **Baixar agente**. O cliente escolhe sistema e arquitetura. O e-mail de boas-vindas aponta para o portal autenticado.
5. No local monitorado, o cliente instala o agente e usa um código temporário de ativação para vinculá-lo à empresa e ao local. O portal exibe a chegada da primeira comunicação e oferece o tutorial de instalação.
6. O administrador gerencia colaboradores e assinatura. O colaborador consulta os dados operacionais conforme sua empresa e seu papel.

Estrutura sugerida para o mesmo domínio, usando Vue no frontend e FastAPI no backend.

| Caminho | Público | Função |
| --- | --- | --- |
| `/` e `/planos` | Visitantes | Landing page, requisitos, planos, ajuda e links para cadastro e login |
| `/cadastro`, `/entrar` e `/recuperar-senha` | Visitantes | Cadastro, confirmação de e-mail, autenticação e recuperação |
| `/painel` e `/downloads` | Contas autenticadas | Monitoramento e instaladores, conforme permissões |
| `/faturamento` | Administrador da empresa | Plano, cobrança, histórico, cancelamento e alteração de assinatura |
| `/api/` | Navegadores, apps, agentes ou provedor, conforme a rota | Sessões, telemetria, ativação, faturamento e notificações |

Antes de expor: separar o login de produção do acesso LAN do piloto. Implementar credenciais com hash forte, sessão individual revogável, validação de e-mail, recuperação por token de uso único, proteção contra tentativas de login, controle de origem e auditoria. O reset temporário compartilhado do piloto deve ser substituído por um fluxo de uso único para produção. Configurar envio de e-mail transacional e autenticação do domínio. Testar isolamento entre empresas e revogação de usuários em todas as rotas. Revisar termos, privacidade, tratamento de dados de inventário, retenção e cancelamento antes de aceitar clientes.

## Pagamento e ativação

**Primeira opção a homologar para venda no Brasil** é Mercado Pago Assinaturas com checkout hospedado. Avaliar o Stripe Billing como alternativa antes de escolher. Confirmar no ambiente de teste e na conta comercial os meios de pagamento, taxas, prazos, moeda, estornos e experiência real do cliente. Tratar Pix avulso e renovação automática como modalidades separadas. O lançamento de Pix recorrente depende de confirmação do produto, da conta e da integração escolhida. [Mercado Pago Assinaturas](https://www.mercadopago.com.br/developers/pt/docs/subscriptions/overview) · [Stripe Checkout](https://docs.stripe.com/payments/checkout)

- Persistir plano, empresa, IDs do provedor, período, estado de assinatura, eventos recebidos e permissões de uso. Definir preço e limites após validação comercial. A hipótese do piloto ainda não é tabela pública de preços.
- Criar checkout no servidor com o preço cadastrado internamente. O checkout hospedado recebe os dados do cartão. Guardar somente as referências do provedor e o necessário para faturamento e suporte.
- Receber webhook autenticado, validar a assinatura conforme o provedor, reconciliar com o recurso consultado na API do provedor e usar idempotência por evento. Conferir empresa, plano, valor e moeda. A página de retorno do checkout apenas consulta o estado.
- Habilitar download e ativação quando o pagamento ou a condição contratada estiver confirmado. A separação entre assinatura e permissão de uso permite definir carência, cancelamento no fim do período e mudanças de limite. Em queda de plano, preservar histórico e apresentar as restrições conforme a política aprovada. Cobrança em atraso não vira alerta de agente offline.
- Implementar renovação, avisos de falha, atualização do meio de pagamento, cancelamento, estorno, chargeback e reconciliação periódica. Definir com a operação como tratar nota fiscal, suporte financeiro, reembolso e guarda dos comprovantes.
- Homologar em sandbox aprovação, recusa, pagamento pendente, notificações duplicadas ou fora de ordem, renovação, cancelamento, estorno, recuperação após perda de webhook e tentativa de acessar o faturamento de outra empresa.

## Instalador e download do agente

O cliente instala o agente na rede que quer monitorar. O painel, a API e o banco central ficam na nuvem. Hoje o Linux já tem instalador de serviço no piloto. Empacotar Python no futuro resolve a distribuição do runtime. As rotinas que dependem de `ip`, `ping`, ARP/vizinhos, NetworkManager, traceroute e MTR exigem substituições ou indicação de indisponibilidade por plataforma.

| Plataforma | Primeiro artefato proposto | Execução contínua e validação |
| --- | --- | --- |
| Linux | Pacote `.deb` x86-64 para Debian/Ubuntu compatíveis, incluindo o agente empacotado e a unidade existente | systemd com conta dedicada, banco separado da instalação e dependências declaradas. Validar em distribuição limpa, reinício e atualização. Outras distribuições e ARM64 entram conforme demanda. |
| Windows | Instalador x64 assinado, preferencialmente MSI, com executável do agente | Serviço do Windows, dados em diretório protegido e adaptador para interfaces, tabela de vizinhos e sondas. Testar instalação limpa, reinício, regras de firewall e desinstalação. |
| macOS | Pacote `.pkg` assinado com Developer ID e notarizado. Começar por Apple Silicon e validar se há demanda para Intel | Serviço via launchd, adaptadores de descoberta e diagnóstico, instalação em Mac real e validação do Gatekeeper. |

Pipeline proposto: criar entrada empacotável, gerar o binário com PyInstaller em CI rodando **no sistema de destino**, construir o instalador, assinar, publicar versão imutável com hash SHA-256 e validar em máquina limpa. No Linux, escolher a base de compilação de acordo com a versão mínima de glibc compatível. Certificados e chaves de assinatura ficam no ambiente de release. [Manual do PyInstaller](https://pyinstaller.org/en/stable/) · [Distribuição e notarização para macOS](https://developer.apple.com/developer-id/) · [Microsoft SignTool](https://learn.microsoft.com/windows/win32/seccrypto/signtool)

Manter instalador por versão, plataforma e arquitetura, com checksum e notas de versão. O download autenticado pode usar URL de curta duração. O instalador é genérico, e o código de ativação é de uso único, expira e provisiona a credencial revogável de um agente somente no local autorizado. O agente abre HTTPS de saída e guarda eventos em SQLite quando a internet cai. O aceite de cada plataforma inclui instalação, primeiro heartbeat, envio offline e reenvio idempotente, reinício, atualização sem perder identidade ou fila e desinstalação documentada.

## VPS e implantação

**Primeira região para cotar** é São Paulo, no Amazon Lightsail (`sa-east-1`), se o piloto comercial for concentrado no Brasil. Use uma conta própria do projeto, independente da empregadora. Compare a proposta com DigitalOcean em região disponível e uma VPS nacional que ofereça condições claras de backup e suporte. Compare latência medida a partir dos futuros locais do piloto, custo total e região efetiva de banco e backup. [Regiões do Lightsail](https://docs.aws.amazon.com/pt_br/lightsail/latest/userguide/understanding-regions-and-availability-zones-in-amazon-lightsail.html) · [Regiões DigitalOcean](https://docs.digitalocean.com/platform/regional-availability/)

Referência de dimensionamento inicial para homologação e primeiros clientes: **2 vCPU, 4 GB de RAM, cerca de 80 GB SSD**. O plano Lightsail Linux de 4 GB com IPv4 tem referência publicada de **US$ 24/mês**, sujeita à confirmação da região, impostos, câmbio e cobrança da conta. Orçar separadamente domínio, armazenamento de instaladores, tráfego, backups externos, e-mail, observabilidade e serviços opcionais. Confirmar capacidade com carga representativa antes de assumir quantidade de clientes. [Preços Lightsail](https://aws.amazon.com/lightsail/pricing/) · [Configurações de instâncias](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html)

- Na primeira implantação, uma VPS Linux pode reunir proxy HTTPS, frontend estático, FastAPI, worker e PostgreSQL privado. Manter homologação separada de produção e DNS/HTTPS públicos apenas para entradas necessárias.
- Manter PostgreSQL acessível internamente, SSH restrito, segredos fora do repositório e backups criptografados em destino separado. Testar restauração e atualização. Medir disponibilidade da API, fila de eventos e de e-mails, erro de webhook, CPU, RAM, disco e atraso de processamento. Uma VPS única é um ponto de falha.
- Antes de mover o piloto para a nuvem, tirar a execução do diagnóstico de LAN da API central. O agente deve buscar pedidos autorizados via conexão de saída e responder com resultados. Definir tipos fixos de diagnóstico, validade, limites, escopo da LAN e auditoria. O painel apresenta esses resultados pelo servidor, enquanto roteador, portas internas e dispositivos continuam sendo observados no local.

## Android e iOS

1. Validar primeiro o portal responsivo em celular. Considerar PWA para instalação a partir do navegador se os fluxos e notificações atenderem ao piloto.
2. Após estabilizar a autenticação, a API e o modelo comercial, avaliar **Capacitor com Vue** para reaproveitar a interface. A primeira versão de Android e iOS acompanha locais, estado de dispositivos e incidentes, com login individual e notificações por incidente. A coleta continua no agente local.
3. Testar em aparelhos reais, validar sessão e revogação, preparar políticas de privacidade, contas de desenvolvedor e declarações da loja. Fazer teste interno no Android e TestFlight no iOS antes da publicação.
4. Rever as políticas de pagamento no país de distribuição e confirmar o enquadramento como aplicativo complementar de um serviço B2B antes de incluir compra, preços ou links de checkout nos apps. A loja pode exigir um fluxo próprio conforme o modelo e o mercado. [Apple App Review Guidelines](https://developer.apple.com/app-store/review/guidelines/) · [Google Play Payments](https://support.google.com/googleplay/android-developer/answer/9858738)

## Sequência e marcos de aceite

| Incremento | Dependência | Marco de aceite |
| --- | --- | --- |
| Revisão do piloto e prontidão comercial | Evidências do piloto de 30 dias e cliente autorizado | Relatório, pendências priorizadas, política comercial e orçamento aprovados |
| Portal e infraestrutura de homologação | Domínio, e-mail, autenticação e isolamento | Cadastro por e-mail, primeira empresa, login, restauração e ingestão HTTPS em ambiente de teste |
| Assinatura em sandbox e ativação | Provedor escolhido e regras de acesso decididas | Cliente de teste se cadastra, paga, recebe confirmação, baixa e ativa um agente Linux. Duplicatas e falhas foram exercitadas |
| Distribuição Windows e macOS | Adaptadores por sistema, CI e assinatura | Cada instalador inicia automaticamente e envia o primeiro heartbeat em máquina limpa |
| Lançamento web | Homologação, contratos, privacidade, backup e suporte | Fluxo real completo aprovado e monitorado |
| PWA e apps Android/iOS | Portal estável e revisão das lojas | Leitura de incidentes e notificações verificadas em dispositivos reais |

O primeiro incremento proposto após a revisão é o **portal em homologação com cadastro por e-mail, criação de empresa e fluxo de checkout em sandbox**. A cobrança real, a escolha final da VPS e a publicação de instaladores dependem das aprovações e testes acima.

As regras comerciais definidas e o resultado da validação da aplicação estão no [guia Mercado Pago em sandbox](MERCADO-PAGO.md).
