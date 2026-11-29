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
