# Guia de CI/CD, Infraestrutura Docker e Operação do Servidor

Este documento explica como funciona a automação de testes, entrega contínua (CI/CD) e operação do servidor Linux/WSL do **Phishio**. Ele serve tanto como visão arquitetural para novos desenvolvedores quanto como *runbook* operacional no dia a dia.

---

## 1. Visão Geral do Fluxo Automatizado

O repositório possui uma esteira completa configurada em [`.github/workflows/pipeline.yml`](../.github/workflows/pipeline.yml). Sempre que um código novo entra na branch `main` (ou quando o workflow é disparado manualmente via `workflow_dispatch`), duas etapas encadeadas garantem que **nenhuma alteração quebrada chegue à produção**:

```text
[1. Push na branch main (ou disparo manual)]
                     │
                     ▼
┌──────────────────────────────────────────────────────────┐
│ ETAPA 1 — GitHub Actions (Nuvem: ubuntu-latest)          │
│  • Instala dependências enxutas (requirements.runtime)   │
│  • Baixa recursos do NLTK (stopwords, punkt, punkt_tab)  │
│  • Executa os 57 testes com mock_mongo e dados sintéticos│
└────────────────────┬─────────────────────────────────────┘
                     │  Passou 100%?
                     ▼
┌──────────────────────────────────────────────────────────┐
│ ETAPA 2 — Deploy no Servidor Local (Self-Hosted Runner)  │
│  • Sincroniza ~/projetos/phishio com origin/main         │
│  • Valida presença do .env.prod                          │
│  • Constrói imagem da API antes de reiniciar (build)     │
│  • Atualiza contêineres (up -d --remove-orphans)         │
└────────────────────┬─────────────────────────────────────┘
                     │
                     ▼
┌──────────────────────────────────────────────────────────┐
│ ETAPA 3 — Healthcheck, Inspeção e Limpeza Condicional    │
│  • Aguarda http://localhost:8000/ responder online + DB  │
│  • Confirma estado "running" de API e MongoDB            │
│  • Se tudo OK: limpa imagens órfãs e cache de build      │
│  • Se falhar: coleta logs e aborta SEM limpar o cache    │
└──────────────────────────────────────────────────────────┘
```

---

## 2. Arquitetura de Ambientes Isolados (Dev vs. Prod)

O servidor executa dois ambientes completamente isolados na mesma máquina via Docker Compose — garantindo que testes em desenvolvimento nunca afetem os dados ou a disponibilidade da produção:

| Aspecto | Ambiente de Desenvolvimento (`Dev`) | Ambiente de Produção (`Prod`) |
| :--- | :--- | :--- |
| **Arquivo Compose** | [`docker-compose.dev.yml`](../docker-compose.dev.yml) | [`docker-compose.prod.yml`](../docker-compose.prod.yml) |
| **Contêiner da API** | `phishio-api-dev` (porta **`8001`**) | `phishio-api-prod` (porta **`8000`**) |
| **Contêiner MongoDB** | `phishio-mongo-dev` (porta **`27018`**) | `phishio-mongo-prod` (porta **`27017`**) |
| **Cache WiredTiger** | `0.5` GB | `1.0` GB |
| **Volume do Banco** | `mongo_data_dev` (*named volume*) | `mongo_data_prod` (*named volume*) |
| **Volume de Dados/Código** | `.:/app` (hot-reload) + `./data/dev:/app/data` | `./data/prod:/app/data` |
| **Variáveis de Ambiente** | `.env.dev` (fora do Git) | `.env.prod` (fora do Git) |
| **Ciclo de Vida** | Subida manual pelo dev (`up -d`) | **Gerenciado automaticamente pelo CI/CD** |

> **Importante:** `.env.dev`, `.env.prod` e `data/` estão listados no [`.gitignore`](../.gitignore) e no [`.dockerignore`](../.dockerignore). Eles permanecem preservados no disco do servidor durante qualquer atualização via Git.

---

## 3. Detalhamento das Etapas do Pipeline

### Etapa 1 — Testes e Validação (`testes-e-validacao`)
- Executa em máquina efêmera `ubuntu-latest` no GitHub, utilizando Python `3.12` com cache de `pip` vinculado a [`requirements.runtime.txt`](../requirements.runtime.txt).
- **Por que usar `requirements.runtime.txt` no CI?** Todos os 57 testes da suíte (`pytest tests/ -v`) dependem apenas das bibliotecas de execução da API (`fastapi`, `motor`, `nltk`, `geoip2`, `ijson`, etc.) mais os pacotes do `pytest`. Isso evita instalar bibliotecas pesadas usadas apenas em scripts offline de manutenção (`scikit-learn`, `pandas`, `matplotlib`, `locust`), acelerando o CI e validando exatamente o mesmo conjunto de dependências que vai para a imagem Docker.
- **Como os testes rodam sem MongoDB nem os 13 GB de `data/`?** O [`tests/conftest.py`](../tests/conftest.py) injeta automaticamente a fixture `mock_mongo` (`autouse=True`) e gera artefatos sintéticos mínimos (`document_map.json`, `norms.json`, `idf_warm.db`, `postings.bin`) em diretório temporário quando `data/` não existe.

### Etapa 2 — Deploy Automatizado (`deploy-producao-local`)
Executada apenas se `testes-e-validacao` concluir com sucesso (`needs: [testes-e-validacao]`), diretamente no servidor Linux/WSL marcado com `runs-on: self-hosted`:

1. **Sincronização limpa com o repositório:**
   ```bash
   cd ~/projetos/phishio
   git fetch origin main
   git checkout main
   git reset --hard origin/main
   ```
   Em vez de `git pull`, o pipeline usa `fetch` + `reset --hard` para evitar travamentos caso alguém tenha alterado alguma permissão ou arquivo rastreado localmente — **sem tocar** nos arquivos ignorados (`.env.prod` e `data/prod/`).
2. **Checagem de pré-requisito:** aborta imediatamente se `.env.prod` não existir em `~/projetos/phishio`.
3. **Estratégia *Build Before Up*:**
   ```bash
   docker compose -f docker-compose.prod.yml build api-prod
   docker compose -f docker-compose.prod.yml up -d --remove-orphans
   ```
   A imagem da API é construída **antes** de recriar o contêiner. Dessa forma, a versão anterior continua respondendo enquanto o build ocorre, e o contêiner `phishio-mongo-prod` não é reiniciado sem necessidade.

### Etapa 3 — Healthcheck Pós-Deploy, Inspeção e Limpeza Condicional
Logo após o `up -d`, o próprio pipeline valida se a aplicação subiu íntegra:

1. **Polling de Saúde HTTP (`http://localhost:8000/`):**
   - O `uvicorn` dentro do contêiner escuta em **HTTP** (não HTTPS).
   - Como o `SearchEngine` carrega normas e abre o índice SQLite/binário na inicialização, o script realiza até **20 tentativas a cada 2 segundos** (janela de até 40 segundos) esperando retorno JSON contendo `"status": "online"` e `"database_connected": true`.
2. **Inspeção dos Contêineres:**
   - Confirma via `docker inspect -f '{{.State.Status}}'` que tanto `phishio-api-prod` quanto `phishio-mongo-prod` estão no estado `running`.
3. **Diagnóstico *Fail-Fast*:**
   - Se o healthcheck falhar ou algum contêiner não estiver `running`, o workflow imprime `docker ps -a` e os últimos 50 logs de `phishio-api-prod` diretamente no log do GitHub Actions e encerra com código de erro `1` — **sem executar a limpeza de cache** (preservando o cache de build para investigação/correção rápida).
4. **Limpeza Condicional do Docker:**
   - Somente após confirmar API saudável e contêineres ativos, executa:
     ```bash
     docker image prune -f
     docker builder prune -f
     docker images
     ```
   - Isso remove imagens antigas órfãs (*dangling*) e caches obsoletos de build, evitando que o disco do servidor cresça indefinidamente após múltiplos deploys.

---

## 4. Decisões Arquiteturais e Insights Técnicos

### 4.1. Por que *Self-Hosted Runner* (Modelo *Outbound-Only*)?
- Em vez de expor portas SSH/HTTP no roteador ou armazenar chaves privadas nas *Secrets* do GitHub para um servidor externo invadir a rede local, o **GitHub Actions Runner** roda dentro do servidor Linux/WSL estabelecendo apenas conexões de saída (HTTPS na porta `443`) com o GitHub.
- Resultado: **zero portas de entrada abertas** na rede local e **zero secrets de infraestrutura** armazenadas no repositório.

### 4.2. Por que a Imagem Docker é Enxuta (`~2 KB` de contexto)?
- Anteriormente, o `Dockerfile` executava `COPY . .` sem ignorar `data/`, fazendo o Docker empacotar **13,92 GB** a cada build (~6 minutos).
- Hoje, o [`.dockerignore`](../.dockerignore) bloqueia `data/`, `.env*`, `Documentação/`, `.venv/`, `tests/` e `maintenance/`, enquanto o [`Dockerfile`](../Dockerfile) copia **apenas `runtime/`** e instala [`requirements.runtime.txt`](../requirements.runtime.txt) (que inclui `tzdata` para garantir `ZoneInfo("America/Sao_Paulo")` na imagem minimalista `python:3.10-slim`).
- Os artefatos pesados de busca e GeoIP são montados em tempo de execução via volume (`./data/prod:/app/data`), reduzindo o contexto de build para **~2 KB** e impedindo qualquer vazamento de credenciais (`.env.*`) para dentro da imagem.

### 4.3. Por que *Named Volumes* no MongoDB em vez de *Bind Mounts*?
- Em ambientes WSL2 no Windows, montar pastas do NTFS (`/mnt/d/...`) dentro do contêiner do MongoDB 7.0 provoca falhas no motor de armazenamento **WiredTiger** (`Exit Code 14`), pois a ponte 9P/DrvFS não suporta plenamente primitivas POSIX (`flock`, `mmap`, `direct I/O`).
- O uso de *named volumes* (`mongo_data_dev` e `mongo_data_prod`) mantém os arquivos do banco na partição `ext4` nativa gerenciada pelo Docker Engine, garantindo integridade e performance nativa.

---

## 5. Checklist de Onboarding (Configuração Inicial de um Novo Servidor)

Caso precise configurar o servidor em uma nova máquina Linux ou reinstalar o WSL2:

1. **Docker sem `sudo` para o usuário do runner:**
   ```bash
   sudo usermod -aG docker $USER
   # No WSL2, reinicie a instância via PowerShell do Windows (wsl --shutdown)
   # para que o grupo também seja aplicado aos serviços do systemd.
   docker ps
   ```
2. **Repositório clonado em `~/projetos/phishio`:**
   - Confirmar que `git fetch origin main` funciona sem pedir credenciais interativas (repositório público via HTTPS ou chave SSH/credential store configurada).
3. **Arquivos locais obrigatórios fora do Git:**
   - Criar `~/projetos/phishio/.env.prod` contendo `MONGO_URI=mongodb://mongo-prod:27017/phishio_prod` (e demais variáveis de produção).
   - Popular `~/projetos/phishio/data/prod/` com os artefatos de busca e GeoIP (`document_map.json`, `norms.json`, `idf_warm.db`, `postings.bin`, `GeoLite2-City.mmdb`).
4. **GitHub Actions Self-Hosted Runner instalado como serviço (`systemd`):**
   - Seguir **Settings → Actions → Runners → New self-hosted runner** no GitHub, instalar dependências (`sudo ./bin/installdependencies.sh` ou `libicu-dev`), registrar com `./config.sh`, instalar e iniciar o serviço:
     ```bash
     sudo ./svc.sh install
     sudo ./svc.sh start
     sudo ./svc.sh status   # deve exibir active (running)
     ```

---

## 6. Runbook de Troubleshooting Rápido

| Sintoma no Pipeline / Servidor | Causa Provável | Como Resolver |
| :--- | :--- | :--- |
| Job `deploy-producao-local` fica em *Queued* indefinidamente | Serviço do runner parado ou WSL desligado | No WSL: `cd ~/actions-runner && sudo ./svc.sh status` e `sudo ./svc.sh start`. |
| `permission denied while trying to connect to docker.sock` | Usuário do serviço `systemd` não está ativo no grupo `docker` | Rodar `sudo usermod -aG docker lucas`, reiniciar o WSL (`wsl --shutdown`) e reiniciar o serviço do runner. |
| `[ERRO] .env.prod não encontrado em ~/projetos/phishio` | Arquivo `.env.prod` não foi criado no diretório oficial do servidor | Criar `~/projetos/phishio/.env.prod` com as variáveis de produção (especialmente `MONGO_URI`). |
| Timeout no healthcheck (`http://localhost:8000/`) | Falta algum artefato em `data/prod/` impedindo `SearchEngine()` de iniciar, ou porta `8000` ocupada | Verificar os últimos 50 logs impressos pelo próprio pipeline ou rodar `docker logs phishio-api-prod` no servidor. |
| Falha no `git fetch origin main` durante o deploy | Repositório privado sem credencial salva no usuário do runner | Configurar chave SSH ou Git Credential Store em `~/projetos/phishio` para o usuário do runner. |
