/*
 * Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
 * e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
 * Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.
 */

/** Script de background (Service Worker) atuando como API Gateway único para comunicação com a API (FastAPI + MongoDB). */
if (typeof importScripts === "function") {
  try {
    importScripts("config.local.js");
  } catch (_err) {
    // Opcional: config.local.js (gitignored) só existe quando gerado localmente/.env
  }
  importScripts("config.js");
}

/**
 * Persiste o veredito e os detalhes explicáveis (XAI) da análise para a aba atual.
 * @param {number} tabId - ID da aba analisada.
 * @param {Object} resultado - Resposta JSON da rota /check_url.
 */
async function salvarResultadoAnalise(tabId, resultado) {
  const analysis = {
    status: resultado.status,
    score: Number(resultado.score || 0),
    url_score: Number(resultado.url_score || 0),
    reasons: Array.isArray(resultado.reasons) ? resultado.reasons : [],
    updatedAt: Date.now(),
  };

  await chrome.storage.local.set({
    [`status_${tabId}`]: resultado.status,
    [`analysis_${tabId}`]: analysis,
  });
}

chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
  if (request.action === "analisarPagina") {
    chrome.storage.local.get(["protectionActive", "lgpdConsent"], (result) => {
      if (!result.lgpdConsent) {
        limparBadge(sender.tab.id);
        sendResponse({ needsContent: false, protectionActive: false });
        return;
      }

      if (result.protectionActive !== false) {
        verificarRapida(request.url, sender.tab.id, sendResponse);
      } else {
        limparBadge(sender.tab.id);
        sendResponse({ needsContent: false, protectionActive: false });
      }
    });
    return true;
  }

  if (request.action === "enviarDadosCompletos") {
    processarAnaliseCompleta(request.dados, sender.tab.id);
    return true;
  }

  if (request.action === "reportUrl") {
    enviarReporteParaAPI(request.url, request.vote).then((sucesso) => {
      if (sucesso) {
        chrome.storage.local.get(["totalAvaliacoes"], (res) => {
          let total = res.totalAvaliacoes || 0;
          chrome.storage.local.set({ totalAvaliacoes: total + 1 });
        });
      }
      sendResponse({ success: sucesso });
    });
    return true;
  }

  if (request.action === "registerConsent") {
    registrarConsentimentoNaAPI(request.versao_termos, request.user_agent).then(
      (resultado) => {
        sendResponse(resultado);
      },
    );
    return true;
  }
});

chrome.tabs.onRemoved.addListener((tabId) => {
  chrome.storage.local.remove([`status_${tabId}`, `analysis_${tabId}`]);
});

/**
 * Realiza a verificação rápida (Cache MongoDB + Fast-Path estrutural do UrlAnalyzer).
 * @param {string} url - A URL a ser verificada.
 * @param {number} tabId - O ID da aba respectiva para atualização visual.
 * @param {Function} sendResponse - Função callback para comunicar a extensão de content script.
 */
async function verificarRapida(url, tabId, sendResponse) {
  setAnalizandoStatus(tabId);
  try {
    const apiEndpoint = await PhishioConfig.getApiEndpoint();
    const headers = await PhishioConfig.buildHeaders();
    const response = await fetch(`${apiEndpoint}/check_url`, {
      method: "POST",
      headers,
      body: JSON.stringify({ url }),
    });
    if (!response.ok) {
      throw new Error(`Status HTTP inesperado: ${response.status}`);
    }

    const resultado = await response.json();

    if (
      resultado.status === "needs_content" ||
      resultado.status === "unknown"
    ) {
      if (
        (Array.isArray(resultado.reasons) && resultado.reasons.length > 0) ||
        Number(resultado.url_score || 0) > 0
      ) {
        await salvarResultadoAnalise(tabId, resultado);
      }
      sendResponse({ needsContent: true, protectionActive: true });
    } else {
      await salvarResultadoAnalise(tabId, resultado);
      atualizarInterface(resultado.status, tabId);
      sendResponse({ needsContent: false, protectionActive: true });
    }
  } catch (error) {
    console.error("Erro na verificação rápida:", error);
    limparBadge(tabId);
    sendResponse({ needsContent: false, protectionActive: true, error: true });
  }
}

/**
 * Processa a análise híbrida completa (DOM + UrlAnalyzer + Motor Vetorial TF-IDF).
 * @param {Object} dados - O objeto com o payload contendo URL, texto do DOM e conteúdo extraído.
 * @param {number} tabId - O ID da aba analisada.
 */
async function processarAnaliseCompleta(dados, tabId) {
  const controller = new AbortController();
  const timeoutId = setTimeout(
    () => controller.abort(),
    PhishioConfig.REQUEST_TIMEOUT_MS,
  );

  try {
    const apiEndpoint = await PhishioConfig.getApiEndpoint();
    const headers = await PhishioConfig.buildHeaders();
    const response = await fetch(`${apiEndpoint}/check_url`, {
      method: "POST",
      headers,
      body: JSON.stringify(dados),
      signal: controller.signal,
    });

    clearTimeout(timeoutId);
    if (response.ok) {
      const resultado = await response.json();
      await salvarResultadoAnalise(tabId, resultado);
      atualizarInterface(resultado.status, tabId);
    } else {
      console.error(`Falha no envio do DOM. Status HTTP: ${response.status}`);
      const errText = await response.text();
      console.error(`Detalhes: ${errText}`);
    }
  } catch (error) {
    clearTimeout(timeoutId);
    console.error(
      `Erro na análise (CORS, Payload Size ou Timeout) para ${dados.url}:`,
      error,
    );
  }
}

/**
 * Registra o aceite dos termos LGPD na API via Service Worker (API Gateway).
 * @param {string} [versaoTermos] - Versão dos termos aceitos.
 * @param {string} [userAgent] - User-Agent do navegador.
 * @returns {Promise<{success: boolean, status?: number, error?: string}>}
 */
async function registrarConsentimentoNaAPI(versaoTermos, userAgent) {
  try {
    const apiEndpoint = await PhishioConfig.getApiEndpoint();
    const headers = await PhishioConfig.buildHeaders();
    const response = await fetch(`${apiEndpoint}/registrar_consentimento`, {
      method: "POST",
      headers,
      body: JSON.stringify({
        versao_termos: versaoTermos || PhishioConfig.TERMS_VERSION,
        user_agent: userAgent || "Desconhecido",
      }),
    });
    if (!response.ok) {
      return { success: false, status: response.status };
    }
    return { success: true };
  } catch (error) {
    return { success: false, error: error.message };
  }
}

/**
 * Altera os visuais da extensão para indicar que o site da aba atual está sob análise ativa (ícone cinza neutro).
 * @param {number} tabId - O ID da aba.
 */
function setAnalizandoStatus(tabId) {
  chrome.action.setBadgeBackgroundColor({ tabId: tabId, color: "#808080" });
  chrome.action.setBadgeText({ tabId: tabId, text: "..." });

  chrome.action.setIcon({
    tabId: tabId,
    path: {
      16: "icons/shield-inactive-16.png",
      32: "icons/shield-inactive-32.png",
      48: "icons/shield-inactive-48.png",
      128: "icons/shield-inactive-128.png",
    },
  });
}

/**
 * Dispara a solicitação de reporte (crowdsourcing) feita pelo usuário ao endpoint de reputação colaborativa.
 * @param {string} url - A URL avaliada pelo usuário.
 * @param {number} vote - O voto do usuário sobre a índole da página (1 = ameaça, -1 = íntegro).
 * @returns {Promise<boolean>} Sucesso da transação.
 */
async function enviarReporteParaAPI(url, vote) {
  try {
    const apiEndpoint = await PhishioConfig.getApiEndpoint();
    const headers = await PhishioConfig.buildHeaders();
    const response = await fetch(`${apiEndpoint}/reportar_url`, {
      method: "POST",
      headers,
      body: JSON.stringify({ url, voto: vote }),
    });
    return response.ok;
  } catch (error) {
    return false;
  }
}

/**
 * Responsável por rotear os resultados da API, refletindo os diferentes ícones e cores conforme a gravidade.
 * @param {string} status - O status de severidade provido pelo sistema ('phishing', 'suspect', 'safe').
 * @param {number} tabId - A aba afetada pela mudança visual.
 */
function atualizarInterface(status, tabId) {
  let iconPaths = {
    16: "icons/shield-inactive-16.png",
    32: "icons/shield-inactive-32.png",
    48: "icons/shield-inactive-48.png",
    128: "icons/shield-inactive-128.png",
  };
  let badgeText = "";
  let badgeColor = "#757575";

  if (status === "phishing") {
    iconPaths = {
      16: "icons/shield-danger-16.png",
      32: "icons/shield-danger-32.png",
      48: "icons/shield-danger-48.png",
      128: "icons/shield-danger-128.png",
    };
    badgeText = "X";
    badgeColor = "#F04646";
  } else if (status === "suspect" || status === "suspicious") {
    iconPaths = {
      16: "icons/shield-warning-16.png",
      32: "icons/shield-warning-32.png",
      48: "icons/shield-warning-48.png",
      128: "icons/shield-warning-128.png",
    };
    badgeText = "!";
    badgeColor = "#F7E96D";
  } else if (status === "safe" || status === "secure") {
    iconPaths = {
      16: "icons/shield-safe-16.png",
      32: "icons/shield-safe-32.png",
      48: "icons/shield-safe-48.png",
      128: "icons/shield-safe-128.png",
    };
  }

  chrome.action.setIcon({ tabId: tabId, path: iconPaths });
  chrome.action.setBadgeText({ tabId: tabId, text: badgeText });
  chrome.action.setBadgeBackgroundColor({ tabId: tabId, color: badgeColor });
}

/**
 * Restabelece a limpeza de elementos flutuantes (badge e ícone) para seu estado inativo.
 * @param {number} tabId - O ID da aba.
 */
function limparBadge(tabId) {
  chrome.action.setBadgeText({ tabId: tabId, text: "" });
  chrome.action.setIcon({
    tabId: tabId,
    path: {
      16: "icons/shield-inactive-16.png",
      32: "icons/shield-inactive-32.png",
      48: "icons/shield-inactive-48.png",
      128: "icons/shield-inactive-128.png",
    },
  });
}

/**
 * Gatilho de instalação e atualização utilizado para forçar a renderização da interface inicial de aceite LGPD (welcome.html).
 */
chrome.runtime.onInstalled.addListener((details) => {
  if (details.reason === "install" || details.reason === "update") {
    chrome.storage.local.get(["lgpdConsent", "protectionActive"], (result) => {
      if (result.lgpdConsent === undefined) {
        chrome.storage.local.set({
          lgpdConsent: false,
          protectionActive: false,
        });
        chrome.tabs.create({ url: "welcome.html" });
      }
    });
  }
});
