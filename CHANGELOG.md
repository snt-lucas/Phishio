# Registro de Atualizações (Changelog)

Todas as mudanças notáveis deste projeto são documentadas neste arquivo, seguindo os padrões [Keep a Changelog 1.1.0](https://keepachangelog.com/pt-BR/1.1.0/), [Semantic Versioning 2.0.0](https://semver.org/lang/pt-BR/) e [Conventional Commits](https://www.conventionalcommits.org/).

> **Sobre a organização:** Cada entrada registra **o que mudou**, **por que a alteração foi necessária** e o **impacto** no sistema.

---

### 2026-12-04 — Trava de Dependências de Runtime, Alinhamento Docker Python 3.12 e Correção do Workflow de Release

#### Adicionado
- **Sincronização automática da GitHub Wiki (`scripts/sync_wiki.py`, `tests/test_sync_wiki.py`, `.github/workflows/sync-wiki.yml`):**
  - Implementado gerador em Python puro (stdlib) para publicar automaticamente os documentos de `docs/` na Wiki do GitHub (`Home.md`, `_Sidebar.md`, `_Footer.md` e páginas individuais), reescrevendo links relativos ao repositório, validando ausência de domínios `.ts.net` reais e cobrindo o fluxo com testes automatizados e workflow dedicado acionado em alterações de `docs/**`.

#### Corrigido
- **Isolamento dos testes no workflow da GitHub Wiki (`.github/workflows/sync-wiki.yml`):** adicionada a flag `--noconftest` ao comando `pytest -o addopts="" --noconftest tests/test_sync_wiki.py -v`, evitando que fixtures globais (`autouse=True`) de `tests/conftest.py` importem `runtime.main` (`pydantic`) no job leve que testa apenas o utilitário stdlib `scripts/sync_wiki.py`.
- **Trava de versões compatíveis no runtime (`requirements.runtime.txt`):** travadas todas as dependências de execução nas versões validadas localmente (incluindo `fastapi==0.165.0`, `starlette==1.10.0` e `opentelemetry-api==1.45.2`), eliminando a quebra de upstream causada por `fastapi==0.165.1` + `opentelemetry-api==1.46.0` (`TypeError` em `fastapi/telemetry/_asgi.py`) no GitHub Actions.
- **Detecção de pré-release no workflow de release (`.github/workflows/release.yml`):** adicionado delimitador `--` em `grep -Eq -- '-(alpha|beta|rc)\.'` para impedir que o padrão iniciado por hífen seja interpretado como opção de linha de comando pelo GNU `grep`, restaurando a marcação `prerelease=true` em tags `alpha`, `beta` e `rc`.

#### Alterado
- **Imagem base Docker alinhada ao CI (`Dockerfile`, `docs/CICD_E_INFRAESTRUTURA.md`):** atualizada a imagem de `python:3.10-slim` para `python:3.12-slim` e incluído `punkt_tab` no `nltk.downloader`, atendendo ao requisito `Python >= 3.11` das versões travadas (`fastapi`, `starlette`, `uvicorn`, `pymongo`) e alinhando a produção local à versão executada no GitHub Actions.

---

### 2026-12-03 — Blindagem de Segurança, Externalização de Credenciais e Sanitização Documental

#### Adicionado
- **Módulo de segurança e middlewares ASGI (`runtime/core/Security.py`, `runtime/main.py`):**
  - Autenticação via `X-API-Key` (`PHISHIO_API_KEY` com comparação em tempo constante `hmac.compare_digest` e *fail-closed* em produção), controle de taxa em janela deslizante (`InMemoryRateLimiter`: 60 req/min em `/check_url` e 10 req/min em `/reportar_url` e `/registrar_consentimento`), limite de tamanho de corpo HTTP (`RequestSizeLimitMiddleware` com teto de 1 MB / HTTP `413`) + limites Pydantic (`max_length`) e cabeçalhos defensivos (`SecurityHeadersMiddleware`).
  - Desabilitação automática de `/docs`, `/redoc` e `/openapi.json` em produção (`EXPOSE_DOCS=false`), mascaramento de credenciais de `MONGO_URI` em logs (`mask_mongo_uri`), rota `GET /robots.txt` (`User-agent: *` / `Disallow: /`) com cabeçalho `X-Robots-Tag: noindex, nofollow, noarchive` e externalização de `LGPD_IP_SALT`, `TRUSTED_PROXIES`, `ALLOWED_ORIGINS` e `ALLOW_ALL_CHROME_EXTENSIONS`.
- **Separação de segredos na extensão e automação (`extension/config.local.example.js`, `scripts/generate_extension_config.py`, `.env.example`):**
  - Criado `.env.example` documentando variáveis e *secrets*, template `extension/config.local.example.js` e gerador `scripts/generate_extension_config.py` para produzir `extension/config.local.js` (ignorado no `.gitignore` e `.dockerignore`), além de `PhishioConfig.getApiKey()` e `PhishioConfig.buildHeaders()` em `extension/config.js` / `extension/background.js`.
- **Injeção via GitHub Secrets e isolamento de portas (`.github/workflows/pipeline.yml`, `docker-compose.prod.yml`, `docker-compose.dev.yml`):**
  - Portas de API e MongoDB restringidas ao loopback `127.0.0.1` e workflow atualizado para gerar `.env.prod` (`chmod 600`) e `extension/config.local.js` a partir de GitHub Secrets sem expor credenciais no repositório público.
- **Automação de Releases Seguras (`.github/workflows/release.yml`, `scripts/package_extension.py`):**
  - Pipeline automatizado por tags SemVer (`v*.*.*`) com detecção automática de *Pre-release*, execução prévia das suítes `pytest`/`node --test`, validação de integridade CRC32 + `manifest.json` + checksum `.sha256` e bloqueio estrito de vazamento de `config.local.js` ou domínios privados.
- **Diretrizes do projeto para IAs e colaboradores (`.iarules`):**
  - Formalizadas na raiz do repositório as regras de autoria e propriedade intelectual (*All Rights Reserved*), doc comments, SOLID, complexidade, preferência por stdlib/*open-source*, conformidade LGPD/anti-poisoning para aprendizado contínuo, segurança de infraestrutura, testes e *Atomic/Conventional Commits*.

#### Alterado
- **Substituição de licença para modelo proprietário com permissão acadêmica (`LICENSE`, `.iarules`, cabeçalhos de código/testes):**
  - Licença `MIT` substituída por licença proprietária (*All Rights Reserved*) com atribuição explícita de autoria a **Lucas Lima** (*back-end*, sustentação, infraestrutura, bancos de dados e *cloud*) e **Pedro Lückeroth** (*front-end*), permitindo **leitura e modificação para fins acadêmicos** e mantendo proibidos redistribuição e uso comercial, com cabeçalhos atualizados em todos os arquivos de código-fonte e testes rastreados.
- **Sanitização dos arquivos Markdown (`README.md`, `docs/CICD_E_INFRAESTRUTURA.md`, `docs/EXTENSAO_FRONTEND_UX.md`, `docs/FUNCIONAMENTO_EXTENSAO.md`):**
  - Removidos hostnames/subdomínios pessoais do Tailscale Funnel e usuário de sistema operacional da documentação pública, substituídos por placeholders e instruções seguras de configuração.

---

### 2026-12-02 — Integração Híbrida do `UrlAnalyzer`, Correções de Runtime e Compatibilidade Python 3.14+

#### Adicionado
- **Integração híbrida do `UrlAnalyzer` em `POST /check_url` (`runtime/main.py`, `f893bb2`):**
  - Análise estrutural síncrona (< 1 ms, sem I/O) executada na entrada de toda requisição com `default_url_analyzer.analyze(...)`.
  - **Fast-Path estrutural (`URL_FAST_BLOCK_THRESHOLD = 0.75`):** quando a extensão realiza o handshake inicial sem `dom` e a URL atinge `url_score >= 0.75`, a API bloqueia imediatamente (`status="phishing"`), registra em cache no MongoDB (`detection_source="url_analyzer"`) e evita a transmissão do DOM.
  - **Composição híbrida Noisy-OR (`combine_risk_scores` / `classify_risk_score`):** combina o score do motor vetorial ($S_{\text{vec}}$) com o score estrutural da URL ($S_{\text{url}}$) por $S_{\text{final}} = \min(1.0,\; S_{\text{vec}} + S_{\text{url}} - S_{\text{vec}} \cdot S_{\text{url}})$, classificando em `phishing` ($\ge 0.75$), `suspicious` ($\ge 0.40$) ou `safe` ($< 0.40$).
  - **Extensão retrocompatível do contrato `CheckUrlResponse`:** mantidos `status` e `score`, adicionando os campos opcionais `url_score: float = 0.0` e `reasons: list[str] = []` para explicabilidade (XAI).
  - **Centralização e Gateway na Extensão (`extension/config.js`, `extension/background.js`, `extension/welcome.js`):** aplicadas as arquiteturas *Immutable Configuration Object / Single Source of Truth* (`PhishioConfig` imutável em `config.js`) e *API Gateway / Message Passing* (centralizando todo acesso HTTP no Service Worker e roteando `/registrar_consentimento` via `action: "registerConsent"`), além da exibição segura de `reasons[]` no popup e testes em `tests/test_extension.mjs`.
  - **Por quê:** Ataques puramente baseados em link (homógrafos Punycode, IP direto, `@` na autoridade, portas atípicas) exigiam antes o envio completo do DOM e retornavam apenas um score numérico sem explicação ao usuário. A composição Noisy-OR garante que sinais estruturais e semânticos se reforcem sem diluir detecções fortes e preservando `S_final = S_vec` quando `url_score == 0.0`.
- **Suíte de testes de integração (`tests/test_url_integration.py`, `34d9cb2`):**
  - 7 novos testes cobrindo composição Noisy-OR, limiares de classificação, Fast-Path sem DOM, pedido de conteúdo (`needs_content`), análise híbrida combinada, retrocompatibilidade de URL limpa e tolerância a `url=None` (totalizando **57 testes** aprovados no projeto).
- **Documentação da integração híbrida (`docs/ANALISE_SINAIS_URL.md`, `59e531b`):**
  - Adicionada a Seção 4 detalhando o fluxo em 3 etapas, fórmula Noisy-OR e contrato `CheckUrlResponse`.

#### Corrigido
- **Captura de exceção ao verificar recursos do NLTK (`runtime/core/Linguistic.py`, `32355cc`):**
  - Substituído `except nltk.downloader.DownloadError:` por `except LookupError:` nas verificações de `stopwords` e `punkt`.
  - **Por quê:** `nltk.data.find()` lança `LookupError` quando o recurso não está no disco, e `nltk.downloader.DownloadError` não existe na biblioteca (`AttributeError` em ambientes limpos sem corpora pré-baixados).

#### Removido
- **Chamadas obsoletas a `asyncio.set_event_loop_policy` (`runtime/main.py` e `tests/start_stress_test.py`, `6e4209a`):**
  - Removida a configuração manual de `asyncio.WindowsProactorEventLoopPolicy()`.
  - **Por quê:** `asyncio.set_event_loop_policy()` e as classes de política foram descontinuadas no Python 3.14 (com remoção prevista no Python 3.16), gerando avisos de depreciação. Desde o Python 3.8 o `ProactorEventLoop` já é o loop padrão no Windows, além de o servidor `uvicorn` gerenciar o próprio event loop e o bloco não ser executado em contêineres Linux.

---

### 2026-11-30 — Módulo `UrlAnalyzer`, Otimização Docker, Setup Local e CI/CD

#### Adicionado
- **Analisador estrutural determinístico de URLs (`runtime/core/UrlAnalyzer.py`, `2ceda13`):**
  - Implementado com princípios SOLID (contratos imutáveis `UrlSignal` e `UrlAnalysisResult`, regras extensíveis via `BaseUrlSignalRule`), cálculo defensivo de Entropia de Shannon (`EntropyCalculator`), sanitização segura (`UrlParser`) e 11 sinais estruturais (`PUNYCODE_DETECTED`, `NON_ASCII_CHARS`, `IP_AS_HOSTNAME`, `AT_SYMBOL_OBFUSCATION`, `EXCESSIVE_SUBDOMAINS`, `EXCESSIVE_HYPHENS`, `HIGH_ENTROPY_HOST`, `NON_STANDARD_PORT`, `DOUBLE_SLASH_IN_PATH`, `PATH_TRAVERSAL_PATTERN`, `EXCESSIVE_URL_LENGTH`), sem dependências externas nem chamadas de rede.
  - Acompanhado de 23 testes unitários (`tests/test_url_analyzer.py`, `540c542`) e documentação arquitetural (`docs/ANALISE_SINAIS_URL.md`, `07dace9`).
  - **Por quê:** Prover filtragem determinística em microssegundos e base de explicabilidade (XAI) independente do banco ou do motor vetorial.
- **Lista enxuta de dependências de runtime (`requirements.runtime.txt`, `5e27d18`):**
  - Isoladas apenas as bibliotecas importadas pela API em execução (`fastapi`, `uvicorn`, `pydantic`, `motor`, `pymongo`, `beautifulsoup4`, `nltk`, `ijson`, `geoip2` e `tzdata` para suporte a `ZoneInfo("America/Sao_Paulo")` na imagem `python:3.10-slim`).
  - **Por quê:** Evitar empacotar bibliotecas exclusivas de pesquisa/manutenção/testes (`scikit-learn`, `pandas`, `matplotlib`, `seaborn`, `locust`, `firebase-admin`, `pytest`) na imagem de produção.

#### Otimizado
- **Build e tamanho da imagem Docker (`Dockerfile`, `.dockerignore`, `requirements.runtime.txt`, `5e27d18`):**
  - `.dockerignore` atualizado para excluir `data/`, `data-dev/`, `data-prod/`, `.env*`, `secrets/`, `Documentação/`, `.github/`, `.venv/`, `*.cover` e arquivos não usados em runtime; `Dockerfile` ajustado para copiar apenas `runtime/` e instalar `requirements.runtime.txt`.
  - **Por quê e impacto:** O `Dockerfile` copiava o diretório `data/` (~13,27 GB de índices já montados via volume no Compose) e arquivos `.env*` para dentro da imagem, gerando contexto de **13,92 GB** e builds de **~6 minutos**. Após a otimização, o contexto caiu para **~2 KB** (builds em poucos segundos) e credenciais não entram mais na imagem.
- **Pipeline de CI/CD (`.github/workflows/pipeline.yml`, `5e313da`, `75b47e6`):**
  - Adicionados `workflow_dispatch`, cache de `pip` atrelado a `requirements.runtime.txt`, download de `punkt_tab` para o NLTK, sincronização limpa na máquina local (`git fetch` + `git checkout main` + `git reset --hard origin/main`), verificação prévia de `.env.prod`, build da API antes de subir contêineres (`build api-prod` seguido de `up -d --remove-orphans`) e limpeza de imagens órfãs (`docker image prune -f`).
  - **Por quê:** Evitar falhas de `git pull` por divergência local no runner, eliminar janela em que o `mongo-prod` e a API ficavam desligados durante o rebuild e impedir acúmulo de imagens antigas no disco do WSL.

#### Alterado
- **Scripts de inicialização local (`setup.bat` e `setup.bash`, `949808e`, `a7c4073`):**
  - Padronizados para `.venv`, modo leve por padrão (`requirements.runtime.txt` + dependências de teste) com flag `--full` para instalar `requirements.txt`, download de `stopwords`/`punkt`/`punkt_tab` e caminhos atualizados de `maintenance/` e `data/`.
  - **Por quê:** Facilitar a configuração rápida no Windows (incluindo Python 3.14) e no Linux/WSL sem falhas por compilação de pacotes pesados de manutenção quando o objetivo é rodar apenas a API e os testes.

#### Corrigido
- **Testes automatizados remanescentes do Firestore (`tests/test_blackbox.py` e `tests/test_client_consent.py`, `2aaaf67`):**
  - Atualizados de `mock_firestore` / `runtime.main.db` para `mock_mongo` / `runtime.main.col_consent` e mensagem de indisponibilidade do MongoDB.
  - **Por quê:** Os 3 testes falharam no GitHub Actions após a conclusão da migração para MongoDB por ainda referenciarem a fixture e os métodos antigos do Firestore.
- **Dependência de subida em produção (`docker-compose.prod.yml`, `14526a1`):**
  - Adicionado `depends_on: [mongo-prod]` em `api-prod` para garantir ordem de inicialização igual à do ambiente de desenvolvimento.
- **Fluxo de entrada da extensão (`extension/background.js` e `extension/manifest.json`, `69c1154`):**
  - Restaurado o redirecionamento de instalação e o popup padrão de `maintenance.html` para `welcome.html`.
- **Regras de cobertura no Git (`.gitignore`, `1044da3`):**
  - Adicionados `*.cover` e `.coverage.*` para não rastrear artefatos de cobertura gerados durante os testes.

---

### 2026-11-24 — Migração de Persistência para MongoDB e Infraestrutura Local

#### Alterado
- **Persistência migrada do Firebase Firestore para MongoDB 7.0 (`runtime/main.py`, `runtime/core/GeoLocator.py`, `requirements.txt`, `6bc2c45`):**
  - Adoção do cliente assíncrono `motor` (`AsyncIOMotorClient`) com suporte a `MONGO_URI` e coleções `reputacao_urls_v2`, `reports_geolocalizados` e `user_consent`.
  - Resolução resiliente de `DATA_DIR` em `runtime/core/Config.py` (suporte a variável `DATA_DIR`, `/app/data` no Docker e `data/dev` ou `data/prod` no host).
  - **Por quê:** Eliminar custos e dependência externa do Firestore em nuvem, mantendo operação 100% local com isolamento entre desenvolvimento e produção.
- **Orquestração local isolada com Docker Compose (`docker-compose.dev.yml` e `docker-compose.prod.yml`, `5cb6a1a`):**
  - Separação entre **Dev** (`phishio-api-dev` na porta `8001` com hot-reload e `phishio-mongo-dev` na `27018`) e **Prod** (`phishio-api-prod` na porta `8000` e `phishio-mongo-prod` na `27017`), utilizando *named volumes* (`mongo_data_dev` e `mongo_data_prod`).
  - **Por quê:** *Bind mounts* no sistema de arquivos NTFS do Windows via WSL2 (`/mnt/d/...`) causam corrupção de locks POSIX do motor WiredTiger do MongoDB (`Exit Code 14`); *named volumes* nativos no ext4 do Docker garantem estabilidade e desempenho.
- **Esteira CI/CD com Self-Hosted Runner (`.github/workflows/pipeline.yml`, `a04b37c`, e `tests/conftest.py`, `c709484`):**
  - Testes automatizados executados na nuvem do GitHub (`ubuntu-latest`) com `mock_mongo` e artefatos sintéticos gerados sob demanda em `conftest.py`, seguidos de deploy automático na máquina local via runner `self-hosted` conectado por HTTPS de saída.
  - **Por quê:** Garantir que nenhuma alteração quebrada chegue ao ambiente de produção local e dispensar abertura de portas no roteador ou servidor pago na nuvem.

---

## [1.0.0] — Versão Base (TCC)

### Adicionado
- API FastAPI com motor vetorial TF-IDF híbrido RAM/SSD (`norms.json`, `idf_warm.db` em SQLite, `postings.bin` e `document_map.json`).
- Geolocalização de reportes por IP usando MaxMind GeoLite2 (`GeoLite2-City.mmdb`) com proteção contra *IP Spoofing* (`TRUSTED_PROXIES`).
- Extensão Google Chrome (**Manifest V3**) com handshake em duas etapas (`needs_content`), popup de status em tempo real, aceite LGPD (`welcome.html`) e reporte colaborativo.
