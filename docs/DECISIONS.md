# Decisões

| Decisão | Motivo e revisão |
|---|---|
| Usar Python, SQLite e `unittest` disponíveis no sistema no primeiro incremento | Permite reproduzir a CLI e seus testes sem instalar pacotes. Reavaliar pytest conforme o agente evoluir. |
| Exercitar as transições primeiro com três registros fictícios | Resultados determinísticos permitem validar persistência e limiares antes de depender da rede. |
| Usar UUID para identidade e IP como atributo | Um endereço pode mudar ou ser reutilizado. |
| Projetar autenticação, escopo e idempotência antes da API | Os contratos orientam os testes de autorização e reenvio. |
| Manter o protótipo local e adiar cobrança | A hipótese comercial ainda precisa de evidências e a operação externa depende de isolamento e segurança validados. |

## Ferramentas verificadas

| Ferramenta | Versão | Licença principal do projeto |
|---|---|---|
| Python, incluindo `unittest` | 3.12.3 | Python Software Foundation License, com avisos de componentes |
| SQLite | 3.45.1 | Núcleo em domínio público |
| Git | 2.43.0 | GPL-2.0, com avisos de componentes |

As licenças acima descrevem as ferramentas utilizadas. Os detalhes de empacotamento estão em `/usr/share/doc/python3.12/copyright`, `/usr/share/doc/libsqlite3-0/copyright` e `/usr/share/doc/git/copyright`. Licenças de dependências futuras e a licença do código do projeto seguem pendentes.

## Estado local no primeiro incremento

Cada dispositivo recebe UUID ao ser cadastrado. O estado começa em `unknown` e alcança `online` após o limiar de respostas consecutivas, inclusive na primeira confirmação. Uma observação de sinal contrário reinicia a contagem. A escrita serializa a leitura e atualização da sequência em uma transação SQLite, preservando observações concorrentes do mesmo dispositivo.

## Sondagens locais

O primeiro scheduler executa em primeiro plano, sequencialmente e com uma lista explícita de IDs. A configuração de sondagem vale para a execução, o que mantém o cadastro e o banco compatíveis com o primeiro incremento. A disponibilidade de um dispositivo continua representando o resultado do método configurado para ele.

ICMP usa o executável `ping` do pacote `iputils-ping` 3:20240117-1ubuntu0.1, com licença BSD-3-Clause conforme `/usr/share/doc/iputils-ping/copyright`. TCP usa a biblioteca padrão do Python.

## Descoberta IPv4

Limitar a descoberta a redes de até 256 endereços, com dez sondagens por segundo e até doze em execução concorrente. A seleção explícita de interface e prefixo evita atingir redes adjacentes. Usar o cache de vizinhos como indício complementar e manter o cadastro manual para confirmar quais equipamentos devem ser monitorados.

A leitura de endereços, rotas e vizinhos usa `ip` do pacote `iproute2` 6.1.0-1ubuntu6.4. A licença principal é GPL-2 conforme `/usr/share/doc/iproute2/copyright`.

## Diagnóstico

Usar IP literal no teste TCP para que o resultado não dependa da resolução de nomes. Usar `getent ahosts` para reproduzir o caminho de resolução do sistema, que pode incluir cache e fontes locais. O executável pertence ao pacote `libc-bin` 2.39-0ubuntu8.12, da glibc.

## API local e dependências

FastAPI 0.165.0 (MIT), Pydantic 2.14.4 (MIT) e Uvicorn 0.55.0 (BSD-3-Clause) executam o protótipo. HTTPX 0.29.0 (BSD-3-Clause) exercita a API nos testes. As versões transitivas da instalação validada com Python 3.12 estão em `backend/requirements.txt`. As licenças foram conferidas nos metadados dos pacotes instalados.

O protótipo usa SQLite no servidor para persistir o cadastro e a última comunicação. Tokens aleatórios têm 256 bits de entropia e só o digest é gravado, permitindo revogação imediata. Vínculos de site e empresa, limitação por agente e TLS ficam para etapas posteriores.

Executar o emissor de heartbeat em paralelo ao processo de sondagens para que uma API indisponível não atrase a coleta local. No protótipo, a conexão HTTP fica restrita ao loopback e a credencial é fornecida por variável de ambiente. O emissor registra apenas a classe do erro ou o recibo e encerra diante de uma rejeição permanente.

Registrar somente transições de estado na fila e manter o UUID original em cada reenvio. Ao atingir o limite da fila, preservar o estado anterior e sinalizar a interrupção da coleta, evitando uma transição sem registro. Nesta fase, o vínculo de UUIDs no backend é feito pela CLI local e impede que um agente publique eventos de dispositivo pertencente a outro.

O protótipo tem uma credencial de leitura vinculada a um agente, configurada no processo da API. Essa credencial permite testar o fluxo do dashboard local antes das sessões de usuário da Fase 6. Derivar os incidentes das transições mantém a ordem de observação mesmo quando o envio ocorre com atraso.

Conservar um snapshot por dispositivo para limitar armazenamento e tráfego. Enviar a duração da sondagem bem-sucedida medida no agente, com o custo da execução de `ping` incluído na medição ICMP. O histórico continua usando transições para manter o início e fim dos incidentes.

A retenção usa o horário da observação, preservando as transições essenciais à leitura no limite da janela. Registrar impressões digitais dos eventos expirados permite manter a idempotência e detectar reaproveitamento de IDs. O tamanho dessa tabela precisa ser medido antes da operação comercial.

## Interface web

Vue 3.5.46, Vite 8.4.0, plugin Vue 6.0.11 e vue-tsc 3.3.14 têm licença MIT. TypeScript 6.0.3 usa Apache-2.0. O ensaio usou Node.js 22.21.1 e npm 11.8.0. As versões instaladas estão fixadas no lockfile do frontend.

O proxy do Vite fica em loopback e limita o encaminhamento às duas rotas de leitura. A credencial é lida no processo do Vite. A interface foi desenvolvida para a API local enquanto o projeto prepara as sessões de usuário da Fase 6.

Simular entregas gravando alertas no SQLite na mesma transação dos eventos. Uma recuperação gera alerta apenas quando existe uma queda simulada correspondente. Usar uma janela inicial de 180 s para heartbeat e para a idade da observação evita simular notificações para eventos antigos após reconexão.

Usar pausa manual com duração por dispositivo. Suprimir notificações durante a manutenção, inclusive para eventos observados durante a pausa e recebidos logo depois. Usar o mesmo histórico de dispositivos e incidentes da API para gerar os relatórios, com saída pelo terminal para permitir escolher o destino.

O emissor Telegram usa a biblioteca padrão e é opcional. Persistir a tentativa antes do envio evita que duas instâncias enviem o mesmo alerta. Após uma falha ambígua, exigir conferência do operador reduz o risco de duplicatas. O vínculo inicial cobre apenas alertas novos e mantém a entrega associada ao bot e ao chat autorizados.

## Base de isolamento no PostgreSQL

Validar com PostgreSQL 16.15 do pacote Ubuntu 16.15-0ubuntu0.24.04.1, licenciado sob PostgreSQL License no núcleo. O ensaio usou binários extraídos em `/tmp` e um socket Unix privado. Usar RLS com papel sem privilégios administrativos e chaves compostas para restringir leitura, escrita e referências. Os logins SCRAM são descartáveis e servem para validar a fronteira do banco antes da integração com autenticação HTTP.

A API experimental usa Psycopg e Psycopg Binary 3.3.9 (LGPL-3.0-only, conforme os metadados instalados). Cada conexão de execução tem o escopo de uma empresa. Sessões administrativas são emitidas por um operador, expiram, podem ser revogadas e são verificadas a cada requisição. [Instalação do Psycopg](https://www.psycopg.org/psycopg3/docs/basic/install.html)

A migração aceita somente vínculos explicitamente mapeados de agente para empresa e site. A simulação usa a mesma transação da importação e reverte ao final. UUIDs são preservados, conflitos abortam o lote e os digests legados não são copiados. A origem permanece disponível para conciliação e para um ensaio posterior de troca operacional.

Emitir tokens PostgreSQL com prefixo próprio de agente e UUID público da empresa para localizar a conexão. Preservar o cliente de heartbeat do SQLite aceitando também o formato legado no agente. O PostgreSQL guarda apenas o digest e usa uma operação atômica para verificar a credencial e atualizar o heartbeat.

Serializar a ingestão por agente no PostgreSQL, usando o mesmo bloqueio de linha que concorre com rotação e revogação. Manter a chave de idempotência por empresa, agente e ID de evento. Atualizar snapshots somente quando a observação recebida for mais recente.

Preservar os recibos de expiração na migração para que reenvios conhecidos não reintroduzam eventos antigos. Usar a mesma operação de escrita de eventos e snapshots da API e manter a observação mais recente no destino.

Usar uma configuração explícita por site para o proxy do dashboard PostgreSQL. Manter tarefas operacionais em processos separados. Aplicar cota persistente por agente e auditar operações de credencial e cadastro. Validar restauração em instância independente com papéis reprovisionados e conteúdo conciliado.

Instalar o agente Linux por usuário e usar o alvo systemd para reunir os três processos existentes. Separar configuração e dados dos arquivos da versão permite atualizar ou remover o programa preservando o estado local. O ensaio usou Python 3.12.3 e systemd 255 do Linux Mint.

Usar o transporte HTTPS da biblioteca padrão para destinos remotos, exigindo validação de identidade e aceitando uma CA privada explícita. Preparar uma instalação de sistema com conta dedicada para operar sem login, preservando a opção por usuário no desenvolvimento.

Usar um ensaio local reproduzível como referência antes de instalar no estabelecimento. O ensaio combina o lançador empacotado, a API PostgreSQL e transporte HTTPS real, com interrupção de serviço e coleta em loopback.
