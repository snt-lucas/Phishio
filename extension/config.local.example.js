/**
 * Modelo de configuração local da extensão Phishio.
 * NÃO coloque credenciais reais neste arquivo de exemplo.
 *
 * Para gerar o arquivo ignorado pelo Git (`extension/config.local.js`), execute:
 *   python scripts/generate_extension_config.py --env-file .env.prod
 */
globalThis.PhishioLocalConfig = Object.freeze({
  API_ENDPOINT: "https://<SEU-HOST>.<SUA-TAILNET>.ts.net",
  API_KEY: "<SUA_PHISHIO_API_KEY>",
});
