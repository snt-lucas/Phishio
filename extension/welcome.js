/*
 * Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
 * e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
 * Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.
 */

/**
 * Script responsável pela interface de boas-vindas, coletando o aceite da LGPD
 * pelo usuário e delegando o registro ao Service Worker (API Gateway).
 */
document.addEventListener("DOMContentLoaded", () => {
  const btnAgree = document.getElementById("btn-agree");
  const btnDecline = document.getElementById("btn-decline");
  const container = document.querySelector(".container");

  btnAgree.addEventListener("click", (e) => {
    e.preventDefault();

    btnAgree.disabled = true;
    const originalText = btnAgree.innerHTML;
    btnAgree.innerHTML = "Processando...";

    chrome.runtime.sendMessage(
      {
        action: "registerConsent",
        user_agent: navigator.userAgent,
      },
      (response) => {
        if (chrome.runtime.lastError || !response?.success) {
          const detail =
            chrome.runtime.lastError?.message ||
            response?.error ||
            (response?.status ? `HTTP ${response.status}` : "Falha desconhecida");
          console.error("Erro na comunicação com o Service Worker (LGPD):", detail);
          btnAgree.disabled = false;
          btnAgree.innerHTML = originalText;
          alert(
            "Erro ao registrar consentimento no servidor (API/MongoDB). Verifique se o backend está ativo.",
          );
          return;
        }

        chrome.storage.local.set(
          { lgpdConsent: true, protectionActive: true },
          () => {
            container.innerHTML = `
              <div style="font-family: 'Righteous', sans-serif; color: #52c47a; font-size: 32px; margin-bottom: 20px;">
                ✔ Tudo Certo!
              </div>
              <p style="font-size: 14px; color: #777;">
                Fechando esta aba automaticamente...
              </p>
            `;

            setTimeout(() => {
              window.close();
            }, 1000);
          },
        );
      },
    );
  });

  btnDecline.addEventListener("click", (e) => {
    e.preventDefault();
    chrome.management.uninstallSelf({ showConfirmDialog: true }, () => {
      if (chrome.runtime.lastError) {
        console.log("O usuário cancelou a desinstalação.");
      }
    });
  });
});
