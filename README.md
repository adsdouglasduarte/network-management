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

Quando o diretório estiver gravável para o Git, rode `git rev-parse --show-toplevel` para verificar se ele já pertence a um repositório. Se o comando indicar ausência de repositório e o caminho `.git` estiver disponível para inicialização, use:

```sh
git init
git add -- AGENTS.md README.md .gitignore docs/ARCHITECTURE.md docs/DECISIONS.md docs/STATUS.md
git diff --cached --check
git diff --cached --stat
git commit -m "Documenta preparação do protótipo"
```

O projeto está na preparação. A implementação do agente e os testes funcionais começam após a aprovação da Fase 1.

## Documentação

- [Arquitetura, contratos e ameaças](docs/ARCHITECTURE.md)
- [Decisões e versões](docs/DECISIONS.md)
- [Situação, pendências e roteiro de entrevistas](docs/STATUS.md)
