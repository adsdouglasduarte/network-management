# Monitoramento de redes para pequenas empresas

Projeto independente para ajudar pequenos negócios sem TI dedicado a identificar equipamentos afetados, entender os sintomas observados e abrir chamados com evidências. O nome comercial está em aberto.

## Documentação do piloto e da produção

- [Operação do piloto](docs/OPERACAO-PILOTO.md) cobre acesso pela LAN, descoberta, diagnósticos, alertas, permissões e faturamento demonstrativo.
- [Situação do projeto](docs/STATUS.md) registra o que foi entregue, validado e o que está em aberto.
- [Plano de produção e distribuição](docs/PRODUCAO.md) detalha o portal, cadastro por e-mail, checkout, VPS, instaladores e apps Android/iOS.
- [Arquitetura](docs/ARCHITECTURE.md) e [Decisões](docs/DECISIONS.md) registram os componentes e as escolhas técnicas.

## Reproduzir a verificação do ambiente

Execute na raiz do projeto:

```sh
python3 --version
git --version
free -h
df -h .
getconf _NPROCESSORS_ONLN
command -v ping
python3 -c 'import sqlite3, unittest; db = sqlite3.connect(":memory:"); print(sqlite3.sqlite_version, db.execute("SELECT 1").fetchone()[0])'
```

A última linha imprime a versão do SQLite e o resultado `1`, usando um banco em memória. A importação de `unittest` confirma a disponibilidade do executor de testes previsto para o primeiro incremento. `command -v ping` localiza o executável sem transmitir pacotes.

## Experimentar o agente local

Execute na raiz do projeto. O exemplo cria um banco temporário e usa endereços reservados para documentação. Cada comando abre o mesmo banco novamente.

```sh
monitor_demo_dir=$(mktemp -d)
monitor_demo_db="$monitor_demo_dir/agent.sqlite3"
python3 -m agent --help
caixa_id=$(python3 -m agent --db "$monitor_demo_db" add Caixa 192.0.2.10)
python3 -m agent --db "$monitor_demo_db" add Impressora 192.0.2.11
python3 -m agent --db "$monitor_demo_db" add Roteador 2001:db8::1
python3 -m agent --db "$monitor_demo_db" list

for tentativa in 1 2 3; do
  python3 -m agent --db "$monitor_demo_db" simulate "$caixa_id" failure
done
for tentativa in 1 2; do
  python3 -m agent --db "$monitor_demo_db" simulate "$caixa_id" success
done
python3 -m agent --db "$monitor_demo_db" list
python3 -m unittest discover -s tests -v
```

Os três aparelhos começam em `unknown`. A terceira falha consecutiva leva o Caixa a `unavailable`. A segunda resposta consecutiva leva a `online`. Os outros dois permanecem em `unknown`. O campo `last_observed_at` guarda a hora da observação em UTC.

O comando `simulate` grava resultados fictícios sem enviar pacotes. As opções `--failure-threshold` e `--recovery-threshold` valem para cada invocação de `simulate`. Use os mesmos valores durante uma sequência para reproduzir um conjunto de regras.

## Executar sondagens autorizadas

Use um banco separado da simulação. Comece pelo loopback do próprio notebook:

```sh
monitor_probe_dir=$(mktemp -d)
monitor_probe_db="$monitor_probe_dir/agent.sqlite3"
local_id=$(python3 -m agent --db "$monitor_probe_db" add Local 127.0.0.1)
python3 -m agent --db "$monitor_probe_db" run "$local_id" --once
python3 -m agent --db "$monitor_probe_db" list
```

Sem `--once`, a CLI repete os ciclos até Ctrl+C. Use `--tcp-port PORTA` para testar uma porta conhecida e autorizada. Passe um ou mais IDs explícitos. Cada execução usa o mesmo protocolo, porta e limiares para esses IDs. Mantenha um único ciclo por dispositivo e use um banco separado para comparar protocolos, pois o estado atual é por dispositivo.

O intervalo padrão é 60 s entre inícios de ciclos, e cada sondagem espera até 2 s pela resposta. Se o ciclo demorar mais que o intervalo, o próximo começa após o término. Cada linha JSON traz `success`, `failure` ou `error`. Um erro local é exibido sem alterar o estado. No modo `--once`, erro local encerra com código 1 depois do ciclo. Uma falha de rede conta para o limiar e continua sendo um resultado válido do ciclo.

ICMP indica resposta à sondagem. TCP indica que a conexão pôde ser aberta na porta configurada. O ICMP requer que o executável `ping` tenha permissão de abrir o socket no ambiente.

## Descobrir hosts na rede local

Use uma sub-rede IPv4 autorizada e diretamente conectada ao notebook. Confira a interface e o prefixo com `ip -br -4 addr show`. Exemplo para a rede Wi-Fi usada no ensaio:

```sh
python3 -m agent discover 192.168.18.0/24 --interface wlp0s20f3
```

O comando precisa de `ip` (iproute2) e `ping` (iputils) no Linux. Aceita redes de até 256 endereços e inicia até 10 sondagens ICMP por segundo. O resultado indica IP local, resposta ICMP e presença na tabela de vizinhos, conforme as evidências disponíveis. A marca `gateway` identifica o roteador da rota padrão. A tabela pode conter registros antigos. Equipamentos adormecidos, com ICMP filtrado ou isolados pelo Wi-Fi podem ficar ausentes. Confira a lista antes de usar `add` para cadastrar dispositivos que deseja monitorar.

## Verificar sintomas de conectividade

Para testar somente o gateway autorizado:

```sh
python3 -m agent diagnose --gateway 192.168.18.1
```

Acrescente `--external-ip IP --external-port PORTA` para verificar uma conexão TCP com um destino autorizado. Acrescente `--dns-name DOMÍNIO` para consultar um domínio autorizado pelo resolvedor do sistema. As opções externas ficam desativadas por padrão. A resolução usa `getent` e pode aproveitar cache ou outras fontes do sistema, conforme sua configuração.

O JSON mostra o resultado de cada verificação em `checks` e possíveis explicações em `hypotheses`, com grau de confiança. Uma resposta do gateway confirma o caminho até ele naquele momento. Uma conexão TCP só confirma acesso à porta testada.

## Rodar o heartbeat local

Na raiz do projeto, instale as versões fixadas no ambiente virtual e verifique o backend:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -m unittest discover -s backend/tests -v
```

Gere uma credencial individual e inicie o servidor. A CLI mostra o ID e o token uma vez. Guarde o token em local privado e evite compartilhar a saída do terminal. Por padrão, CLI e servidor usam `backend.sqlite3` na raiz. Para outro banco, defina `MONITOR_API_DB` com o mesmo caminho em ambos os terminais.

```sh
.venv/bin/python -m backend provision
.venv/bin/python -m uvicorn backend.api:create_app --factory --host 127.0.0.1 --port 8000
```

Em outro terminal Bash, cole o token no prompt. O valor fica fora do histórico e dos argumentos do processo.

```sh
curl -sS http://127.0.0.1:8000/health
read -rs -p 'Token do agente: ' monitor_agent_token
printf '\n'
MONITOR_AGENT_TOKEN="$monitor_agent_token" python3 -m agent heartbeat --once
unset monitor_agent_token
```

O agente imprime o `received_at` em UTC ao receber a confirmação. Para envio contínuo, execute o mesmo comando sem `--once` antes de limpar a variável. O intervalo padrão é 60 s. Use `--port` se o Uvicorn estiver em outra porta de localhost. O emissor pode rodar em um terminal separado de `agent run` e retoma o envio no próximo ciclo após falhas transitórias.

Para revogar, execute `.venv/bin/python -m backend revoke ID_DO_AGENTE` com o ID emitido no cadastro. Quando a API responde 401, o emissor registra a rejeição e encerra com código 1. O banco local do monitoramento continua independente do heartbeat.

## Sincronizar mudanças de estado e últimas sondagens

Cadastre um dispositivo no agente e vincule o ID retornado ao agente provisionado no backend. O comando `register-device` usa o mesmo `MONITOR_API_DB` do Uvicorn quando essa variável estiver definida. O exemplo abaixo usa um dispositivo fictício e um banco temporário do agente. Execute os dois blocos no mesmo terminal Bash.

```sh
monitor_sync_dir=$(mktemp -d)
monitor_sync_db="$monitor_sync_dir/agent.sqlite3"
monitor_device_id=$(python3 -m agent --db "$monitor_sync_db" add 'Dispositivo fictício' 192.0.2.10)
read -r -p 'ID do agente provisionado: ' monitor_agent_id
.venv/bin/python -m backend register-device "$monitor_agent_id" "$monitor_device_id"
python3 -m agent --db "$monitor_sync_db" simulate "$monitor_device_id" success --recovery-threshold 1
python3 -m agent --db "$monitor_sync_db" queue
```

Com a API ativa em localhost, envie a fila. O token deve corresponder ao ID usado no vínculo.

```sh
read -rs -p 'Token do agente: ' monitor_agent_token
printf '\n'
MONITOR_AGENT_TOKEN="$monitor_agent_token" python3 -m agent --db "$monitor_sync_db" sync --once
unset monitor_agent_token
python3 -m agent --db "$monitor_sync_db" queue
```

Enquanto a API estiver fora do ar, as mudanças ficam no SQLite. O agente guarda também um snapshot pendente por dispositivo, substituído pela próxima sondagem. `agent queue` mostra as duas contagens. `agent sync` envia primeiro as transições e depois os snapshots. Sem `--once`, o emissor tenta de novo após erros transitórios, com espera crescente e variação aleatória. Um erro permanente, como dispositivo sem vínculo ou token revogado, encerra o emissor e mantém a fila. Quando a fila atinge 10.000 eventos, uma nova transição é interrompida com erro e o estado anterior é preservado. Nesse caso, sincronize a fila antes de reiniciar a coleta.

## Consultar dispositivos e incidentes

Para habilitar as consultas, reinicie o servidor em localhost com o ID de um agente provisionado e um token dedicado à leitura. Use o mesmo banco da API que recebeu os eventos.

```sh
read -r -p 'ID do agente provisionado: ' MONITOR_API_READ_AGENT_ID
MONITOR_API_READ_TOKEN=$(python3 -c 'from secrets import token_urlsafe; print(token_urlsafe(32))')
printf 'Token de leitura para este ensaio local: %s\n' "$MONITOR_API_READ_TOKEN"
export MONITOR_API_READ_AGENT_ID MONITOR_API_READ_TOKEN
.venv/bin/python -m uvicorn backend.api:create_app --factory --host 127.0.0.1 --port 8000
unset MONITOR_API_READ_AGENT_ID MONITOR_API_READ_TOKEN
```

Em outro terminal Bash, cole a credencial de leitura no prompt:

```sh
read -rs -p 'Token de leitura: ' monitor_read_token
printf '\n'
for endpoint in devices incidents; do
  printf 'Authorization: Bearer %s\n' "$monitor_read_token" |
    curl -sS -H @- "http://127.0.0.1:8000/v1/$endpoint?limit=25"
  printf '\n'
done
unset monitor_read_token
```

Use o `next_cursor` como parâmetro `cursor` para obter a página seguinte, mantendo os filtros. Incidentes aceitam filtro `device_id`. Para preencher nome e endereço no backend, repita `register-device` para o mesmo vínculo com `--name NOME --ip IP`.

O estado fica `unknown` quando o agente está há 180 s sem heartbeat. O horário retornado representa a última sondagem sincronizada ou, se houver uma transição mais recente, o horário dessa transição. A duração de uma sondagem bem-sucedida aparece em `latency_ms`. Em ICMP, a medição inclui a execução do processo `ping`. Em TCP, mede a abertura da conexão. Sondagens simuladas ou sem resposta retornam latência nula.

## Retenção de eventos

A API aplica o corte de 90 dias ao iniciar e repete a limpeza a cada hora enquanto estiver em execução. Para usar outro prazo, defina `MONITOR_EVENT_RETENTION_DAYS` antes de iniciar o servidor. O valor deve ser um inteiro de 1 a 3650. Reduzir o prazo pode remover histórico na próxima inicialização. Aumentá-lo vale para os cortes futuros.

A limpeza preserva as transições necessárias para mostrar o último estado e os incidentes que atravessam o corte. A API guarda um resumo criptográfico por evento descartado para reconhecer reenvios. Se `agent sync` mostrar `expired`, o servidor confirmou a remoção desses itens da fila local sem incluí-los no histórico consultável.

## Abrir o dashboard local

Inicie a API em `127.0.0.1:8000` conforme [Consultar dispositivos e incidentes](#consultar-dispositivos-e-incidentes). Use Node.js 22.21 ou compatível com Vite 8. Em outro terminal Bash, a partir da raiz, instale as dependências registradas e cole o mesmo token de leitura configurado na API:

```sh
npm --prefix frontend ci
read -rs -p 'Token de leitura da API: ' monitor_read_token
printf '\n'
MONITOR_API_READ_TOKEN="$monitor_read_token" npm --prefix frontend run dev
unset monitor_read_token
```

Abra [http://127.0.0.1:5173](http://127.0.0.1:5173). O painel atualiza a cada 30 segundos. Use a busca por nome ou IP, selecione um estado e clique em um dispositivo para ver o que verificar. O painel de incidentes mostra casos em aberto ou os dez mais recentes. Os dados aparecem após sincronizar dispositivos e observações na API.

O Vite encaminha somente as duas consultas para a API local e acrescenta a credencial no servidor. Mantenha a variável com o nome `MONITOR_API_READ_TOKEN`, sem o prefixo `VITE_`. O protótipo foi preparado para uso em localhost.

```sh
npm --prefix frontend test
npm --prefix frontend run build
```

## Consultar alertas simulados

A API registra uma simulação de alerta quando recebe a primeira transição para sem resposta e outra quando recebe a recuperação daquela queda. O alerta exige um heartbeat recente e uma transição observada nos últimos 180 segundos. O horário da observação e o horário da simulação ficam em UTC. Consulte o mesmo banco usado pela API:

```sh
.venv/bin/python -m backend alerts --limit 25
```

Para reproduzir em um banco de teste, vincule um dispositivo fictício, envie um heartbeat recente e use `agent simulate` para gravar uma observação `failure` com `--failure-threshold 1` seguida de uma `success` com `--recovery-threshold 1`. Envie a fila com `agent sync --once` e consulte os alertas. O primeiro registro terá `kind: outage` e o segundo, `kind: recovery`. A listagem mostra os mais recentes primeiro.

## Pausar alertas e exportar um relatório

Use o UUID do agente e o UUID do dispositivo no mesmo banco usado pela API. A pausa vale apenas para aquele dispositivo. As sondagens e o histórico continuam durante a pausa.

```sh
.venv/bin/python -m backend silence ID_DO_AGENTE ID_DO_DISPOSITIVO --minutes 30
.venv/bin/python -m backend silence ID_DO_AGENTE ID_DO_DISPOSITIVO --minutes 0
```

O primeiro comando pausa os alertas por 30 minutos. O segundo encerra a pausa antes do prazo. Alertas suprimidos durante a pausa não são enviados depois.

Para exportar os dispositivos e os incidentes retidos, execute na raiz do projeto e escolha nomes ainda livres para os arquivos:

```sh
.venv/bin/python -m backend report ID_DO_AGENTE --format html > relatório.html
.venv/bin/python -m backend report ID_DO_AGENTE --format csv > relatório.csv
```

Os relatórios incluem horários UTC, observações, duração quando disponível, evidências e limitações. Os arquivos podem conter IPs internos e nomes de equipamentos.

## Configurar alertas no Telegram

Use um bot dedicado de teste e um chat privado autorizado. Crie o bot no BotFather, abra o chat do bot e envie `/start`. Confirme o ID numérico do destino antes de ativar o emissor. A documentação oficial descreve como criar o bot e consultar o chat em uma atualização. [Criação do bot](https://core.telegram.org/bots/tutorial#obtain-your-bot-token) · [getUpdates](https://core.telegram.org/bots/api#getupdates)

Para testar a entrega antes de ativar o envio contínuo, execute na raiz do projeto:

```sh
.venv/bin/python -m backend.telegram_check
```

O comando pede o token de forma oculta, procura o `/start` recebido de um chat privado e pede confirmação do destino. Com `SIM`, usa um banco temporário e envia dois alertas fictícios. Se você já conhece o ID do chat, acrescente `--chat-id ID_DO_CHAT` para pular a consulta de atualizações.

No terminal Bash, leia o token pelo prompt e mantenha o mesmo `MONITOR_API_DB` da API. Use um agente de teste com dispositivos fictícios:

```sh
read -rs -p 'Token do bot: ' monitor_telegram_token
printf '\n'
read -r -p 'ID numérico do chat autorizado: ' monitor_telegram_chat
read -r -p 'ID do agente de teste: ' monitor_telegram_agent
MONITOR_TELEGRAM_BOT_TOKEN="$monitor_telegram_token" \
  MONITOR_TELEGRAM_CHAT_ID="$monitor_telegram_chat" \
  .venv/bin/python -m backend telegram "$monitor_telegram_agent"
unset monitor_telegram_token monitor_telegram_chat monitor_telegram_agent
```

A primeira execução vincula o agente ao bot e ao chat e considera apenas alertas novos. Em outro terminal, envie um heartbeat e sincronize uma queda e uma recuperação fictícias. A recuperação só é enviada se o Telegram confirmou a queda. Confira as últimas tentativas com `.venv/bin/python -m backend telegram-status ID_DO_AGENTE`. O status `sent` inclui o ID da mensagem no Telegram. Um envio sem confirmação fica como `uncertain` e exige conferência no chat para evitar duplicatas.

## Verificar isolamento no PostgreSQL

A Fase 6 tem uma base de testes separada. Com os binários do PostgreSQL 16 disponíveis, informe o diretório que contém `initdb`, `pg_ctl` e `psql` e execute:

```sh
MONITOR_PG_BIN=/usr/lib/postgresql/16/bin bash backend/postgres/check-local.sh
```

O script cria uma instância descartável em `/tmp`, usa um socket Unix privado, testa dois logins SCRAM e encerra a instância. O dashboard continua usando o backend SQLite enquanto a integração com PostgreSQL e a migração estão em desenvolvimento.

### Testar as sessões HTTP no PostgreSQL

Instale o driver no ambiente virtual e repita o teste em uma instância descartável:

```sh
.venv/bin/python -m pip install -r backend/requirements-postgres.txt
MONITOR_PG_BIN=/usr/lib/postgresql/16/bin bash backend/postgres/check-local.sh --http
```

O teste cobre as rotas de consulta por site e de cadastro por agente, com credenciais separadas para duas empresas. O módulo experimental `backend.pg_api:create_app` usa `MONITOR_PG_TENANT_CONNECTIONS`, um objeto JSON que associa UUIDs de empresas às conexões privadas de serviço. Em uma instância já preparada, aplique `backend/postgres/http_sessions.sql` depois de `schema.sql`. O operador pode usar `python -m backend.pg_sessions issue` e `revoke` com `MONITOR_PG_ADMIN_DSN` no terminal administrativo. Use `--help` para ver os argumentos. O servidor da API usa apenas as conexões restritas. Mantenha as conexões e os tokens fora do Git.

### Ensaiar a migração do SQLite

A suíte cria dois bancos descartáveis e testa simulação, gravação, reexecução e rollback:

```sh
MONITOR_PG_BIN=/usr/lib/postgresql/16/bin bash backend/postgres/check-local.sh --migration
```

Para montar outra simulação, use uma cópia consistente do **SQLite central**, o schema PostgreSQL aplicado e empresas e sites previamente cadastrados. Mantenha a cópia e o mapa fora do Git. O mapa deve ter uma entrada por agente:

```json
{
  "30000000-0000-0000-0000-000000000001": {
    "tenant_id": "00000000-0000-0000-0000-000000000001",
    "site_id": "20000000-0000-0000-0000-000000000001"
  }
}
```

Defina `MONITOR_PG_ADMIN_DSN` no terminal administrativo. Por padrão, o comando executa a transação para validar o resultado e faz rollback:

```sh
.venv/bin/python -m backend.pg_migrate --sqlite /caminho/copia.sqlite3 --mapping /caminho/mapa.json
```

A opção `--apply` grava no destino. O relatório informa totais por empresa e site. A importação básica inclui agentes, vínculos e dispositivos. Para incluir eventos, snapshots e recibos de expiração, aplique `agent_ingestion.sql` e `event_receipts.sql` no destino e acrescente `--history`. Credenciais operacionais são emitidas separadamente. Use primeiro a simulação em um banco descartável.

### Testar o heartbeat no PostgreSQL

O ensaio `check-local.sh --http` aplica também `backend/postgres/agent_heartbeat.sql`. Em uma instância preparada, use o terminal administrativo com `MONITOR_PG_ADMIN_DSN`:

```sh
.venv/bin/python -m backend.pg_agents rotate ID_DA_EMPRESA ID_DO_AGENTE
```

Com a API PostgreSQL experimental em localhost, cole a credencial no prompt:

```sh
read -rs -p 'Token do agente: ' monitor_agent_token
printf '\n'
MONITOR_AGENT_TOKEN="$monitor_agent_token" python3 -m agent heartbeat --port 8000 --once
unset monitor_agent_token
```

`rotate` emite um token para um agente existente e invalida o anterior. Use `revoke` com os mesmos IDs para revogar o agente. Mantenha a saída com a credencial fora do Git.

### Testar a ingestão no PostgreSQL

O ensaio `check-local.sh --http` também aplica `backend/postgres/agent_ingestion.sql` e verifica eventos e snapshots com duas empresas fictícias. Em uma instância preparada, aplique a migração após `agent_heartbeat.sql`. Com os dispositivos vinculados ao agente no PostgreSQL e a API experimental em localhost, use o token PostgreSQL com `agent sync --port 8000 --once`, da mesma forma que no ensaio SQLite. O teste automatizado usa dados descartáveis.

### Ensaiar a operação e a restauração

Com o driver instalado e as dependências do frontend disponíveis, execute em um ambiente local com as portas 8001 e 5177 livres:

```sh
MONITOR_PG_BIN=/usr/lib/postgresql/16/bin MONITOR_PG_TEST_DASHBOARD=1 \
  bash backend/postgres/check-local.sh --operations
```

O ensaio usa duas instâncias descartáveis. Confere dispositivos, incidentes e alertas pelo PostgreSQL, simula o Telegram, testa retenção e limite de requisições, gera o backup e restaura dados e papéis em outra instância. O teste do Vite pode ser omitido deixando `MONITOR_PG_TEST_DASHBOARD` sem valor.

Para experimentar com uma instância preparada, aplique as migrações em ordem: `schema.sql`, `http_sessions.sql`, `agent_heartbeat.sql`, `agent_ingestion.sql`, `event_receipts.sql`, `operations.sql` e `telegram_rebind.sql`. Inicie a API em um terminal com as conexões de serviço configuradas:

```sh
.venv/bin/python -m uvicorn backend.pg_api:create_app --factory --host 127.0.0.1 --port 8001
```

Em outro terminal, informe o site e uma sessão de leitura emitida para a empresa desse site. O Vite guarda a sessão no servidor:

```sh
read -r -p 'ID do site: ' monitor_pg_site
read -rs -p 'Sessão de leitura: ' monitor_pg_read_token
printf '\n'
MONITOR_DASHBOARD_PG_SITE="$monitor_pg_site" MONITOR_API_READ_TOKEN="$monitor_pg_read_token" \
  npm --prefix frontend run dev
unset monitor_pg_site monitor_pg_read_token
```

O operador pode aplicar uma pausa com `python -m backend.pg_alerts ID_EMPRESA ID_DISPOSITIVO --minutes 30`, ou executar a retenção a cada hora com `python -m backend.pg_retention --loop`, usando `MONITOR_PG_ADMIN_DSN` no terminal administrativo. O emissor opcional `python -m backend.pg_telegram ID_EMPRESA ID_AGENTE` usa uma conexão de serviço restrita, o token do bot e um chat autorizado. Para backups externos ao ensaio, proteja o dump, guarde a definição dos papéis separadamente e reprovisione as senhas antes de validar o acesso na instância restaurada.

## Instalar o agente como serviço Linux

O instalador usa Python 3 e instala no perfil atual, sem sudo. Em um primeiro ensaio, prepare um diretório descartável e valide as unidades:

```sh
monitor_stage=$(mktemp -d)
python3 scripts/install-agent.py install --root "$monitor_stage"
systemd-analyze --user verify "$monitor_stage"/config/systemd/user/monitor-de-rede*
```

Para instalar no seu perfil, execute `python3 scripts/install-agent.py install`. O instalador usa os caminhos XDG do terminal, ou `~/.config`, `~/.local/share` e `~/.local/state`. Na raiz do repositório, use o banco instalado para cadastrar um destino autorizado. O exemplo usa loopback:

```sh
monitor_config=${XDG_CONFIG_HOME:-$HOME/.config}/monitor-de-rede
monitor_state=${XDG_STATE_HOME:-$HOME/.local/state}/monitor-de-rede
python3 -m agent --db "$monitor_state/agent.sqlite3" add Notebook 127.0.0.1
```

Em `$monitor_config/agent.json`, cole os IDs retornados em `device_ids`. Defina `protocol` como `icmp` ou `tcp`. Para TCP, inclua `tcp_port`, uma porta conhecida do dispositivo. Use `failure_threshold` e `recovery_threshold` para ajustar quantas sondagens consecutivas confirmam a queda e a recuperação. Os valores padrão são 3 e 2. A porta local da API é configurável por `api_port` (8000 no protótipo SQLite e 8001 no PostgreSQL experimental). Grave o token provisionado em um arquivo privado:

```sh
(
  umask 077
  read -rs -p 'Token do agente: ' monitor_agent_token
  printf '\n'
  touch "$monitor_config/token" &&
    chmod 600 "$monitor_config/token" &&
    printf '%s\n' "$monitor_agent_token" > "$monitor_config/token"
)
systemctl --user daemon-reload
systemctl --user enable --now monitor-de-rede.target
systemctl --user status monitor-de-rede-probe.service monitor-de-rede-heartbeat.service monitor-de-rede-sync.service
journalctl --user -u monitor-de-rede-sync.service -n 40 --no-pager
```

Para atualizar, execute o instalador novamente e use `systemctl --user daemon-reload` e `systemctl --user restart monitor-de-rede.target`. Para remover, use `systemctl --user disable --now monitor-de-rede.target`, `python3 scripts/install-agent.py uninstall` e `systemctl --user daemon-reload`. A atualização e a remoção preservam o banco, a configuração e o token.

Essa instalação usa o gerenciador systemd do usuário. Ela é adequada para desenvolvimento com a sessão aberta.

### Conectar o agente por HTTPS

Em `agent.json`, adicione `api_host` com o host autorizado e configure `api_port` como 443, ou como a porta HTTPS da sua API. Para uma CA privada, use `api_ca_file` com um caminho absoluto ou relativo ao diretório de configuração. Quando houver `api_host`, o agente usa HTTPS com verificação de certificado e de identidade do host. Sem `api_host`, usa HTTP apenas em `127.0.0.1`.

Para verificar uma vez, use `python3 -m agent heartbeat --api-host HOST_AUTORIZADO --once` com a credencial carregada como nos exemplos locais. Acrescente `--ca-file CAMINHO_PEM` se a API usar uma CA privada. O comando `sync` aceita os mesmos parâmetros.

### Preparar o serviço para subir no boot

Valide as unidades de sistema sem ativá-las:

```sh
monitor_stage=$(mktemp -d)
python3 scripts/install-agent.py install --root "$monitor_stage" --system-user "$(id -un)"
systemd-analyze --recursive-errors=yes verify "$monitor_stage"/systemd/system/monitor-de-rede*
```

Em uma máquina de piloto autorizada, o operador prepara uma conta Linux dedicada, existente e sem privilégios de root, e instala com `scripts/install-agent.py install --system-user NOME_DA_CONTA` usando permissão administrativa. A instalação usa `/usr/local/lib/monitor-de-rede`, `/etc/monitor-de-rede` e `/var/lib/monitor-de-rede`. Configure o JSON e o banco nesses caminhos. O token em `/etc/monitor-de-rede/token` deve pertencer à conta do serviço, com modo 0600 ou 0400. Após a configuração, o operador usa `systemctl daemon-reload` e `systemctl enable --now monitor-de-rede.target`. Use `journalctl -u monitor-de-rede-sync.service` para diagnóstico da unidade de sistema.

Antes do piloto, confirme em uma máquina autorizada que a instalação sobe após o boot e continua coletando sem login de usuário. Use uma única instalação ativa para o mesmo agente.

### Validar a sondagem antes do login

Em um notebook autorizado sem configuração de sistema existente, execute no terminal local:

```sh
sudo bash scripts/prepare-agent-boot-test.sh
```

O ensaio cria uma conta de serviço se necessário e habilita apenas a sondagem de `127.0.0.1` após confirmar que o dispositivo ficou online. Ele não agenda a reinicialização. Salve seu trabalho, reinicie, aguarde cerca de 20 segundos na tela de login e consulte o journal após entrar:

```sh
sudo journalctl -b -u monitor-de-rede-probe.service --no-pager -n 30
```

Para retirar a configuração de boot do ensaio, execute `sudo systemctl disable --now monitor-de-rede-probe.service`. A preparação não ativa o heartbeat nem a sincronização.

### Reproduzir o ensaio ponta a ponta

Com PostgreSQL 16, OpenSSL e as dependências da API instalados, execute:

```sh
MONITOR_PG_BIN=/usr/lib/postgresql/16/bin bash backend/postgres/check-local.sh --pilot
```

O ensaio prepara o agente Linux em `/tmp`, inicia o PostgreSQL por socket Unix e a API HTTPS em loopback. Um serviço TCP fictício responde, para durante a interrupção da API e volta depois da reconexão. O teste confere a fila local, os três estados gravados, o snapshot final e o par de alertas pendentes no PostgreSQL. Os processos e as credenciais descartáveis são removidos ao terminar.

### Validar o Telegram pelo PostgreSQL

Abra um terminal interativo na raiz do projeto:

```sh
bash backend/postgres/check-local.sh --telegram
```

O ensaio cria um PostgreSQL temporário e, se necessário no Linux Mint, extrai os pacotes oficiais em `/tmp` sem instalar serviço. Cole o token no prompt oculto e confirme o chat privado. O teste envia uma queda e uma recuperação fictícias identificadas por `[TESTE PostgreSQL]`. Acrescente `--chat-id ID_DO_CHAT` se a busca pelo `/start` não localizar o chat. A API e o banco em uso ficam fora do ensaio.

### Inventário e contexto da rede

A descoberta com `--details` exibe MAC e a força da evidência. `--inventory` grava MACs confirmados em um inventário local, separado do cadastro monitorado. `--resolve-names` consulta nomes pelo resolvedor do sistema quando solicitado.

```sh
python3 -m agent discover SUBREDE_AUTORIZADA --interface INTERFACE --inventory
python3 -m agent inventory
python3 -m agent rename-discovered ID_DO_INVENTARIO 'Caixa principal'
python3 -m agent network-info
```

O inventário mantém o alias se o mesmo MAC mudar de IP e assinala correspondências ambíguas. `network-info` mostra roteadores da rota padrão IPv4 e, quando o NetworkManager está disponível, SSIDs em cache e sinais de VPN ou túnel. [Manual do nmcli](https://networkmanager.pages.freedesktop.org/NetworkManager/NetworkManager/nmcli.html)

### Vincular o inventário ao monitoramento

No ambiente PostgreSQL de teste, aplique `backend/postgres/device_identity.sql` antes de sincronizar identidades. Primeiro cadastre o dispositivo nos dois lados com o mesmo UUID. Descubra a rede à qual ele pertence e vincule o ID listado no inventário ao ID cadastrado:

```sh
python3 -m agent bind-discovered ID_DO_INVENTARIO ID_DO_DISPOSITIVO
python3 -m agent run ID_DO_DISPOSITIVO \
  --discovery-subnet SUBREDE_AUTORIZADA --discovery-interface INTERFACE
```

O agente redescobre no mesmo escopo a cada 15 minutos por padrão. Ajuste com `--rediscovery-interval` em segundos. O processo de sincronização envia a identidade junto com os dados monitorados. Um conflito pede nova confirmação e aparece como sem confirmação no painel.

Para habilitar o renomeio na GUI PostgreSQL de teste, inicie o Vite com `VITE_MONITOR_INVENTORY_WRITE=1` e uma sessão de proprietário ou técnico em `MONITOR_API_READ_TOKEN` ou `MONITOR_API_READ_TOKEN_FILE`. A sessão de leitor continua bloqueada pela API. A opção deixa a GUI local capaz de editar dispositivos, por isso use somente uma sessão autorizada.

### Diagnosticar um aparelho ou a rede pela GUI local

Para habilitar, configure `MONITOR_DIAGNOSTICS_SITE`, `MONITOR_DIAGNOSTICS_SUBNET` e `MONITOR_DIAGNOSTICS_INTERFACE` na API PostgreSQL local, e `VITE_MONITOR_DIAGNOSTICS=1` no Vite. Use a API na mesma máquina que faz as sondagens. Nenhum teste é acionado ao abrir o painel.

Clique em **Diagnóstico geral** para verificar o roteador da rota padrão da interface e uma amostra de até seis aparelhos cadastrados. Para executar ping e MTR de um aparelho, abra seus detalhes e clique em **Diagnosticar aparelho**. O ping usa 20 pacotes por endereço e mostra respostas, perda, latência média e jitter. O jitter é a média da diferença absoluta entre os tempos de resposta de pings consecutivos. Os detalhes mostram os saltos do MTR e do traceroute quando disponíveis. O painel destaca perda de pacotes, latência média a partir de 100 ms, jitter a partir de 30 ms, conflitos e verificações sem resultado. O diagnóstico geral inclui sinais de conflito, Wi-Fi ativo e VPN detectável. Use **Baixar relatório JSON** para guardar a evidência.

O escopo fica limitado aos IPs cadastrados do site e ao gateway diretamente conectado da sub-rede autorizada. O MTR depende do executável e das permissões locais.

## Documentação

- [Operação do piloto, tempos de coleta e testes de portas](docs/OPERACAO-PILOTO.md)

- [Arquitetura, contratos e ameaças](docs/ARCHITECTURE.md)
- [Decisões e versões](docs/DECISIONS.md)
- [Situação, pendências e roteiro de entrevistas](docs/STATUS.md)

### Validador de URL no piloto local

No painel local, informe qualquer URL pública HTTP ou HTTPS em **Validador de URL** e clique em **Testar URL**. O relatório mostra o IP público do destino usado na conexão, os demais IPv4 encontrados, DNS IPv4, conexão TCP, validação do certificado HTTPS e a primeira resposta HTTP. As etapas com falha aparecem em vermelho. O teste usa o método HEAD e apresenta redirecionamentos como respostas do servidor de origem.

O mesmo campo aceita um IPv4 público direto. O diagnóstico combina ping de 20 pacotes, MTR, traceroute e conexão TCP na porta 443. Se informar uma URL, o teste usa a porta do protocolo da URL e acrescenta a verificação web. Para um serviço atrás do próprio roteador, compare o resultado com um teste a partir de outra conexão, pois o acesso interno ao IP público pode depender de NAT loopback.

Em **Diagnóstico geral**, a seção **Conexões de rede do agente** traz rotas padrão IPv4, indícios de VPN ou túnel, Wi-Fi ativo e os nomes encontrados no cache local. O diagnóstico de URL ou IP indica quando a rota daquele destino passa por um túnel identificado.

A seção **Saúde da internet** mede Google e Cloudflare sob demanda ao abrir o painel e reutiliza a amostra por 60 segundos. Para listar WANs, configure `MONITOR_INTERNET_WANS` com os nomes separados por vírgula no worker local. Para medir o IPv4 público de saída, configure `MONITOR_INTERNET_IPV4_URL` com um endpoint HTTPS autorizado que retorne um IPv4 em texto simples ou JSON com `clientIp`, `asn` e `asOrganization`. O piloto usa o formato público do IPinfo, com `ip` e `org`.

Em **Portas da rede**, escolha até quatro equipamentos monitorados da sub-rede do agente e clique em **Verificar portas**. Preencha o campo opcional para testar apenas uma porta TCP de 1 a 65535. O painel lista as portas TCP que aceitaram conexão, os serviços associados por convenção e a lista de portas testadas.

No piloto, **Personalizar painel** salva foto, capa, tema e cor escolhida no retângulo cromático na conta autenticada. Nos detalhes de um equipamento, o técnico pode pausar e retomar as sondagens automáticas e arquivar aparelhos sem resposta. **Fechar diagnóstico**, **Atualizar** e os atalhos do menu limpam o relatório em exibição.

A seção **Portas externas** requer um verificador HTTPS executado em outra rede. Configure `MONITOR_EXTERNAL_PORT_WANS` como um objeto JSON com nomes e IPv4 públicos confirmados das WANs, `MONITOR_EXTERNAL_PORT_URL` com o endpoint e `MONITOR_EXTERNAL_PORT_TOKEN` com a credencial. O endpoint recebe POST com `ip_address` e `ports`, autentica por Bearer e devolve `results` como um objeto que associa cada número de porta a `open`, `refused` ou `no_response`. A porta interna e a externa podem ser diferentes.

Com a URL `https://portchecker.io/api/query`, o piloto usa a API pública do PortChecker.io sem token. O serviço recebe o IPv4 da WAN selecionada e as portas solicitadas. O resultado negativo da API é exibido como **Inacessível no teste externo**, pois também inclui destinos sem resposta. Se o IP de uma WAN cadastrada manualmente mudar, revise esse cadastro antes de sondar.

**Portas externas** também oferece a saída observada em **Saúde da internet**, com ASN e identificação de túnel quando disponíveis. Antes do teste, uma nova medição valida se o endereço observado continua disponível. WANs cadastradas manualmente aparecem como opções adicionais.

No piloto local, a descoberta roda na sub-rede da interface LAN detectada a cada dois minutos. Endereços com resposta ICMP ou evidência local entram no inventário para sondagem automática. A primeira observação de estado aparece no ciclo de monitoramento seguinte.

O piloto detecta a interface Ethernet ou Wi-Fi e deriva a sub-rede no início. Em redes mais amplas que /24, usa o bloco /24 do IPv4 local. Use `MONITOR_LAN_INTERFACE` para escolher a interface diante de mais de uma LAN. O MAC confirmado aparece junto ao equipamento e mantém o vínculo com seu nome quando o IP muda.

O teste interno de portas permite escolher TCP ou UDP. Em UDP, uma resposta confirma alcance, uma recusa é reportada separadamente e o silêncio é inconclusivo. O teste SNMP não envia credenciais. O PortChecker.io permanece disponível para TCP externo.

A seção **Saúde da internet** permite configurar dois destinos públicos adicionais por local. O [guia do piloto](docs/OPERACAO-PILOTO.md#qualidade-e-serviços-adicionais) contém os limites, a regra de alerta e o teste simulado.

O [guia do piloto](docs/OPERACAO-PILOTO.md#acesso-autenticado-pela-lan) descreve como acessar o painel pela rede local com HTTPS e credencial dedicada.

O menu **Tutorial** do painel reúne diagramas de conexão, instruções de acesso pela LAN e teste da porta do painel.

Use **Visão para TV** no menu para acompanhar os totais de dispositivos e os incidentes em aberto em uma tela grande.

O Telegram do piloto também pode avisar sobre perda parcial persistente por equipamento. Consulte a regra e os tempos no [guia de operação](docs/OPERACAO-PILOTO.md#perda-de-pacotes-por-equipamento).

O administrador do piloto pela LAN pode cadastrar colaboradores e redefinir senhas pelo menu **Colaboradores**. Veja o procedimento no [guia de operação](docs/OPERACAO-PILOTO.md#administrador-e-colaboradores).

No painel HTTPS da LAN é possível **Sair** e **Alterar senha**. O administrador também pode revogar, restaurar e resetar acessos de colaboradores.

No painel HTTPS da LAN, o administrador também pode abrir **Faturamento** para consultar a situação do piloto.

O [guia Mercado Pago em sandbox](docs/MERCADO-PAGO.md) registra a aplicação validada, a configuração local e as regras de faturamento.

A manutenção da base local de identificação da rede está no [guia de operação](docs/OPERACAO-PILOTO.md#atualização-da-base-local-de-asn).
