/**
 * Módulo centralizado e imutável de configurações da extensão Phishio (Single Source of Truth).
 * Carregado pelo Service Worker via importScripts("config.js").
 */
const PhishioConfig = Object.freeze({
  // Em ambiente local de desenvolvimento (Docker), sobrescreva via chrome.storage.local ("apiEndpoint") para "http://localhost:8001".
  DEFAULT_API_ENDPOINT: "http://localhost:8000",
  TERMS_VERSION: "v1.0",
  REQUEST_TIMEOUT_MS: 15000,

  /**
   * Obtém o endpoint ativo da API, permitindo override dinâmico em chrome.storage.local.
   * @returns {Promise<string>} URL base da API sem barra final.
   */
  async getApiEndpoint() {
    return new Promise((resolve) => {
      chrome.storage.local.get(["apiEndpoint"], (result) => {
        const configured =
          typeof result?.apiEndpoint === "string"
            ? result.apiEndpoint.trim()
            : "";
        const base = configured || PhishioConfig.DEFAULT_API_ENDPOINT;
        resolve(base.replace(/\/+$/, ""));
      });
    });
  },
});

globalThis.PhishioConfig = PhishioConfig;
