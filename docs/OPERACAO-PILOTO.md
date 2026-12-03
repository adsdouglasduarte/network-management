# Operação do piloto local

Este guia descreve o comportamento do piloto no notebook em 02/12/2026. O painel responde em `http://127.0.0.1:5173/`. O serviço systemd de usuário `monitor-piloto-local.service` supervisiona o PostgreSQL local, a API, o agente, a descoberta e o Vite. A GUI usa a API local em 8001. O agente envia dados por HTTPS em 8443. O emissor do Telegram é iniciado separadamente.

## Tempos e renovação

| Operação | Configuração do piloto | Como interpretar |
|---|---|---|
| Monitoramento automático de dispositivos | Ciclos de 60 s, uma tentativa ICMP por dispositivo e espera de resposta de até 2 s por tentativa | Os aparelhos são sondados em sequência. Se um ciclo ultrapassar 60 s, o próximo começa ao terminar o anterior. |
| Queda e recuperação | Uma falha para marcar sem resposta e uma resposta para marcar disponível | A transição é criada na primeira sondagem correspondente. Quedas mais curtas que o intervalo podem passar entre sondagens. |
| Descoberta da LAN | Imediata ao iniciar e a cada 120 s enquanto o serviço roda. Até 10 sondagens ICMP por segundo, 12 trabalhadores e 1 s de espera de resposta por endereço | Um bloco /24 leva cerca de 25 s só para iniciar todas as tentativas. Novos registros entram no ciclo de monitoramento seguinte, conforme a duração do ciclo em andamento. |
| Heartbeat do agente | A cada 60 s, com timeout de socket de 2 s | Após 180 s sem heartbeat, o PostgreSQL apresenta o estado do dispositivo como desconhecido. |
| Envio da fila | Espera de 1 s com a fila vazia e envio contínuo enquanto houver lotes. Timeout de socket de 2 s | Erros recuperáveis usam espera aleatória entre metade e o total do atraso, que dobra de 1 s até 60 s. |
| Atualização da lista e histórico | A cada 5 s, com limite de 8 s por atualização no navegador | **Atualizar** executa a leitura também sob demanda e limpa o relatório de diagnóstico geral ou individual. |
| Saúde da internet | Amostra sob demanda ao abrir a capa, cache de 60 s após a coleta e nova consulta da GUI 60 s após a anterior | A verificação externa de portas força nova medição antes do envio do teste. |
| Sessão do dashboard | Nova credencial no início e a cada 12 h, com validade de 24 h por credencial | O serviço publica a credencial em arquivo por substituição atômica. O Vite relê o arquivo a cada requisição encaminhada. |
| Certificado HTTPS local | 45 dias de validade na geração inicial | O inicializador cria o certificado quando o arquivo está ausente. A renovação periódica ainda não é automática. |
| Arquivamento automático | Ainda não configurado | Os 30 dias propostos para visitantes aguardam histórico confiável de última presença e uma regra aprovada. Hoje o arquivamento é manual e reversível. |
| Retenção de eventos | A ferramenta administrativa PostgreSQL usa 90 dias por padrão e, com `--loop`, executa a cada hora | Esse processo é separado do piloto e trata eventos antigos, preservando referências para reconstruir o histórico. O serviço do piloto não o inicia. |

Os parâmetros gerais da CLI são configuráveis. O padrão fora do piloto é três falhas e duas respostas para mudar o estado, sincronização a cada 60 s quando ociosa e redescoberta opcional a cada 900 s quando habilitada pela CLI. Esses padrões não substituem a configuração do piloto descrita acima.

## Descoberta, identidade e controle de dispositivos

- Ao iniciar, o piloto escolhe uma interface Ethernet ou Wi-Fi ativa com IPv4, priorizando a rota padrão em interface elegível. Túneis ficam fora dessa seleção. `MONITOR_LAN_INTERFACE` permite indicar a interface quando houver várias LANs. Se mudar de LAN, reinicie o piloto para recalcular o escopo.
- A sub-rede é calculada do IPv4 e da máscara da interface. Para uma rede maior que /24, a descoberta cobre o bloco /24 que contém o IPv4 do agente. A interface precisa estar conectada diretamente a esse escopo.
- A descoberta combina ICMP, dados da interface local e vizinhança do kernel. O inventário aceita resposta ICMP, evidência da interface local ou MAC confirmado. Dados antigos do cache, sozinhos, não cadastram um novo dispositivo.
- O cadastro cria um UUID por dispositivo. Com MAC confirmado e sem ambiguidade, uma mudança de IP preserva o UUID, o nome escolhido pelo usuário e o histórico. Se outro MAC ocupar o IP anterior, o registro antigo fica em conflito até ser reencontrado. O novo MAC recebe um registro separado. Cadastros antigos sem MAC recebem o primeiro vínculo confirmado no IP atual. MACs aleatórios ou alterados podem aparecer como outro dispositivo.
- O nome, o IP e o MAC confirmado aparecem na lista. O nome pode ser editado com sessão de técnico ou proprietário. A renovação do lease DHCP é feita pelo roteador ou servidor DHCP. O agente observa o endereço na descoberta e verifica a identidade de vizinhança durante as sondagens dos MACs conhecidos.
- **Pausar monitoramento** interrompe as próximas sondagens automáticas. **Arquivar equipamento** fica disponível para aparelhos sem resposta, oculta o registro da lista principal e mantém o histórico. Use **Mostrar arquivados** e **Restaurar equipamento** para voltar a monitorá-lo. Alertas já enfileirados seguem as regras de entrega.
- Para um futuro arquivamento por 30 dias, a referência será a última presença confirmada. A última tentativa de sondagem muda mesmo com o dispositivo ausente, portanto não mede esse prazo.

## Alertas e entrega no Telegram

1. O agente grava a mudança de estado em SQLite. O sincronizador envia lotes com IDs persistentes. O PostgreSQL confirma o recebimento de forma idempotente.
2. O servidor considera alertas de queda e recuperação com heartbeat e observação de menos de 180 s. Um alerta de queda ativo evita repetição durante o mesmo incidente. A recuperação enviada pelo Telegram exige que a queda relacionada tenha sido entregue. O silêncio, quando configurado, pode durar de 1 minuto a 7 dias. O valor 0 encerra o silêncio.
3. O emissor PostgreSQL consulta a fila a cada 5 s sem trabalho e espera 1 s após processar um resultado. O envio HTTPS tem timeout de 10 s. Falha ao conectar aguarda 15 s antes de tentar novamente. Em HTTP 429, o emissor respeita `retry_after` válido entre 1 e 86.400 s, com 60 s de fallback. Alertas fora da janela de 180 s deixam de ser elegíveis, mesmo com uma retentativa programada.
4. Uma entrega em andamento há pelo menos 60 s sem confirmação é marcada como incerta. Respostas ambíguas também podem gerar esse estado. Entregas incertas não são reenviadas automaticamente para evitar duplicação. Erros 4xx definitivos, como 403, encerram o emissor para revisão do destino.
5. A latência percebida começa na primeira sondagem que observa a mudança, seguida de sincronização, fila e envio. Queda de Wi-Fi ou retomada podem ocorrer a qualquer momento entre dois ciclos. Por isso, esses intervalos não equivalem a um prazo máximo de entrega.

Para ativar no piloto, rode na raiz do projeto:

```sh
PYTHONPATH=. .venv/bin/python .env.pilot/start-telegram.py
```

Cole o token no prompt oculto, informe o ID do chat privado autorizado e confirme com `SIM`. O emissor fica no terminal e precisa ser iniciado novamente depois que o processo for encerrado. Verifique o campo `status` na saída para confirmar o envio.

As mensagens incluem nome, IPv4 e MAC do inventário e hora da observação em `America/Sao_Paulo`. A primeira descoberta com MAC confirmado gera um aviso próprio. Trocas de IP de MACs conhecidos não disparam esse aviso. Valem o vínculo do chat, o silêncio e a janela de 180 s da fila. O emissor precisa estar ativo para processar o aviso dentro dessa janela.


## Diagnóstico e qualidade da conexão

- Diagnóstico geral cobre o gateway e até seis dispositivos elegíveis. Diagnóstico individual exibe o aparelho selecionado. Cada ping de diagnóstico envia 20 pacotes com intervalo de 200 ms, espera de resposta de 1 s e limite de 10 s para o comando. O relatório inclui perda, RTT mínimo, médio e máximo e jitter calculado pela diferença média entre RTTs consecutivos.
- Perda acima de zero, latência média de pelo menos 100 ms ou jitter de pelo menos 30 ms são destacados. MTR usa três ciclos, com até oito saltos na LAN e 24 para destino público. O comando tem limite de 10 s na LAN e 30 s para destino público. Traceroute usa um teste por salto, espera de 1 s por salto e limite de 12 s na LAN ou 30 s para destino público. Saltos intermediários silenciosos ou com perda podem filtrar ICMP mesmo quando o destino responde.
- O validador aceita URL HTTP/HTTPS pública ou IPv4 público direto. URL testa DNS IPv4, TCP na porta 80 ou 443, TLS para HTTPS e primeira resposta HTTP com HEAD. Redirecionamentos são reportados na primeira resposta. IP direto usa TCP 443 e sondagens de rota. DNS, TCP, TLS e HTTP têm limites próprios de 4 s. O endereço que aceitou TCP pode diferir do primeiro IPv4 usado nas sondagens de rota.
- **Saúde da internet** mede Google e Cloudflare, registra a rota por destino e consulta o IPinfo via HTTPS para exibir IPv4, ASN e organização observados. Uma rota por túnel, como `tun0`, mostra a saída usada naquele caminho. Cartões de outras WANs cadastradas ficam sem medição individual até haver telemetria do gateway ou sondagens por link. A faixa de CGNAT, quando conhecida na WAN do roteador, é uma evidência distinta do IPv4 observado por fora.
- O diagnóstico geral também mostra rotas IPv4 padrão, sinais de VPN ou túnel e Wi-Fi ativo e em cache. O relatório JSON pode ser baixado antes de fechar. **Fechar diagnóstico**, **Atualizar** e a navegação limpam o diagnóstico geral ou individual. A atualização periódica preserva a leitura do relatório em aberto.

## Portas da rede

### Teste interno

1. Abra **Portas da rede** e escolha até quatro equipamentos pelo IP e nome. A API exige que pertençam ao inventário do site, tenham IP na sub-rede habilitada e tenham rota local pela interface indicada.
2. Escolha **TCP** ou **UDP**. Digite uma porta entre **1 e 65535** ou deixe o campo em branco para testar o conjunto padrão do protocolo.
3. Clique em **Verificar portas**. O relatório lista os resultados por dispositivo e as portas verificadas. O agente executa até seis sondagens em paralelo. O teste interno não envia os destinos a um serviço externo.

| Protocolo | Portas padrão | Tempo e resultado |
|---|---|---|
| TCP | 22 SSH, 23 Telnet, 53 DNS, 80 HTTP, 139 NetBIOS, 443 HTTPS, 445 SMB, 1433 SQL Server, 3306 MySQL, 3389 RDP, 5432 PostgreSQL, 5555 ADB, 8000 e 8080 HTTP alternativo, 8443 HTTPS alternativo, 9100 impressão | Timeout de 0,75 s por tentativa. Uma conexão aceita confirma acesso TCP a partir do agente. Os nomes são sugestões baseadas na porta. |
| UDP | 53 DNS, 123 NTP, 161 SNMP, 1900 SSDP (UPnP), 5353 mDNS | Timeout de 1,5 s para resposta. Indica **Respondeu**, **Porta recusada**, **Sem resposta — inconclusivo** ou **Erro na sondagem**. |

UDP envia a consulta diretamente ao alvo selecionado. O agente usa mensagens próprias para DNS, NTP, SSDP e mDNS. Para SNMP e portas sem mensagem específica, envia um datagrama vazio. Um serviço que exige credenciais, formato próprio ou consulta multicast pode ficar silencioso.

### Teste externo

1. Ainda em **Portas da rede**, abra **Portas externas**. O seletor exibe o IPv4 e o ASN medidos em **Saúde da internet**, com indicação de túnel quando detectado. WANs cadastradas manualmente aparecem como opções adicionais. Com uma opção, ela é pré-selecionada.
2. Informe a porta TCP **externa** ou deixe em branco para usar as 16 portas TCP padrão da tabela. A porta externa pode ser diferente da interna quando há redirecionamento.
3. Ao clicar em **Testar externamente**, o servidor mede novamente a saída e valida a seleção contra a medição atual ou as WANs cadastradas. Se o IP observado mudou, a lista é atualizada e o usuário precisa confirmar o novo destino.
4. O piloto usa POST HTTPS para `https://portchecker.io/api/query`, envia apenas o IPv4 público selecionado e as portas TCP solicitadas e espera até 12 s no socket da consulta. O PortChecker.io faz a sondagem de fora da LAN. O serviço retorna se conseguiu conectar e agrupa as falhas. O painel mostra **Aberta** ou **Inacessível no teste externo** para esse provedor.
5. Ao usar VPN, escolha o IP cuja entrada realmente recebe o encaminhamento. Em multi-WAN, valide cada endereço da WAN correspondente. Um teste negativo pode refletir firewall, encaminhamento, NAT a montante ou serviço indisponível. O PortChecker.io cobre TCP externo.

O piloto também aceita um verificador HTTPS próprio. Configure `MONITOR_EXTERNAL_PORT_URL` e `MONITOR_EXTERNAL_PORT_TOKEN`. Para WANs conhecidas, `MONITOR_EXTERNAL_PORT_WANS` recebe nomes e IPv4 públicos em um objeto JSON. O formato da integração está no [README](../README.md#validador-de-url-no-piloto-local).

## Personalização

**Personalizar painel** guarda foto, capa, tema padrão ou escuro e cor na conta autenticada do piloto. Use JPEG, PNG ou WebP de até 8 MB. Para a foto, o recomendado é 300 × 300 px ou maior, em formato quadrado. Para a capa, recomenda-se 1200 × 400 px. O retângulo cromático e a amostra permitem escolher a cor, aplicada ao clicar em **Salvar perfil**.

## Acompanhamento local

```sh
systemctl --user status monitor-piloto-local.service
journalctl --user -u monitor-piloto-local.service -n 50 --no-pager
python3 scripts/pilot-report.py --since 2026-12-01T00:38:06-03:00
```

O monitoramento e a descoberta dependem de o notebook estar ligado e de o serviço estar em execução. A revisão do piloto de 30 dias está prevista para 31/12/2026. O arquivamento automático de visitantes é uma pendência independente da duração do piloto.

## Aviso de retorno da internet

O piloto coleta a cada 30 s com o painel aberto ou fechado. A coleta testa o gateway IPv4 na interface LAN e reaproveita os testes públicos de Google e Cloudflare. O aviso exige uma leitura disponível seguida de duas leituras sem resposta externa com gateway acessível. A primeira leitura sem resposta define o início observado. A primeira conexão TCP ou resposta HTTP após a falha define o retorno observado. A mensagem é enviada ao voltar a conectividade e inclui início, retorno, duração aproximada e gateway.

Gateway sem resposta, resultado externo incerto, troca de gateway, intervalo maior que 60 s entre amostras ou reinício interrompem a sequência. O gateway precisa constar no inventário local para associar o aviso à fila do piloto. A duração é medida pelas amostras e os destinos verificam o caminho de saída efetivamente usado pelo agente. Telemetria individual da WAN continua necessária para atribuir a ocorrência a um link específico. Para validar no piloto, mantenha o agente e a LAN ativos e desligue somente a WAN por 90 s depois de confirmar acesso à internet.

## Qualidade e serviços adicionais

Em **Saúde da internet**, use **Editar serviços monitorados** para cadastrar até dois destinos públicos por local. Cada entrada tem nome e URL HTTP/HTTPS em porta padrão ou IPv4 público. URLs são verificadas via HTTP e ICMP quando há rota, e IPs isolados via ICMP. O servidor revalida os IPv4 resolvidos em cada consulta. Google e Cloudflare continuam como referências para o estado geral e o aviso de retorno.

O agente faz uma leitura a cada 30 s, com 20 pacotes por destino. Em duas amostras seguidas do mesmo destino com latência média de pelo menos 100 ms ou perda de pelo menos 10%, o Telegram mostra a média, a perda e a contagem de respostas. A regra exige alguma resposta ICMP e acesso externo observado. Uma amostra normal libera novo aviso para aquele destino. A falta total de ICMP pode indicar bloqueio do protocolo e não gera por si só um aviso de qualidade.

Para simular a regra com 185 ms e 15% de perda sem alterar a conexão ou enviar ao Telegram, execute `.venv/bin/python -m unittest discover -s tests -p test_pilot_internet.py -v`.

## Acesso autenticado pela LAN

O piloto pode publicar o build do painel em HTTPS no IPv4 da interface local, na porta 5173. A escuta de desenvolvimento permanece em `http://127.0.0.1:5173/`. O servidor HTTPS aceita origens IPv4 da sub-rede selecionada e usa login individual. A conta administrativa inicial é `douglas`.

A opção local é ativada pelo arquivo `.env.pilot/lan-enabled`. O primeiro início cria a senha em `.env.pilot/lan-password`, com acesso restrito ao usuário do serviço. No notebook, execute `cat .env.pilot/lan-password` na pasta do projeto para consultá-la. O certificado em `.env.pilot/lan-<IPv4>.crt` é público. A chave `.key` é privada. Confira o certificado no cliente pelo arquivo confiável transferido do notebook. Para ver a impressão digital, use `openssl x509 -in .env.pilot/lan-<IPv4>.crt -noout -fingerprint -sha256`. O certificado é autoassinado e o navegador pode pedir confirmação ou exigir importação, dependendo do aparelho.

Para atualizar o frontend LAN antes de reiniciar, execute `VITE_MONITOR_PROFILE=1 VITE_MONITOR_DIAGNOSTICS=1 VITE_MONITOR_INVENTORY_WRITE=1 VITE_MONITOR_REFRESH_SECONDS=5 npm --prefix frontend run build`. Para desativar o acesso pela LAN, remova o marcador `.env.pilot/lan-enabled` e reinicie o serviço de usuário `monitor-piloto-local.service`.

Para escolher sua própria senha, execute `.venv/bin/python -m backend.pilot_web --set-password` na pasta do projeto. Digite e confirme uma senha de pelo menos oito caracteres. Reinicie o serviço de usuário para aplicar a troca.

Abra **Tutorial** no menu do painel para consultar os diagramas de instalação, a recomendação de operação contínua e o teste de TCP 5173 em Windows, Linux e macOS.

Em uma TV com acesso ao painel pela LAN, autentique-se e abra **Visão para TV**. A tela exibe a hora da última atualização, o resumo de dispositivos e os incidentes em aberto. Use **Voltar ao painel** para retomar a navegação operacional.

## Perda de pacotes por equipamento

A cada ciclo de disponibilidade de aproximadamente 60 s, o agente faz uma amostra adicional de cinco pings para cada equipamento local ativo que respondeu à sondagem principal. A coleta respeita a sub-rede e a validação de identidade do monitoramento. O intervalo aumenta se o ciclo exceder 60 s.

Duas amostras parciais consecutivas, separadas por até 105 s, geram um aviso no Telegram com nome, IP, MAC, horário de Brasília, percentual e contagem da última amostra. Uma amostra com cinco respostas libera novo aviso. Ausência de respostas na amostra adicional não comprova perda parcial. A sondagem principal continua determinando queda e recuperação. O envio exige heartbeat recente e respeita o silêncio do equipamento.

## Administrador e colaboradores

Abra o painel HTTPS pela LAN e entre com seu usuário e sua senha. Todos os usuários podem clicar em **Alterar senha** e definir de 8 a 128 caracteres. Use **Sair** para encerrar a sessão. Uma troca de senha exige novo login.

Em **Colaboradores**, o administrador pode criar contas, revogar ou restaurar acesso e resetar senhas. O reset coloca a senha temporária `12345678` e encerra as sessões anteriores. No próximo login, o colaborador precisa substituir essa senha antes de abrir o painel. Resetar a senha de um colaborador revogado preserva a revogação até o administrador restaurar o acesso. A tela de login e a gestão de contas ficam no endereço HTTPS da LAN. A escuta de desenvolvimento no loopback continua local.

O menu **Faturamento** é exclusivo do administrador e mostra a situação inicial de cobrança e plano.


O gateway da LAN e o instalador de serviço deste guia descrevem o ambiente de testes atual. Veja o [plano de produção](PRODUCAO.md) para o portal público, a migração para VPS, o checkout e a distribuição de instaladores.

Quando o IPinfo não devolve um IPv4 público, o painel tenta medir pela Cloudflare e mostra a fonte da leitura. A Cloudflare fornece o endereço, enquanto ASN e operadora ficam sem medição até o IPinfo responder com esses dados.

## Atualização da base local de ASN

A API central usa a base DB-IP ASN Lite para complementar a medição quando o provedor de IPv4 não fornece ASN e organização. No piloto, o caminho padrão é `.env.pilot/dbip-asn-lite.mmdb`. Em outro servidor, defina `MONITOR_DBIP_ASN_MMDB` no ambiente da API e use o mesmo caminho no atualizador. A API relê o arquivo nas novas medições, respeitando o cache de 60 s.

Na raiz do projeto, com as dependências PostgreSQL instaladas no ambiente virtual, execute mensalmente:

```sh
.venv/bin/python -m backend.update_asn_database
```

Use `--month YYYY-MM` para selecionar uma edição específica. O comando valida o download e substitui o arquivo atomicamente. Uma falha preserva a versão anterior. O painel mostra o fornecedor do IPv4 e o do ASN separadamente. Sem identificação, o endereço e a conectividade continuam visíveis. [DB-IP ASN Lite e licença CC BY 4.0](https://db-ip.com/db/download/ip-to-asn-lite)
