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

## Sincronizar mudanças de estado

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

Enquanto a API estiver fora do ar, as mudanças ficam no SQLite. Sem `--once`, o emissor tenta de novo após erros transitórios, com espera crescente e variação aleatória. Um erro permanente, como dispositivo sem vínculo ou token revogado, encerra o emissor e mantém a fila. Quando a fila atinge 10.000 eventos, uma nova transição é interrompida com erro e o estado anterior é preservado. Nesse caso, sincronize a fila antes de reiniciar a coleta.

## Documentação

- [Arquitetura, contratos e ameaças](docs/ARCHITECTURE.md)
- [Decisões e versões](docs/DECISIONS.md)
- [Situação, pendências e roteiro de entrevistas](docs/STATUS.md)
