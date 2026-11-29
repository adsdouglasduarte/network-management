# Situação do projeto

## Fase 0

- Ambiente verificado em Linux Mint 22.3, x86-64, com 8 CPUs lógicas, 7,5 GiB de RAM e 9,6 GiB livres em disco na inspeção de 29/11/2026. A partição estava com 96% de ocupação.
- Python, SQLite e `unittest` disponíveis. A consulta SQLite em memória retornou `1`. `pytest` estava ausente e nenhuma instalação foi necessária.
- Documentação do ambiente, contratos propostos, ameaças e decisões registrada. Nenhum serviço contratado.
- Repositório e primeiro commit pendentes. A sessão expõe `.git` como montagem vazia e somente leitura. O README registra o procedimento para um ambiente com acesso de escrita.
- Entrevistas realizadas nesta fase: 0 de 5. Pesquisa de concorrentes pendente antes de posicionar o produto.

## Roteiro de validação comercial

Recrutar pelo menos cinco potenciais clientes independentes, entre pequenos estabelecimentos ou prestadores de suporte, sem usar contatos ou dados da empregadora sem autorização expressa. Registrar perfil, evidências e objeções de forma resumida e sem dados técnicos identificáveis.

1. Conte sobre a última vez em que um equipamento de rede atrapalhou seu trabalho. O que parou e quem percebeu?
2. Quanto tempo levou para descobrir o que aconteceu, chamar ajuda e voltar a operar? Quantas vezes aconteceu nos últimos três meses?
3. Que vendas, atendimentos ou horas de trabalho foram afetados? Qual foi o custo aproximado, se souber?
4. Como você detecta e resolve isso hoje? Quem recebe o chamado e que informações costuma pedir?
5. Depois de entender o processo atual, apresentar a hipótese de R$ 49,90 por mês por estabelecimento com até 50 dispositivos. Quem decidiria a compra? O que teria de acontecer em um piloto para justificar esse gasto?

Registrar separadamente o relato de incidentes, as estimativas de impacto e a disposição declarada a pagar. Comparar Zabbix, PRTG, Checkmk, Uptime Kuma e ferramentas MSP quanto a licença, preço, limites e esforço de operação antes de posicionar o produto.

## Próximo incremento

Após autorização da Fase 1, implementar cadastro manual, consulta e transições simuladas em SQLite. Validar com três dispositivos fictícios, limiares configuráveis e reabertura do banco. O comando de teste previsto é `python3 -m unittest discover -s tests -v`.
