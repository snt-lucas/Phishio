/*
 * Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
 * e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
 * Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.
 */

/**
 * Script responsável por gerenciar a ação de desinstalação na tela de manutenção.
 */
document.addEventListener("DOMContentLoaded", () => {
  const btnUninstall = document.getElementById("btn-uninstall");

  if (btnUninstall) {
    btnUninstall.addEventListener("click", () => {
      chrome.management.uninstallSelf({ showConfirmDialog: true }, () => {
        if (chrome.runtime.lastError) {
          console.log("O usuário cancelou a desinstalação.");
        }
      });
    });
  }
});
