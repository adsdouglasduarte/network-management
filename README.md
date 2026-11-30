# Monitoramento de redes para pequenas empresas

Projeto independente para ajudar pequenos negócios sem TI dedicado a identificar equipamentos afetados, entender os sintomas observados e abrir chamados com evidências. O nome comercial está em aberto.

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

## Documentação

- [Arquitetura, contratos e ameaças](docs/ARCHITECTURE.md)
- [Decisões e versões](docs/DECISIONS.md)
- [Situação, pendências e roteiro de entrevistas](docs/STATUS.md)
