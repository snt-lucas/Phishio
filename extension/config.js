/**
 * Módulo centralizado e imutável de configurações da extensão Phishio (Single Source of Truth).
 * Carregado pelo Service Worker via importScripts("config.js").
 */
const PhishioConfig = Object.freeze({
  /**
   * Endpoint padrão da API de produção.
   * O servidor local (localhost:8000) é exposto através de proxy reverso HTTPS
   * (https://desktop-3g6tb06.tail6d66e2.ts.net/) para garantir validação TLS/HTTPS
   * nas requisições da extensão.
   * Para ambiente local de desenvolvimento (Docker), sobrescreva via
   * chrome.storage.local ("apiEndpoint") para "http://localhost:8001".
   */
  DEFAULT_API_ENDPOINT: "https://desktop-3g6tb06.tail6d66e2.ts.net/",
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
