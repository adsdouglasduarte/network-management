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
