<div align="center">
  <img src="extension/images/png/logo-phishio.png" alt="Logo Phishio" width="150" />
  <p><em>Sistema Híbrido Colaborativo para Detecção de Phishing em Tempo Real</em></p>
</div>

## Sobre o Projeto

**Phishio** é um sistema híbrido para detecção de _phishing_ em tempo real, desenvolvido como Trabalho de Conclusão de Curso (TCC).

O projeto combina **três camadas complementares de defesa**:

1. **Análise Estrutural Determinística de URL (`UrlAnalyzer`):** inspeciona sinais da URL em menos de 1 ms (Punycode, caracteres não-ASCII, IP direto, ofuscação com `@`, excesso de subdomínios/hífens, entropia DGA, portas atípicas, _path traversal_ e comprimento excessivo), com bloqueio imediato (_Fast-Path_) para URLs críticas e justificativas legíveis (XAI).
2. **Motor Vetorial Semântico (TF-IDF + SQLite):** analisa o conteúdo textual (DOM) da página usando um índice híbrido RAM/SSD (`norms.json`, `idf_warm.db`, `postings.bin`) para detectar clones de marcas conhecidas, combinando o score vetorial com o score estrutural via composição **Noisy-OR**.
3. **Crowdsourcing e Cache em Tempo Real (`MongoDB`):** armazena vereditos verificados, consensos comunitários e reportes geolocalizados (`GeoLite2`), além do registro anônimo de consentimento LGPD.

---

## Arquitetura

```text
Extensão Chrome (Manifest V3)
        │  POST /check_url { url, dom?, content? }
        ▼
┌──────────────────────────────────────────────────────────┐
│                 API Backend (FastAPI)                    │
│                                                          │
│  1. UrlAnalyzer (síncrono, < 1ms)                        │
│       └─ Fast-Path: se sem DOM e url_score >= 0.75       │
│          ──► bloqueio imediato ("phishing") + cache      │
│  2. Cache / Reputação (MongoDB 7.0 via Motor Async)      │
│  3. SearchEngine (TF-IDF + SQLite) + Composição Noisy-OR │
│       └─ Retorna status, score, url_score e reasons[]    │
└──────────────────────────────────────────────────────────┘
```

### Principais Componentes

- **API Backend (`runtime/`):**
  - Desenvolvida em `Python` com `FastAPI` e `Uvicorn`.
  - Persistência assíncrona no **MongoDB 7.0** (`motor`/`pymongo`) nas coleções `reputacao_urls_v2`, `reports_geolocalizados` e `user_consent`.
  - Motor de sinais estruturais de URL ([`runtime/core/UrlAnalyzer.py`](runtime/core/UrlAnalyzer.py)), motor vetorial TF-IDF ([`runtime/core/SearchEngine.py`](runtime/core/SearchEngine.py)) e geolocalização via MaxMind GeoLite2 ([`runtime/core/GeoLocator.py`](runtime/core/GeoLocator.py)).
- **Extensão para Google Chrome (`extension/`):**
  - Compatível com **Manifest V3**, operando em handshake de duas etapas (`needs_content`).
  - **Feedback Visual:** retorno em tempo real na barra do navegador (<img src="extension/icons/shield-safe-16.png" alt="logo site seguro"/> Seguro, <img src="extension/icons/shield-warning-16.png" alt="logo site suspeito"/> Suspeito, <img src="extension/icons/shield-danger-16.png" alt="logo site phishing"/> Perigoso).
  - **Onboarding LGPD e Reporte:** coleta de consentimento (`welcome.html`) e envio de votos colaborativos para a base comunitária.
- **Infraestrutura e CI/CD:**
  - Ambientes isolados via Docker Compose: **Dev** (`docker-compose.dev.yml`, portas `8001` / `27018`) e **Prod** (`docker-compose.prod.yml`, portas `8000` / `27017`) com _named volumes_ para o MongoDB.
  - Esteira automatizada em [`.github/workflows/pipeline.yml`](.github/workflows/pipeline.yml): executa a suíte de **83 testes Python (`pytest`)** e os **testes da extensão (`node --test`)** no GitHub Actions (`ubuntu-latest`) e realiza o deploy automático na máquina local via **Self-Hosted Runner**.

---

## Estrutura do Repositório

```text
Phishio/
├── runtime/                 # API FastAPI e motores analíticos (core/)
├── extension/               # Extensão Chrome Manifest V3
├── tests/                   # Suíte automatizada (83 testes pytest + 6 suítes JS da extensão)
├── docs/                    # Documentação técnica (ANALISE_SINAIS_URL.md, CICD_E_INFRAESTRUTURA.md, EXTENSAO_FRONTEND_UX.md, FUNCIONAMENTO_EXTENSAO.md)
├── .github/workflows/       # Pipeline de CI/CD (pipeline.yml)
├── Dockerfile               # Imagem enxuta de runtime (requirements.runtime.txt)
├── docker-compose.dev.yml   # Ambiente de desenvolvimento (API 8001 + Mongo 27018)
├── docker-compose.prod.yml  # Ambiente de produção (API 8000 + Mongo 27017)
├── setup.bat / setup.bash   # Scripts de configuração local (.venv)
└── CHANGELOG.md             # Histórico detalhado e justificativas das atualizações
```

---

## Principais Endpoints da API

| Método | Rota                       | Descrição                                                                                                                                                    |
| :----- | :------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET`  | `/`                        | Status do serviço e conectividade com o MongoDB                                                                                                              |
| `POST` | `/check_url`               | Análise híbrida de URL/DOM (Cache + `UrlAnalyzer` + TF-IDF) com `url_score` e `reasons` _(protegida por `X-API-Key` quando `PHISHIO_API_KEY` está definida)_ |
| `POST` | `/reportar_url`            | Registra voto colaborativo (`1` ou `-1`) e geolocalização por IP _(protegida por `X-API-Key` + rate limit)_                                                  |
| `POST` | `/registrar_consentimento` | Registra aceite dos termos LGPD com hash de IP e salt secreto _(protegida por `X-API-Key` + rate limit)_                                                     |
| `GET`  | `/robots.txt`              | Bloqueia indexação da API por buscadores (`User-agent: *` / `Disallow: /`) junto ao cabeçalho `X-Robots-Tag`                                                 |
| `GET`  | `/docs`                    | Documentação interativa Swagger (OpenAPI) — **ativa apenas em `development`** (`EXPOSE_DOCS=false` em produção)                                              |

---

## Como Executar o Backend Localmente

### 1. Via Docker Compose (Recomendado — Linux / WSL2)

> **Pré-requisitos:** copie [`.env.example`](.env.example) para `.env.dev` / `.env.prod` (definindo `MONGO_URI`, `PHISHIO_API_KEY` e `LGPD_IP_SALT`) e garanta os artefatos de índice/GeoIP em `data/dev/` ou `data/prod/`. Em CI/CD, esses segredos também podem ser fornecidos pelas **GitHub Secrets**.

```bash
# Ambiente de Desenvolvimento (API na porta 8001, MongoDB na 27018)
docker compose -f docker-compose.dev.yml up -d --build

# Ambiente de Produção (API na porta 8000, MongoDB na 27017)
docker compose -f docker-compose.prod.yml up -d --build
```

### 2. Via Ambiente Virtual Python (`.venv`)

Os scripts de setup configuram o `.venv` no modo enxuto (`requirements.runtime.txt` + `pytest`) por padrão, ou completo com `--full` (`requirements.txt`):

```powershell
# Windows (PowerShell ou CMD)
.\setup.bat
# ou completo: .\setup.bat --full
```

```bash
# Linux / WSL
chmod +x setup.bash
./setup.bash        # ou ./setup.bash --full
```

Para executar os testes automatizados (o `conftest.py` usa `mock_mongo` e gera dados sintéticos automaticamente caso `data/` não exista):

```bash
PYTHONPATH=.:./runtime pytest tests/ -v
node --test tests/test_extension.mjs
```

---

## Instalação da Extensão no Google Chrome

1. **Obtenha os arquivos:** baixe a _Release_ mais recente (ou clone este repositório).
2. **Gere a configuração local (opcional para uso remoto/autenticado):**
   - Execute `python scripts/generate_extension_config.py --env-file .env.prod` (ou copie [`extension/config.local.example.js`](extension/config.local.example.js) para `extension/config.local.js`, ignorado pelo Git) informando seu endpoint HTTPS e a `PHISHIO_API_KEY`.
3. **Habilite o Modo do Desenvolvedor:**
   - Acesse `chrome://extensions` no Google Chrome.
   - Ative a chave **"Modo do desenvolvedor"** no canto superior direito.
4. **Carregue a Extensão:**
   - Clique em **"Carregar sem compactação"** e selecione a pasta `extension/`.
   - _(Opcional para testes locais sem alterar código-fonte)_: no DevTools do _Service Worker_ (`background.js`), sobrescreva `chrome.storage.local.set({ apiEndpoint: "http://localhost:8001" })`.

---

## Documentação Complementar

- [`CHANGELOG.md`](CHANGELOG.md) — Histórico das alterações
- [`docs/ANALISE_SINAIS_URL.md`](docs/ANALISE_SINAIS_URL.md) — Arquitetura, catálogo de sinais e integração híbrida do `UrlAnalyzer`.
- [`docs/CICD_E_INFRAESTRUTURA.md`](docs/CICD_E_INFRAESTRUTURA.md) — Guia técnico do pipeline CI/CD, deploy automatizado via Self-Hosted Runner, healthcheck pós-deploy e _runbook_ do servidor.
- [`docs/EXTENSAO_FRONTEND_UX.md`](docs/EXTENSAO_FRONTEND_UX.md) — Arquitetura da extensão Manifest V3, experiência do usuário (UX/UI), explicabilidade (XAI) e estratégia de testes.
- [`docs/FUNCIONAMENTO_EXTENSAO.md`](docs/FUNCIONAMENTO_EXTENSAO.md) — Guia de funcionamento da extensão e condições de disponibilidade do servidor.

---

## Autoria

- **Autores:** [Lucas Lima](https://www.linkedin.com/in/snt-lucas/) e [Pedro Lückeroth](https://www.linkedin.com/in/pedroluckeroth/)
