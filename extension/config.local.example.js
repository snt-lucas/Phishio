/*
 * Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
 * e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
 * Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.
 */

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
