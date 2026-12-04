# Guia de CI/CD, Infraestrutura Docker e Operação do Servidor

Este documento explica como funciona a automação de testes, entrega contínua (CI/CD) e operação do servidor Linux/WSL do **Phishio**. Ele serve tanto como visão arquitetural para novos desenvolvedores quanto como *runbook* operacional no dia a dia.

---

## 1. Visão Geral do Fluxo Automatizado

O repositório possui uma esteira completa configurada em [`.github/workflows/pipeline.yml`](../.github/workflows/pipeline.yml). Sempre que um código novo entra na branch `main` (exceto pushes exclusivos de documentação via `paths-ignore`) ou quando o workflow é disparado manualmente via `workflow_dispatch`, duas camadas de verificação garantem que **nenhuma alteração quebrada chegue à produção — e que edições de documentação, testes ou extensão não recriem o contêiner da API sem necessidade**:

```text
[1. Push na branch main (ou disparo manual)]
                     │  (ignorado se tocar apenas *.md / docs/** / LICENSE)
                     ▼
┌──────────────────────────────────────────────────────────┐
│ ETAPA 1 — GitHub Actions (Nuvem: ubuntu-latest)          │
│  • Detecta se houve mudança em runtime/Docker (needs_deploy)│
│  • Instala dependências enxutas (requirements.runtime)   │
│  • Baixa recursos do NLTK (stopwords, punkt, punkt_tab)  │
│  • Executa suíte pytest (mock_mongo) + testes Node.js    │
└────────────────────┬─────────────────────────────────────┘
                     │  Passou 100% E needs_deploy == true (ou manual)?
                     ▼
┌──────────────────────────────────────────────────────────┐
│ ETAPA 2 — Deploy no Servidor Local (Self-Hosted Runner)  │
│  • Sincroniza $DEPLOY_DIR com origin/main                │
│  • Injeta GitHub Secrets em .env.prod (chmod 600) e      │
│    gera extension/config.local.js (quando configurado)   │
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
| **Contêiner da API** | `phishio-api-dev` (`127.0.0.1:8001`) | `phishio-api-prod` (`127.0.0.1:8000`) |
| **Contêiner MongoDB** | `phishio-mongo-dev` (`127.0.0.1:27018`) | `phishio-mongo-prod` (`127.0.0.1:27017`) |
| **Cache WiredTiger** | `0.5` GB | `1.0` GB |
| **Volume do Banco** | `mongo_data_dev` (*named volume*) | `mongo_data_prod` (*named volume*) |
| **Volume de Dados/Código** | `.:/app` (hot-reload) + `./data/dev:/app/data` | `./data/prod:/app/data` |
| **Variáveis de Ambiente** | `.env.dev` (fora do Git) | `.env.prod` (fora do Git) |
| **Ciclo de Vida** | Subida manual pelo dev (`up -d`) | **Gerenciado automaticamente pelo CI/CD** |

> **Importante:** `.env.dev`, `.env.prod` e `data/` estão listados no [`.gitignore`](../.gitignore) e no [`.dockerignore`](../.dockerignore). Eles permanecem preservados no disco do servidor durante qualquer atualização via Git.

---

## 3. Detalhamento das Etapas do Pipeline

### Etapa 1 — Testes e Validação (`testes-e-validacao`)
- **Filtro automático de documentação (`paths-ignore`):** alterações que tocam exclusivamente `**.md`, `docs/**` ou `LICENSE` não disparam o workflow em eventos `push`.
- **Detecção inteligente de impacto (`detect-changes` → `needs_deploy`):** com `fetch-depth: 0`, compara `github.event.before..github.sha`. Somente quando há alteração em arquivos de runtime/infraestrutura (`runtime/`, `Dockerfile`, `.dockerignore`, `requirements.runtime.txt`, `docker-compose.prod.yml`, `.github/workflows/pipeline.yml` ou `scripts/generate_extension_config.py`) o output `needs_deploy` recebe `true`. Mudanças restritas a testes (`tests/`), extensão (`extension/`) ou docs passam pelos testes no GitHub, mas **pulam** o rebuild/recriação do contêiner.
- Executa em máquina efêmera `ubuntu-latest` no GitHub, utilizando Python `3.12` com cache de `pip` vinculado a [`requirements.runtime.txt`](../requirements.runtime.txt), além da suíte da extensão em Node.js (`node --test tests/test_extension.mjs`).
- A suíte Python exige cobertura mínima de **75%** (`pytest tests/ -v --cov-fail-under=75`) via `pytest-cov` já configurado em [`pytest.ini`](../pytest.ini), impedindo regressões não testadas.
- **Por que usar `requirements.runtime.txt` no CI?** Toda a suíte Python (`pytest tests/ -v`) depende apenas das bibliotecas de execução da API (`fastapi`, `motor`, `nltk`, `geoip2`, `ijson`, etc.) mais os pacotes do `pytest`. Isso evita instalar bibliotecas pesadas usadas apenas em scripts offline de manutenção (`scikit-learn`, `pandas`, `matplotlib`, `locust`), acelerando o CI e validando exatamente o mesmo conjunto de dependências que vai para a imagem Docker.
- **Como os testes rodam sem MongoDB nem os 13 GB de `data/`?** O [`tests/conftest.py`](../tests/conftest.py) injeta automaticamente a fixture `mock_mongo` (`autouse=True`) e gera artefatos sintéticos mínimos (`document_map.json`, `norms.json`, `idf_warm.db`, `postings.bin`) em diretório temporário quando `data/` não existe.

### Etapa 2 — Deploy Automatizado (`deploy-producao-local`)
Executada apenas se `testes-e-validacao` concluir com sucesso **e** (`needs_deploy == 'true'` ou disparo manual via `workflow_dispatch`, útil por exemplo após rotacionar GitHub Secrets), diretamente no servidor Linux/WSL marcado com `runs-on: self-hosted`, com serialização via `concurrency` (`group: phishio-deploy-prod-local`, `cancel-in-progress: false`) para evitar disputas entre deploys em *pushes* consecutivos sem abortar um deploy já em andamento:

1. **Sincronização limpa com o repositório:**
   ```bash
   DEPLOY_DIR="${SECRET_DEPLOY_DIR:-$HOME/projetos/phishio}"
   cd "$DEPLOY_DIR"
   git fetch origin main
   git checkout main
   git reset --hard origin/main
   ```
   Em vez de `git pull`, o pipeline usa `fetch` + `reset --hard` para evitar travamentos no servidor — **sem tocar** nos arquivos ignorados (`.env.prod` e `data/prod/`). Antes do reset, o script emite um aviso caso existam arquivos rastreados modificados localmente; por isso, **nunca edite arquivos versionados diretamente em `$DEPLOY_DIR`** (faça commit e push pelo fluxo normal).
2. **Materialização de segredos e checagem de pré-requisitos:**
   - Quando as **GitHub Secrets obrigatórias** (`MONGO_URI`, `PHISHIO_API_KEY` e `LGPD_IP_SALT`) estão configuradas no repositório, o job grava `.env.prod` em subshell restrito (`umask 077`, arquivo temporário com `trap 'rm -f "$TMP_ENV"' EXIT`, `chmod 600` e substituição atômica via `mv`, garantindo que nenhum temporário `.env.prod.tmp.*` sobreviva em caso de erro). Quando `PHISHIO_API_ENDPOINT` também está definido, gera `extension/config.local.js` via `scripts/generate_extension_config.py`.
   - Caso as GitHub Secrets ainda não estejam configuradas, o workflow valida o `.env.prod` local via `python3 scripts/generate_extension_config.py --env-file .env.prod --validate-prod-env` (rejeitando chaves ausentes ou valores de placeholder e tratando aspas/CRLF) e regenera `extension/config.local.js` quando `PHISHIO_API_ENDPOINT` estiver preenchido.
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
     docker builder prune -f --filter "until=168h"
     docker images
     ```
   - Isso remove imagens antigas órfãs (*dangling*) imediatamente e limpa apenas caches de build com mais de 7 dias (`168h`), evitando consumo desnecessário de disco sem perder camadas recentes de build (como pacotes do `pip`).

---

## 4. Decisões Arquiteturais e Insights Técnicos

### 4.1. Por que *Self-Hosted Runner* (Modelo *Outbound-Only*) e Cuidados em Repositório Público?
- Em vez de expor portas SSH/HTTP no roteador ou armazenar chaves privadas de SSH nas *Secrets* do GitHub para um servidor externo invadir a rede local, o **GitHub Actions Runner** roda dentro do servidor Linux/WSL estabelecendo apenas conexões de saída (HTTPS na porta `443`) com o GitHub.
- Os serviços Docker ficam vinculados exclusivamente a `127.0.0.1` (`docker-compose.prod.yml` e `docker-compose.dev.yml`), impedindo acesso direto ao MongoDB (`27017`/`27018`) pela rede local ou interfaces externas enquanto apenas a porta `8000` é publicada via proxy HTTPS.
- **Regra crítica para repositório público:** o gatilho em [`.github/workflows/pipeline.yml`](../.github/workflows/pipeline.yml) é restrito a `push` na branch `main` e `workflow_dispatch`. **Nunca** habilite `pull_request` ou `pull_request_target` no job `self-hosted` enquanto o repositório for público, pois isso permitiria execução de código não confiável no servidor local.

### 4.2. Por que a Imagem Docker é Enxuta (`~2 KB` de contexto)?
- Anteriormente, o `Dockerfile` executava `COPY . .` sem ignorar `data/`, fazendo o Docker empacotar **13,92 GB** a cada build (~6 minutos).
- Hoje, o [`.dockerignore`](../.dockerignore) bloqueia `data/`, `.env*`, `Documentação/`, `.venv/`, `tests/` e `maintenance/`, enquanto o [`Dockerfile`](../Dockerfile) copia **apenas `runtime/`** e instala [`requirements.runtime.txt`](../requirements.runtime.txt) (que inclui `tzdata` para garantir `ZoneInfo("America/Sao_Paulo")` na imagem minimalista `python:3.12-slim`).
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
3. **Arquivos locais e GitHub Secrets obrigatórios (fora do Git):**
   - Use [`.env.example`](../.env.example) como referência para criar `.env.prod` localmente ou cadastre as variáveis em **Settings → Secrets and variables → Actions** no GitHub:
     - **Obrigatórias:** `MONGO_URI`, `PHISHIO_API_KEY`, `LGPD_IP_SALT`.
     - **Recomendadas / Opcionais:** `PHISHIO_API_ENDPOINT`, `TRUSTED_PROXIES`, `ALLOWED_ORIGINS`, `ALLOW_ALL_CHROME_EXTENSIONS`, `DEPLOY_DIR`.
   - Popular `data/prod/` com os artefatos de busca e GeoIP (`document_map.json`, `norms.json`, `idf_warm.db`, `postings.bin`, `GeoLite2-City.mmdb`).
4. **GitHub Actions Self-Hosted Runner instalado como serviço (`systemd`):**
   - Seguir **Settings → Actions → Runners → New self-hosted runner** no GitHub, instalar dependências (`sudo ./bin/installdependencies.sh` ou `libicu-dev`), registrar com `./config.sh`, instalar e iniciar o serviço:
     ```bash
     sudo ./svc.sh install
     sudo ./svc.sh start
     sudo ./svc.sh status   # deve exibir active (running)
     ```
5. **Inicialização rápida pós-boot no WSL:**
   - Sempre que reiniciar o Windows, rode [`scripts/start_wsl_services.sh`](../scripts/start_wsl_services.sh) (`chmod +x scripts/start_wsl_services.sh && ./scripts/start_wsl_services.sh`) para validar `.env.prod`/`data/prod/`, iniciar Docker + contêineres de produção com healthcheck, garantir o Tailscale Funnel na porta `8000` e subir o Self-Hosted Runner (`--status` apenas diagnostica sem alterar nada; `--with-dev` sobe também o ambiente `dev`).

---

## 6. Runbook de Troubleshooting Rápido

| Sintoma no Pipeline / Servidor | Causa Provável | Como Resolver |
| :--- | :--- | :--- |
| Serviços fora do ar após reiniciar o Windows | WSL/Docker/Funnel/Runner ainda não foram iniciados na sessão atual | No WSL: executar `./scripts/start_wsl_services.sh` (ou `./scripts/start_wsl_services.sh --status` para diagnóstico rápido). |
| Job `deploy-producao-local` fica em *Queued* indefinidamente | Serviço do runner parado ou WSL desligado | No WSL: `./scripts/start_wsl_services.sh` ou `cd ~/actions-runner && sudo ./svc.sh status && sudo ./svc.sh start`. |
| `permission denied while trying to connect to docker.sock` | Usuário do serviço `systemd` não está ativo no grupo `docker` | Rodar `sudo usermod -aG docker <SEU_USUARIO>`, reiniciar o WSL (`wsl --shutdown`) e reiniciar o serviço do runner. |
| `[ERRO] .env.prod não encontrado` ou variável obrigatória ausente | Faltam as GitHub Secrets ou o `.env.prod` no servidor | Cadastrar `MONGO_URI`, `PHISHIO_API_KEY` e `LGPD_IP_SALT` nas GitHub Secrets ou preencher `.env.prod` a partir de `.env.example`. |
| Timeout no healthcheck (`http://localhost:8000/`) | Falta algum artefato em `data/prod/` impedindo `SearchEngine()` de iniciar, ou porta `8000` ocupada | Verificar os últimos 50 logs impressos pelo próprio pipeline ou rodar `docker logs phishio-api-prod` no servidor. |
| Falha no `git fetch origin main` durante o deploy | Repositório privado sem credencial salva no usuário do runner | Configurar chave SSH ou Git Credential Store em `~/projetos/phishio` para o usuário do runner. |

---

## 7. Automação de Releases no GitHub (`.github/workflows/release.yml`)

O repositório conta com um workflow dedicado em [`.github/workflows/release.yml`](../.github/workflows/release.yml) para publicar releases públicas com segurança e zero risco de corromper ou expor credenciais da extensão:

1. **Como criar uma nova release (ex.: Beta):**
   ```bash
   git tag v1.0.0-beta.1
   git push origin v1.0.0-beta.1
   ```
   *(Também é possível disparar manualmente em **Actions → Phishio Release Automation → Run workflow** informando uma tag já existente.)*
2. **Detecção automática de *Pre-release*:** tags com `-alpha.<N>`, `-beta.<N>` ou `-rc.<N>` marcam automaticamente a release como **Pre-release**; tags estáveis (`v1.0.0`) são publicadas como *Latest Release*.
3. **Empacotamento e integridade (`scripts/package_extension.py`):**
   - Executa toda a suíte `pytest` (`--cov-fail-under=75`) e `node --test tests/test_extension.mjs` antes de publicar.
   - Gera `phishio-extension-<tag>.zip` (sem alterar arquivos JS/HTML/CSS/PNG) + `phishio-extension-<tag>.zip.sha256`.
   - Valida CRC32 (`testzip()`), integridade do `manifest.json` (presença de todos os ícones e scripts declarados) e garante que **`config.local.js` nunca entre no `.zip` público** (nem `.env*`, backups ou domínios `.ts.net` reais).
   - Publica com permissões mínimas (`contents: read` na validação/empacotamento e `contents: write` apenas na publicação via `gh release create --generate-notes --verify-tag`).

---

## 8. Sincronização Automática com a GitHub Wiki (`.github/workflows/sync-wiki.yml`)

O repositório adota [`docs/`](../docs/) como **fonte única de verdade (*Single Source of Truth*)** para alimentar a **Wiki do GitHub** sem duplicação manual de arquivos:

1. **Disparo automático e manual:** sempre que houver `push` na branch `main` alterando `docs/**`, [`scripts/sync_wiki.py`](../scripts/sync_wiki.py) ou [`.github/workflows/sync-wiki.yml`](../.github/workflows/sync-wiki.yml) (ou via `workflow_dispatch`), o workflow clona `<repo>.wiki.git` usando `GITHUB_TOKEN`.
2. **Conversão automática de links e geração de navegação:**
   - Executa [`tests/test_sync_wiki.py`](../tests/test_sync_wiki.py) antes de publicar.
   - Converte links relativos (`../Dockerfile`, `../runtime/`, referências entre arquivos de `docs/`) para URLs absolutas do repositório ou slugs da Wiki.
   - Gera `Home.md` (índice agrupado), `_Sidebar.md` (menu lateral fixo) e `_Footer.md` (autoria e licença acadêmica), removendo páginas obsoletas e bloqueando eventuais vazamentos `.ts.net`.
