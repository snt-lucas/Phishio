/*
 * Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
 * e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
 * Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.
 */

/**
 * Módulo centralizado e imutável de configurações da extensão Phishio (Single Source of Truth).
 * Carregado pelo Service Worker via importScripts("config.js").
 *
 * Precedência de resolução em runtime:
 *   1. Override dinâmico em chrome.storage.local ("apiEndpoint" / "apiKey")
 *   2. Configuração local gerada fora do Git (extension/config.local.js -> globalThis.PhishioLocalConfig)
 *   3. Padrões seguros de fallback abaixo (sem credenciais nem hostnames privados versionados)
 */
const PhishioConfig = Object.freeze({
  DEFAULT_API_ENDPOINT: "http://localhost:8000",
  DEFAULT_API_KEY: "",
  TERMS_VERSION: "v1.0",
  REQUEST_TIMEOUT_MS: 15000,

  /**
   * Obtém o endpoint ativo da API (storage local > config.local.js > fallback padrão).
   * @returns {Promise<string>} URL base da API sem barra final.
   */
  async getApiEndpoint() {
    return new Promise((resolve) => {
      chrome.storage.local.get(["apiEndpoint"], (result) => {
        const stored =
          typeof result?.apiEndpoint === "string"
            ? result.apiEndpoint.trim()
            : "";
        const localEndpoint =
          typeof globalThis.PhishioLocalConfig?.API_ENDPOINT === "string"
            ? globalThis.PhishioLocalConfig.API_ENDPOINT.trim()
            : "";
        const base =
          stored || localEndpoint || PhishioConfig.DEFAULT_API_ENDPOINT;
        resolve(base.replace(/\/+$/, ""));
      });
    });
  },

  /**
   * Obtém a API Key ativa (storage local > config.local.js > fallback vazio).
   * @returns {Promise<string>} Chave da API ou string vazia quando não configurada.
   */
  async getApiKey() {
    return new Promise((resolve) => {
      chrome.storage.local.get(["apiKey"], (result) => {
        const stored =
          typeof result?.apiKey === "string" ? result.apiKey.trim() : "";
        const localKey =
          typeof globalThis.PhishioLocalConfig?.API_KEY === "string"
            ? globalThis.PhishioLocalConfig.API_KEY.trim()
            : "";
        resolve(stored || localKey || PhishioConfig.DEFAULT_API_KEY);
      });
    });
  },

  /**
   * Monta os cabeçalhos HTTP JSON incluindo X-API-Key quando configurada.
   * @returns {Promise<Record<string, string>>} Cabeçalhos da requisição.
   */
  async buildHeaders() {
    const headers = { "Content-Type": "application/json" };
    const apiKey = await PhishioConfig.getApiKey();
    if (apiKey) {
      headers["X-API-Key"] = apiKey;
    }
    return headers;
  },
});

globalThis.PhishioConfig = PhishioConfig;
