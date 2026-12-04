/*
 * Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
 * e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
 * Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.
 */

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const EXT_DIR = path.resolve(__dirname, "..", "extension");

function readExt(file) {
  return fs.readFileSync(path.join(EXT_DIR, file), "utf-8");
}

function createChromeMock(initialStorage = {}, activeTab = { id: 10, url: "https://example.com" }) {
  const storage = { ...initialStorage };
  const messageListeners = [];
  const installedListeners = [];
  const removedListeners = [];
  const calls = {
    icons: [],
    badges: [],
    badgeColors: [],
    createdTabs: [],
    updatedTabs: [],
    reloadedTabs: [],
    goBackTabs: [],
    sentMessages: [],
    uninstallCalls: 0,
  };

  const chrome = {
    runtime: {
      lastError: null,
      onMessage: {
        addListener(fn) {
          messageListeners.push(fn);
        },
      },
      onInstalled: {
        addListener(fn) {
          installedListeners.push(fn);
        },
      },
      sendMessage(msg, cb) {
        calls.sentMessages.push(msg);
        if (chrome._onSendMessage) {
          chrome._onSendMessage(msg, cb);
        } else if (cb) {
          cb({ success: true });
        }
      },
    },
    storage: {
      local: {
        get(keys, cb) {
          const out = {};
          const keyList = Array.isArray(keys) ? keys : [keys];
          for (const k of keyList) {
            if (Object.prototype.hasOwnProperty.call(storage, k)) {
              out[k] = storage[k];
            }
          }
          if (cb) cb(out);
          return Promise.resolve(out);
        },
        set(obj, cb) {
          Object.assign(storage, obj);
          if (cb) cb();
          return Promise.resolve();
        },
        remove(keys, cb) {
          const keyList = Array.isArray(keys) ? keys : [keys];
          for (const k of keyList) {
            delete storage[k];
          }
          if (cb) cb();
          return Promise.resolve();
        },
      },
    },
    tabs: {
      onRemoved: {
        addListener(fn) {
          removedListeners.push(fn);
        },
      },
      query(_queryInfo, cb) {
        cb(activeTab ? [activeTab] : []);
      },
      create(opts) {
        calls.createdTabs.push(opts);
      },
      update(tabId, opts) {
        calls.updatedTabs.push({ tabId, opts });
      },
      reload(tabId) {
        calls.reloadedTabs.push(tabId);
      },
      goBack(tabId, cb) {
        calls.goBackTabs.push(tabId);
        if (cb) cb();
      },
    },
    action: {
      setIcon(data) {
        calls.icons.push(data);
      },
      setBadgeText(data) {
        calls.badges.push(data);
      },
      setBadgeBackgroundColor(data) {
        calls.badgeColors.push(data);
      },
    },
    management: {
      uninstallSelf(_opts, cb) {
        calls.uninstallCalls += 1;
        if (cb) cb();
      },
    },
  };

  return {
    chrome,
    storage,
    calls,
    messageListeners,
    installedListeners,
    removedListeners,
  };
}

class MockElement {
  constructor(tagName = "div", id = "", className = "") {
    this.tagName = tagName.toUpperCase();
    this.id = id;
    this.className = className;
    this.children = [];
    this.parentNode = null;
    this.style = {};
    this.disabled = false;
    this.checked = false;
    this._textContent = "";
    this._innerHTML = "";
    this.listeners = {};
    this.onclick = null;
  }

  set textContent(val) {
    this._textContent = String(val ?? "");
  }

  get textContent() {
    if (this.children.length > 0 && !this._textContent) {
      return this.children.map((c) => c.textContent).join(" ");
    }
    return this._textContent;
  }

  set innerHTML(html) {
    this._innerHTML = String(html ?? "");
    this.children = [];
    this._textContent = "";
    const tokenRegex = /<(\/?)([a-z0-9]+)([^>]*?)(\/?)>/gi;
    const stack = [this];
    let lastIdx = 0;
    let match;
    while ((match = tokenRegex.exec(this._innerHTML)) !== null) {
      const textChunk = this._innerHTML
        .slice(lastIdx, match.index)
        .replace(/\s+/g, " ")
        .trim();
      if (textChunk) {
        const cur = stack[stack.length - 1];
        cur._textContent = cur._textContent
          ? `${cur._textContent} ${textChunk}`
          : textChunk;
      }
      lastIdx = tokenRegex.lastIndex;
      const isClose = match[1] === "/";
      const tag = match[2].toLowerCase();
      const attrs = match[3] || "";
      const selfClosing =
        match[4] === "/" || ["img", "br", "hr", "input"].includes(tag);
      if (isClose) {
        if (stack.length > 1) stack.pop();
      } else {
        const idMatch = attrs.match(/\bid="([^"]+)"/i);
        const classMatch = attrs.match(/\bclass="([^"]+)"/i);
        const child = new MockElement(
          tag,
          idMatch ? idMatch[1] : "",
          classMatch ? classMatch[1] : "",
        );
        stack[stack.length - 1].appendChild(child);
        if (!selfClosing) stack.push(child);
      }
    }
  }

  get innerHTML() {
    return this._innerHTML;
  }

  addEventListener(event, fn) {
    if (!this.listeners[event]) this.listeners[event] = [];
    this.listeners[event].push(fn);
  }

  appendChild(el) {
    el.parentNode = this;
    this.children.push(el);
    return el;
  }

  prepend(el) {
    el.parentNode = this;
    this.children.unshift(el);
    return el;
  }

  insertBefore(newNode, refNode) {
    newNode.parentNode = this;
    const idx = this.children.indexOf(refNode);
    if (idx === -1) {
      this.children.push(newNode);
    } else {
      this.children.splice(idx, 0, newNode);
    }
    return newNode;
  }

  remove() {
    if (this.parentNode) {
      this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
      this.parentNode = null;
    }
  }

  _walk(pred) {
    const out = [];
    for (const c of this.children) {
      if (pred(c)) out.push(c);
      out.push(...c._walk(pred));
    }
    return out;
  }

  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }

  querySelectorAll(selector) {
    if (selector.startsWith("#")) {
      const targetId = selector.slice(1);
      return this._walk((el) => el.id === targetId);
    }
    if (selector.startsWith(".")) {
      const targetClass = selector.slice(1);
      return this._walk((el) =>
        el.className.split(/\s+/).includes(targetClass),
      );
    }
    const targetTag = selector.toUpperCase();
    return this._walk((el) => el.tagName === targetTag);
  }
}

function createPopupDom() {
  const root = new MockElement("body");
  const ids = {
    "protection-toggle": new MockElement("input", "protection-toggle"),
    "main-icon": new MockElement("img", "main-icon"),
    "status-badge": new MockElement("div", "status-badge"),
    "info-box": new MockElement("div", "info-box"),
    "box-title": new MockElement("h3", "box-title"),
    "inner-content": new MockElement("div", "inner-content"),
    "content-area": new MockElement("main", "content-area"),
  };
  Object.values(ids).forEach((el) => root.appendChild(el));

  const docListeners = {};
  const document = {
    addEventListener(evt, fn) {
      if (!docListeners[evt]) docListeners[evt] = [];
      docListeners[evt].push(fn);
    },
    createElement(tag) {
      return new MockElement(tag);
    },
    getElementById(id) {
      if (ids[id]) return ids[id];
      return root._walk((el) => el.id === id)[0] || null;
    },
    querySelectorAll(sel) {
      return root.querySelectorAll(sel);
    },
    querySelector(sel) {
      return root.querySelector(sel);
    },
  };

  return { document, ids, docListeners, root };
}

test("manifest.json e scripts da extensão: integridade estrutural e zero referências legadas", async () => {
  const manifest = JSON.parse(readExt("manifest.json"));
  assert.equal(manifest.manifest_version, 3);
  assert.equal(manifest.action.default_popup, "popup.html");
  assert.ok(fs.existsSync(path.join(EXT_DIR, manifest.background.service_worker)));
  for (const cs of manifest.content_scripts) {
    for (const jsFile of cs.js) {
      assert.ok(fs.existsSync(path.join(EXT_DIR, jsFile)));
    }
  }
  for (const iconPath of Object.values(manifest.icons)) {
    assert.ok(fs.existsSync(path.join(EXT_DIR, iconPath)));
  }

  assert.ok(fs.existsSync(path.join(EXT_DIR, "config.js")));
  assert.ok(fs.existsSync(path.join(EXT_DIR, "config.local.example.js")));
  const cfgCtx = vm.createContext({ chrome: createChromeMock().chrome });
  vm.runInContext(readExt("config.js"), cfgCtx);
  assert.equal(Object.isFrozen(cfgCtx.PhishioConfig), true);
  assert.equal(cfgCtx.PhishioConfig.DEFAULT_API_ENDPOINT, "http://localhost:8000");
  assert.equal(cfgCtx.PhishioConfig.DEFAULT_API_KEY, "");
  assert.equal(
    await cfgCtx.PhishioConfig.getApiEndpoint(),
    "http://localhost:8000",
  );
  assert.equal(await cfgCtx.PhishioConfig.getApiKey(), "");
  assert.deepEqual({ ...(await cfgCtx.PhishioConfig.buildHeaders()) }, {
    "Content-Type": "application/json",
  });

  // Precedência: chrome.storage.local > PhishioLocalConfig > padrão
  const localCfgCtx = vm.createContext({
    chrome: createChromeMock().chrome,
    PhishioLocalConfig: {
      API_ENDPOINT: "https://api.example.test/",
      API_KEY: "local-secret-key",
    },
  });
  vm.runInContext(readExt("config.js"), localCfgCtx);
  assert.equal(
    await localCfgCtx.PhishioConfig.getApiEndpoint(),
    "https://api.example.test",
  );
  assert.equal(await localCfgCtx.PhishioConfig.getApiKey(), "local-secret-key");
  assert.deepEqual({ ...(await localCfgCtx.PhishioConfig.buildHeaders()) }, {
    "Content-Type": "application/json",
    "X-API-Key": "local-secret-key",
  });

  const overrideCfgCtx = vm.createContext({
    chrome: createChromeMock({
      apiEndpoint: "http://localhost:8001/",
      apiKey: "storage-override-key",
    }).chrome,
    PhishioLocalConfig: {
      API_ENDPOINT: "https://api.example.test/",
      API_KEY: "local-secret-key",
    },
  });
  vm.runInContext(readExt("config.js"), overrideCfgCtx);
  assert.equal(
    await overrideCfgCtx.PhishioConfig.getApiEndpoint(),
    "http://localhost:8001",
  );
  assert.equal(
    await overrideCfgCtx.PhishioConfig.getApiKey(),
    "storage-override-key",
  );

  const cfgSrc = readExt("config.js");
  assert.equal(
    /\.ts\.net/i.test(cfgSrc),
    false,
    "config.js não deve conter hostname real do Tailscale",
  );

  for (const jsFile of ["background.js", "content.js", "popup.js", "welcome.js"]) {
    const src = readExt(jsFile);
    assert.equal(/firebase|firestore|duckdns/i.test(src), false, `${jsFile} ainda contém referência legada`);
    assert.equal(/DEFAULT_API_ENDPOINT|http:\/\/localhost|\.ts\.net/i.test(src), false, `${jsFile} duplica endpoint fora de config.js`);
  }

  for (const uiFile of ["content.js", "popup.js", "welcome.js"]) {
    const src = readExt(uiFile);
    assert.equal(/\bfetch\s*\(/i.test(src), false, `${uiFile} não deve chamar fetch() diretamente (use API Gateway em background.js)`);
  }
});

test("background.js: verificarRapida e processarAnaliseCompleta parametrizados", async () => {
  const cases = [
    {
      name: "Fast-Path phishing do UrlAnalyzer bloqueia sem pedir DOM e salva reasons",
      apiResponse: {
        status: "phishing",
        score: 0.9,
        url_score: 0.9,
        reasons: ["Acesso via IP direto.", "Ofuscação com @."],
      },
      expectedNeedsContent: false,
      expectedBadge: "X",
      expectedIconFragment: "shield-danger",
    },
    {
      name: "needs_content com sinal moderado solicita DOM e salva análise preliminar",
      apiResponse: {
        status: "needs_content",
        score: 0.35,
        url_score: 0.35,
        reasons: ["Uso de codificação Punycode."],
      },
      expectedNeedsContent: true,
      expectedBadge: "...",
      expectedIconFragment: "shield-inactive",
    },
    {
      name: "Cache HIT safe atualiza badge/ícone sem pedir DOM",
      apiResponse: {
        status: "safe",
        score: 0.0,
        url_score: 0.0,
        reasons: [],
      },
      expectedNeedsContent: false,
      expectedBadge: "",
      expectedIconFragment: "shield-safe",
    },
  ];

  for (const tc of cases) {
    const mock = createChromeMock({
      lgpdConsent: true,
      protectionActive: true,
      apiEndpoint: "http://localhost:8001/",
    });
    const fetchCalls = [];
    const context = vm.createContext({
      chrome: mock.chrome,
      importScripts: (file) => {
        if (file === "config.local.js") throw new Error("config.local.js ignorado em teste isolado");
        vm.runInContext(readExt(file), context);
      },
      fetch: async (url, opts) => {
        fetchCalls.push({ url, opts });
        return { ok: true, status: 200, json: async () => tc.apiResponse };
      },
      console,
      AbortController,
      setTimeout,
      clearTimeout,
    });
    vm.runInContext(readExt("background.js"), context);

    const response = await new Promise((resolve) => {
      mock.messageListeners[0](
        { action: "analisarPagina", url: "https://teste.com" },
        { tab: { id: 42 } },
        resolve,
      );
    });

    assert.equal(fetchCalls[0].url, "http://localhost:8001/check_url", tc.name);
    assert.equal(response.needsContent, tc.expectedNeedsContent, tc.name);
    assert.equal(mock.storage.analysis_42.reasons.length, tc.apiResponse.reasons.length, tc.name);
    const lastBadge = mock.calls.badges[mock.calls.badges.length - 1];
    assert.equal(lastBadge.text, tc.expectedBadge, tc.name);
    const lastIcon = mock.calls.icons[mock.calls.icons.length - 1];
    assert.ok(lastIcon.path[16].includes(tc.expectedIconFragment), tc.name);
  }
});

test("background.js: erro de rede não dispara envio de DOM, onRemoved limpa análise e onInstalled abre welcome.html", async () => {
  const mock = createChromeMock({
    lgpdConsent: true,
    protectionActive: true,
    status_7: "phishing",
    analysis_7: { status: "phishing", reasons: ["Motivo"] },
  });
  const context = vm.createContext({
    chrome: mock.chrome,
    importScripts: (file) => {
      if (file === "config.local.js") throw new Error("config.local.js ignorado em teste isolado");
      vm.runInContext(readExt(file), context);
    },
    fetch: async () => {
      throw new Error("Connection refused");
    },
    console: { ...console, error: () => {} },
    AbortController,
    setTimeout,
    clearTimeout,
  });
  vm.runInContext(readExt("background.js"), context);

  const res = await new Promise((resolve) => {
    mock.messageListeners[0](
      { action: "analisarPagina", url: "https://site.com" },
      { tab: { id: 99 } },
      resolve,
    );
  });
  assert.equal(res.needsContent, false);
  assert.equal(res.error, true);

  mock.removedListeners[0](7);
  assert.equal(mock.storage.status_7, undefined);
  assert.equal(mock.storage.analysis_7, undefined);

  delete mock.storage.lgpdConsent;
  mock.installedListeners[0]({ reason: "install" });
  assert.equal(mock.calls.createdTabs[0].url, "welcome.html");
});

test("content.js: filtra protocolos inválidos e só envia DOM higienizado quando needsContent=true", async () => {
  const cases = [
    { href: "chrome://extensions", handshakeResponse: { needsContent: true }, shouldSendDom: false },
    { href: "about:blank", handshakeResponse: { needsContent: true }, shouldSendDom: false },
    { href: "https://phish.com", handshakeResponse: { needsContent: false }, shouldSendDom: false },
    { href: "https://site.com/login", handshakeResponse: { needsContent: true }, shouldSendDom: true },
  ];

  for (const tc of cases) {
    const mock = createChromeMock();
    let removedCount = 0;
    mock.chrome._onSendMessage = (msg, cb) => {
      if (msg.action === "analisarPagina") cb(tc.handshakeResponse);
    };

    const documentMock = {
      body: { innerText: "Texto visível do login" },
      documentElement: {
        cloneNode() {
          return {
            querySelectorAll(sel) {
              assert.ok(sel.includes("script"));
              return [{ remove: () => { removedCount += 1; } }];
            },
            outerHTML: "<html><body>Texto visível</body></html>",
          };
        },
      },
    };

    const context = vm.createContext({
      window: { location: { href: tc.href } },
      document: documentMock,
      chrome: mock.chrome,
      console,
      setTimeout,
      clearTimeout,
    });
    vm.runInContext(readExt("content.js"), context);
    await new Promise((r) => setTimeout(r, 10));

    const domMsg = mock.calls.sentMessages.find((m) => m.action === "enviarDadosCompletos");
    if (tc.shouldSendDom) {
      assert.ok(domMsg, `Esperava envio de DOM para ${tc.href}`);
      assert.equal(removedCount, 1);
      assert.equal(domMsg.dados.content, "Texto visível do login");
    } else {
      assert.equal(domMsg, undefined, `Não deveria enviar DOM para ${tc.href}`);
    }
  }
});

test("popup.js (UX/UI): fluxos de LGPD, estados visuais, XAI seguro contra XSS e reporte em URL Unicode", async () => {
  // 1. Sem aceite LGPD: toggle desabilitado + botão para abrir welcome.html
  {
    const mock = createChromeMock({ lgpdConsent: false, protectionActive: false });
    const dom = createPopupDom();
    vm.runInContext(
      readExt("popup.js"),
      vm.createContext({
        document: dom.document,
        chrome: mock.chrome,
        window: { close: () => {} },
        encodeURIComponent,
        console,
      }),
    );
    dom.docListeners.DOMContentLoaded[0]();
    assert.equal(dom.ids["protection-toggle"].disabled, true);
    assert.equal(dom.ids["status-badge"].textContent, "Aceite os Termos (LGPD) para usar");
    const lgpdBtn = dom.document.getElementById("open-lgpd-btn");
    assert.ok(lgpdBtn);
    lgpdBtn.onclick();
    assert.equal(mock.calls.createdTabs[0].url, "welcome.html");
  }

  // 2. Estado phishing com XAI contendo payload XSS (deve usar textContent puro) + reporte Unicode
  {
    const unicodeUrl = "https://göogle.com/auth";
    const mock = createChromeMock(
      {
        lgpdConsent: true,
        protectionActive: true,
        status_10: "phishing",
        analysis_10: {
          status: "phishing",
          score: 0.9,
          url_score: 0.9,
          reasons: ["<img src=x onerror=alert(1)>", "Uso de IP direto."],
        },
      },
      { id: 10, url: unicodeUrl },
    );
    const dom = createPopupDom();
    vm.runInContext(
      readExt("popup.js"),
      vm.createContext({
        document: dom.document,
        chrome: mock.chrome,
        window: { close: () => {} },
        encodeURIComponent,
        console,
      }),
    );
    dom.docListeners.DOMContentLoaded[0]();

    const reasonsList = dom.ids["inner-content"].querySelector(".reasons-list");
    assert.ok(reasonsList);
    assert.equal(reasonsList.children.length, 2);
    assert.equal(reasonsList.children[0].textContent, "<img src=x onerror=alert(1)>");
    assert.equal(reasonsList.children[0].children.length, 0);

    // Navega para feedback e reporta URL Unicode (antes quebrava no btoa)
    dom.document.getElementById("false-positive-link").onclick({ preventDefault: () => {} });
    const fakeBtn = dom.document.getElementById("report-fake-btn");
    assert.ok(fakeBtn);
    fakeBtn.onclick({ currentTarget: fakeBtn });

    assert.equal(mock.calls.sentMessages[0].action, "reportUrl");
    assert.equal(mock.storage[`voted_${encodeURIComponent(unicodeUrl)}`], true);
  }

  // 3. Bloqueio de reporte em página interna chrome://
  {
    const mock = createChromeMock(
      { lgpdConsent: true, protectionActive: true, status_10: "safe" },
      { id: 10, url: "chrome://extensions" },
    );
    const dom = createPopupDom();
    vm.runInContext(
      readExt("popup.js"),
      vm.createContext({
        document: dom.document,
        chrome: mock.chrome,
        window: { close: () => {} },
        encodeURIComponent,
        console,
      }),
    );
    dom.docListeners.DOMContentLoaded[0]();
    dom.document.getElementById("go-to-feedback").onclick();
    const fakeBtn = dom.document.getElementById("report-fake-btn");
    fakeBtn.onclick({ currentTarget: fakeBtn });

    assert.equal(mock.calls.sentMessages.length, 0);
    assert.ok(dom.document.getElementById("phishio-inline-error").textContent.includes("páginas internas"));
  }
});

test("background.js: action registerConsent (API Gateway) parametrizado", async () => {
  const cases = [
    {
      name: "sucesso 200 com endpoint padrão de config.js e TERMS_VERSION sem X-API-Key",
      storage: {},
      fetchImpl: async (url, opts) => ({
        ok: true,
        status: 200,
        _url: url,
        _opts: opts,
      }),
      expectedUrl: "http://localhost:8000/registrar_consentimento",
      expectedApiKey: undefined,
      expectedSuccess: true,
    },
    {
      name: "sucesso 200 com override de apiEndpoint e apiKey injeta X-API-Key",
      storage: { apiEndpoint: "http://localhost:8001/", apiKey: "minha-chave-api" },
      fetchImpl: async () => ({ ok: true, status: 200 }),
      expectedUrl: "http://localhost:8001/registrar_consentimento",
      expectedApiKey: "minha-chave-api",
      expectedSuccess: true,
    },
    {
      name: "erro HTTP 503 retorna success=false e status",
      storage: {},
      fetchImpl: async () => ({ ok: false, status: 503 }),
      expectedUrl: "http://localhost:8000/registrar_consentimento",
      expectedApiKey: undefined,
      expectedSuccess: false,
      expectedStatus: 503,
    },
    {
      name: "erro de rede retorna success=false e error",
      storage: {},
      fetchImpl: async () => {
        throw new Error("Network down");
      },
      expectedUrl: "http://localhost:8000/registrar_consentimento",
      expectedApiKey: undefined,
      expectedSuccess: false,
      expectedError: "Network down",
    },
  ];

  for (const tc of cases) {
    const mock = createChromeMock(tc.storage);
    const fetchCalls = [];
    const context = vm.createContext({
      chrome: mock.chrome,
      importScripts: (file) => {
        if (file === "config.local.js") throw new Error("config.local.js ignorado em teste isolado");
        vm.runInContext(readExt(file), context);
      },
      fetch: async (url, opts) => {
        fetchCalls.push({ url, opts });
        return tc.fetchImpl(url, opts);
      },
      console,
      AbortController,
      setTimeout,
      clearTimeout,
    });
    vm.runInContext(readExt("background.js"), context);

    const response = await new Promise((resolve) => {
      mock.messageListeners[0](
        { action: "registerConsent", user_agent: "PhishioTestUA" },
        {},
        resolve,
      );
    });

    assert.equal(fetchCalls[0].url, tc.expectedUrl, tc.name);
    assert.equal(fetchCalls[0].opts.headers["X-API-Key"], tc.expectedApiKey, tc.name);
    const body = JSON.parse(fetchCalls[0].opts.body);
    assert.equal(body.versao_termos, "v1.0", tc.name);
    assert.equal(body.user_agent, "PhishioTestUA", tc.name);
    assert.equal(response.success, tc.expectedSuccess, tc.name);
    if (tc.expectedStatus !== undefined) {
      assert.equal(response.status, tc.expectedStatus, tc.name);
    }
    if (tc.expectedError !== undefined) {
      assert.equal(response.error, tc.expectedError, tc.name);
    }
  }
});

test("background.js: envia X-API-Key de PhishioLocalConfig em check_url e reportar_url", async () => {
  const mock = createChromeMock({
    lgpdConsent: true,
    protectionActive: true,
  });
  const fetchCalls = [];
  const context = vm.createContext({
    chrome: mock.chrome,
    importScripts: (file) => {
      if (file === "config.local.js") {
        vm.runInContext(
          'globalThis.PhishioLocalConfig = Object.freeze({ API_ENDPOINT: "https://api.example.test", API_KEY: "chave-prod-local" });',
          context,
        );
        return;
      }
      vm.runInContext(readExt(file), context);
    },
    fetch: async (url, opts) => {
      fetchCalls.push({ url, opts });
      return {
        ok: true,
        status: 200,
        json: async () => ({ status: "safe", score: 0, url_score: 0, reasons: [] }),
      };
    },
    console,
    AbortController,
    setTimeout,
    clearTimeout,
  });
  vm.runInContext(readExt("background.js"), context);

  await new Promise((resolve) => {
    mock.messageListeners[0](
      { action: "analisarPagina", url: "https://example.com" },
      { tab: { id: 15 } },
      resolve,
    );
  });

  await new Promise((resolve) => {
    mock.messageListeners[0](
      { action: "reportUrl", url: "https://example.com", vote: 1 },
      { tab: { id: 15 } },
      resolve,
    );
  });

  assert.equal(fetchCalls[0].url, "https://api.example.test/check_url");
  assert.equal(fetchCalls[0].opts.headers["X-API-Key"], "chave-prod-local");
  assert.equal(fetchCalls[1].url, "https://api.example.test/reportar_url");
  assert.equal(fetchCalls[1].opts.headers["X-API-Key"], "chave-prod-local");
});

test("welcome.js: aceite delega registerConsent via message passing, trata erro e recusa aciona uninstallSelf", async () => {
  // 1. Fluxo de sucesso via API Gateway (sem fetch direto no contexto)
  {
    const mock = createChromeMock();
    mock.chrome._onSendMessage = (msg, cb) => {
      if (msg.action === "registerConsent") cb({ success: true });
    };
    const btnAgree = new MockElement("button", "btn-agree");
    const btnDecline = new MockElement("button", "btn-decline");
    const container = new MockElement("div", "", "container");
    const docListeners = {};
    let closed = false;

    vm.runInContext(
      readExt("welcome.js"),
      vm.createContext({
        document: {
          addEventListener(evt, fn) {
            if (!docListeners[evt]) docListeners[evt] = [];
            docListeners[evt].push(fn);
          },
          getElementById(id) {
            return id === "btn-agree" ? btnAgree : btnDecline;
          },
          querySelector() {
            return container;
          },
        },
        chrome: mock.chrome,
        navigator: { userAgent: "PhishioTestUA" },
        alert: () => {},
        window: { close: () => { closed = true; } },
        setTimeout: (fn) => fn(),
        console,
      }),
    );

    docListeners.DOMContentLoaded[0]();
    btnAgree.listeners.click[0]({ preventDefault: () => {} });

    assert.equal(mock.calls.sentMessages[0].action, "registerConsent");
    assert.equal(mock.calls.sentMessages[0].user_agent, "PhishioTestUA");
    assert.equal(mock.storage.lgpdConsent, true);
    assert.equal(mock.storage.protectionActive, true);
    assert.equal(closed, true);

    btnDecline.listeners.click[0]({ preventDefault: () => {} });
    assert.equal(mock.calls.uninstallCalls, 1);
  }

  // 2. Fluxo de falha do gateway reabilita botão e alerta usuário
  {
    const mock = createChromeMock();
    mock.chrome._onSendMessage = (_msg, cb) => cb({ success: false, status: 503 });
    const btnAgree = new MockElement("button", "btn-agree");
    btnAgree.innerHTML = "Li, concordo";
    const btnDecline = new MockElement("button", "btn-decline");
    const container = new MockElement("div", "", "container");
    const docListeners = {};
    const alerts = [];

    vm.runInContext(
      readExt("welcome.js"),
      vm.createContext({
        document: {
          addEventListener(evt, fn) {
            if (!docListeners[evt]) docListeners[evt] = [];
            docListeners[evt].push(fn);
          },
          getElementById(id) {
            return id === "btn-agree" ? btnAgree : btnDecline;
          },
          querySelector() {
            return container;
          },
        },
        chrome: mock.chrome,
        navigator: { userAgent: "PhishioTestUA" },
        alert: (msg) => alerts.push(msg),
        window: { close: () => {} },
        setTimeout: (fn) => fn(),
        console: { ...console, error: () => {} },
      }),
    );

    docListeners.DOMContentLoaded[0]();
    btnAgree.listeners.click[0]({ preventDefault: () => {} });

    assert.equal(btnAgree.disabled, false);
    assert.equal(btnAgree.innerHTML, "Li, concordo");
    assert.equal(alerts.length, 1);
    assert.equal(mock.storage.lgpdConsent, undefined);
  }
});
