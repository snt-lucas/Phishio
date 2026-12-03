# Front-end da Extensão Chrome (Manifest V3), Experiência do Usuário (UX/UI) e Testes

> **Por que este guia fica em `docs/` e não dentro de `extension/`?**  
> Em extensões Chrome (**Manifest V3**), o diretório `extension/` é carregado diretamente como pacote distribuível no navegador e na Chrome Web Store. Manter arquivos Markdown fora de `extension/` evita inflar o pacote entregue ao usuário final e concentra a documentação técnica do repositório no padrão do projeto (`docs/`).

---

## 1. Arquitetura Técnica do Front-end

A camada cliente do **Phishio** opera de forma orientada a eventos (*event-driven*), respeitando as restrições de isolamento do **Manifest V3** ([`extension/manifest.json`](../extension/manifest.json)):

```text
[ Aba do Navegador (content.js) ]
       │  1. Handshake leve: { action: "analisarPagina", url }
       ▼
[ Service Worker (background.js) ] ──► POST /check_url { url }
       │                                    │
       │◄── 2a. Fast-Path (phishing/safe) ──┤ (UrlAnalyzer / Cache MongoDB)
       │        (não solicita DOM!)         │
       │◄── 2b. needs_content ──────────────┘
       ▼
[ content.js ] ──► Higieniza clone do DOM ──► POST /check_url { url, content, dom }
       │
       ▼
[ chrome.storage.local ] ──► status_${tabId} + analysis_${tabId} (score, url_score, reasons[])
       │
       ▼
[ popup.js / popup.html ] ──► Renderiza estado visual, fatores XAI e ações de reporte
```

### Componentes Principais

| Arquivo | Papel | Responsabilidades Técnicas |
| :--- | :--- | :--- |
| [`manifest.json`](../extension/manifest.json) | Manifesto V3 | Declara permissões (`storage`, `activeTab`, `tabs`, `management`), `service_worker`, `content_scripts` em `document_idle` e `default_popup: "popup.html"`. |
| [`config.js`](../extension/config.js) | Configuração Central (*SSOT*) | Objeto imutável (`Object.freeze(PhishioConfig)`) que centraliza `DEFAULT_API_ENDPOINT` (`http://localhost:8000`), `DEFAULT_API_KEY` (`""`), `TERMS_VERSION`, `REQUEST_TIMEOUT_MS`, `getApiEndpoint()`, `getApiKey()` e `buildHeaders()` (lendo overrides de `chrome.storage.local` e de `extension/config.local.js`). |
| [`config.local.example.js`](../extension/config.local.example.js) | Modelo Local (Fora do Git) | Template público para geração de `extension/config.local.js` (gitignored) via [`scripts/generate_extension_config.py`](../scripts/generate_extension_config.py), isolando URL HTTPS de produção e `X-API-Key` do código-fonte versionado. |
| [`background.js`](../extension/background.js) | Service Worker (*API Gateway*) | Carrega opcionalmente `config.local.js` + `config.js` via `importScripts`, anexa `PhishioConfig.buildHeaders()` (`X-API-Key` quando configurada) e centraliza **todas** as chamadas HTTP da extensão (`verificarRapida`, `processarAnaliseCompleta`, `enviarReporteParaAPI`, `registrarConsentimentoNaAPI`), além de gerenciar ícone/badge por `tabId` e limpar chaves no `chrome.tabs.onRemoved`. |
| [`content.js`](../extension/content.js) | Content Script | Ignora protocolos internos (`chrome://`, `about:`, `file://`), envia apenas a URL no handshake com timeout de 10s (`sendMessageComTimeout`), e **somente quando `needsContent === true`** clona o DOM removendo `<script>`, `<style>`, `<svg>`, `<img>`, `<video>`, `<audio>`, `<canvas>` e `<iframe>` antes de transmitir. |
| [`popup.html`](../extension/popup.html) / [`popup.js`](../extension/popup.js) / [`popup.css`](../extension/popup.css) | Interface Principal | Controla o toggle de proteção ativa, exibe estados visuais, renderiza até 3 fatores explicáveis (`reasons`) via `textContent` (proteção contra XSS) e gerencia o fluxo de reporte colaborativo. |
| [`welcome.html`](../extension/welcome.html) / [`welcome.js`](../extension/welcome.js) | Onboarding LGPD | Aberta automaticamente em aba dedicada no `onInstalled`, delega o aceite ao Service Worker via `chrome.runtime.sendMessage({ action: "registerConsent" })` (sem `fetch` direto) ou permite desinstalação imediata via `chrome.management.uninstallSelf`. |

---

## 2. Padrões de Projeto, Integração com API (MongoDB) e `UrlAnalyzer`

1. **Single Source of Truth (`Immutable Configuration Object` em `config.js`):** todas as constantes de comunicação (`DEFAULT_API_ENDPOINT`, `TERMS_VERSION`, `REQUEST_TIMEOUT_MS`) residem em um único objeto congelado (`Object.freeze`) em [`extension/config.js`](../extension/config.js), eliminando divergência entre arquivos.
2. **API Gateway / Message Passing (`background.js`):** as páginas e scripts de UI (`content.js`, `popup.js`, `welcome.js`) **não** executam `fetch()` diretamente; todas as requisições HTTP para a API FastAPI (MongoDB) passam exclusivamente pelo Service Worker (`analisarPagina`, `enviarDadosCompletos`, `reportUrl`, `registerConsent`), concentrando timeouts, logs e tratamento de erros em um único ponto.
3. **Zero dependências diretas de banco:** a extensão não se comunica com Firestore nem diretamente com o MongoDB; toda comunicação ocorre via HTTP JSON com a API FastAPI.
4. **Alternância flexível de ambiente (Prod / Dev) e Separação de Segredos:**
   - Em produção ou uso com servidor remoto HTTPS + chave, gere `extension/config.local.js` (ignorado pelo Git) executando `python scripts/generate_extension_config.py --env-file .env.prod`.
   - Sem `config.local.js`, `PhishioConfig.DEFAULT_API_ENDPOINT` aponta por padrão para `http://localhost:8000` sem `API_KEY`.
   - Para testar contra o ambiente de desenvolvimento (`8001`) sem editar código-fonte, basta definir `apiEndpoint` (e opcionalmente `apiKey`) no `chrome.storage.local` via DevTools do Service Worker:
     ```js
     chrome.storage.local.set({ apiEndpoint: "http://localhost:8001", apiKey: "" });
     ```
5. **Suporte completo ao Fast-Path e XAI (`analysis_${tabId}`):**
   - Quando o `UrlAnalyzer` bloqueia uma URL crítica já no handshake inicial (sem DOM), `background.js` não solicita o DOM ao `content.js`, grava `status_${tabId}` e `analysis_${tabId}` (incluindo `score`, `url_score` e `reasons`) e muda imediatamente o escudo/badge da aba para perigo (`X`).
   - Se a API estiver offline ou retornar erro HTTP no handshake, o Service Worker limpa o badge e **não** força o `content.js` a extrair e enviar o DOM em vão.

---

## 3. Decisões de Experiência do Usuário (UX/UI) e Segurança

- **Transparência e Consentimento LGPD ativo:** antes do aceite (`lgpdConsent !== true`), o toggle permanece bloqueado e o popup exibe um botão direto (**"Abrir Termos (LGPD)"**) para reabrir `welcome.html` caso o usuário tenha fechado a aba inicial sem decidir.
- **Feedback progressivo sem intrusão:**
  - *Analisando:* badge cinza `...` discreto durante a verificação.
  - *Seguro:* escudo verde sem badge numérico para não poluir a navegação normal.
  - *Suspeito:* escudo amarelo com `!` e pergunta direta de colaboração (*"Reportar site seguro"* vs. *"Reportar site suspeito"*).
  - *Perigoso (`phishing`):* escudo vermelho com `X`, hierarquia visual assimétrica (botão **"Voltar"** grande em vermelho vs. **"Ignorar (não recomendado)"** discreto em cinza — fricção construtiva contra cliques impulsivos) e link discreto para reportar falso positivo.
- **Explicabilidade (XAI) segura:** os motivos detectados (`reasons[]`, ex.: *"Uso de codificação Punycode"*, *"Acesso via endereço IP direto"*) são exibidos em cartão legível dentro das telas de alerta, limitados aos 3 principais fatores para caber confortavelmente no popup (350px de largura com rolagem vertical até 580px) e inseridos estritamente via `textContent` para prevenir injeção de HTML/XSS.
- **Crowdsourcing resiliente:**
  - Bloqueia votos em páginas internas do navegador (`chrome://`, `about:`).
  - Usa chaves `voted_${encodeURIComponent(url)}` (seguras para URLs Unicode/IDN, evitando falhas de `btoa()`).
  - Previne cliques duplicados e exibe feedback inline de carregamento (*"Enviando..."*) ou erro recuperável.

---

## 4. Estratégia de Testes (Automatizados e Manuais de UX/UI)

### 4.1. Testes Automatizados no CI e Localmente
- **Backend / Contrato Híbrido (Python — `pytest`):** [`tests/test_url_integration.py`](../tests/test_url_integration.py) executa baterias parametrizadas (`@pytest.mark.parametrize`) para Fast-Path, sinais moderados, matriz Noisy-OR e Cache Hits no MongoDB (83 testes no total).
- **Extensão / Fluxos e UX (Node.js — `node --test`):** [`tests/test_extension.mjs`](../tests/test_extension.mjs) valida sem dependências externas:
  - Integridade do `manifest.json`, existência de todos os scripts/ícones declarados e ausência de ponteiros legados (`firebase`, `firestore`, `duckdns`).
  - Fluxos parametrizados de `background.js` (Fast-Path, `needs_content`, `safe`, erro de rede, limpeza de memória no `onRemoved`, onboarding no `onInstalled`, override de `apiEndpoint`).
  - Higienização de DOM e filtro de protocolos em `content.js`.
  - Fluxos de UX/UI em `popup.js` (LGPD ausente + botão de termos, renderização XAI protegida contra XSS, voto em URL Unicode e bloqueio em `chrome://`).
  - Fluxo de aceite/recusa em `welcome.js`.

```bash
# Rodar testes do backend + testes da extensão
PYTHONPATH=.:./runtime pytest tests/ -v
node --test tests/test_extension.mjs
```

### 4.2. Checklist de Testes Manuais Recomendados de UX/UI no Chrome
1. **Onboarding LGPD:** instalar extensão limpa → confirmar abertura automática de `welcome.html` → fechar a aba sem aceitar → abrir o popup e validar o botão **"Abrir Termos (LGPD)"** → aceitar e verificar o fechamento automático e habilitação do toggle.
2. **Contraste e Legibilidade (WCAG):** verificar legibilidade dos botões amarelos/verdes/vermelhos e da caixa `.reasons-box` tanto no tema claro quanto com zoom do sistema (125%/150%).
3. **Navegação por Teclado e Foco:** percorrer toggle, botões de ação e link *"Reportar como classificação incorreta"* usando apenas `Tab` e `Enter`/`Space`.
4. **Overflow e Layout com Múltiplos Motivos:** testar URL com 3 sinais simultâneos (ex.: `http://banco@185.20.10.5:8444/login`) e confirmar que os botões **"Voltar"** e **"Ignorar"** não ficam cortados nem sobrepostos.
5. **Isolamento entre Abas e Páginas Internas:** alternar rapidamente entre uma aba `chrome://extensions`, uma aba segura e uma aba `phishing`, confirmando que o estado e o badge de cada aba não vazam para outra.
6. **Degradação Graciosa (API Offline):** parar o contêiner da API e recarregar uma página — a navegação não deve travar e o badge deve voltar para o estado limpo/inativo.
