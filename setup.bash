#!/usr/bin/env bash
# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

# Script de inicializacao e configuracao do ambiente Phishio para Linux/WSL.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

VENV_DIR=".venv"
INSTALL_MODE="runtime"

for arg in "$@"; do
    case "$arg" in
        --full)
            INSTALL_MODE="full"
            ;;
        -h|--help)
            echo "Uso: ./setup.bash [--full]"
            echo "  (padrao) Instala dependencias de runtime (requirements.runtime.txt) + testes."
            echo "  --full   Instala todas as dependencias de requirements.txt (manutencao, graficos, Locust)."
            exit 0
            ;;
        *)
            echo "[AVISO] Argumento desconhecido ignorado: $arg"
            ;;
    esac
done

echo "=========================================================="
echo " PHISHIO - CONFIGURACAO DO AMBIENTE LOCAL (LINUX / WSL)"
echo " Modo de dependencias: $INSTALL_MODE (use --full para completo)"
echo "=========================================================="

echo -e "\n[1/6] Preparando Ambiente Virtual ($VENV_DIR)..."
if ! command -v python3 >/dev/null 2>&1; then
    echo "[ERRO CRITICO] python3 nao encontrado. Instale com: sudo apt update && sudo apt install -y python3 python3-venv"
    exit 1
fi

if [ ! -f "$VENV_DIR/bin/activate" ]; then
    if ! python3 -m venv "$VENV_DIR"; then
        echo "[ERRO CRITICO] Falha ao criar '$VENV_DIR'. No Ubuntu/WSL, instale: sudo apt install -y python3-venv"
        exit 1
    fi
    echo "[OK] Ambiente virtual '$VENV_DIR' criado com sucesso."
else
    echo "[INFO] Ambiente virtual '$VENV_DIR' ja existe. Pulando criacao."
fi

echo -e "\n[2/6] Ativando ambiente virtual..."
# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

echo -e "\n[3/6] Atualizando o PIP..."
python -m pip install --upgrade pip

echo -e "\n[4/6] Instalando dependencias do projeto ($INSTALL_MODE)..."
if [ "$INSTALL_MODE" = "full" ]; then
    if [ ! -f "requirements.txt" ]; then
        echo "[ERRO] requirements.txt nao encontrado na raiz do projeto."
        exit 1
    fi
    echo "[INFO] Instalando pacotes completos via requirements.txt..."
    pip install -r requirements.txt
else
    if [ ! -f "requirements.runtime.txt" ]; then
        echo "[ERRO] requirements.runtime.txt nao encontrado na raiz do projeto."
        exit 1
    fi
    echo "[INFO] Instalando dependencias de runtime e testes..."
    pip install -r requirements.runtime.txt pytest httpx pytest-cov pytest-asyncio
fi

echo -e "\n[5/6] Baixando dados linguisticos do NLTK..."
if python -m nltk.downloader -q stopwords punkt punkt_tab; then
    echo "[OK] Dados linguisticos verificados/baixados."
else
    echo "[AVISO] Nao foi possivel baixar todos os recursos do NLTK agora."
fi

echo -e "\n[6/6] Verificando artefatos de dados e arquivos de ambiente..."
INDICE_FONTE="maintenance/data-raw/indice_invertido.json"
POSTINGS_DEV="data/dev/postings.bin"
POSTINGS_PROD="data/prod/postings.bin"
POSTINGS_ROOT="data/postings.bin"
MIGRATION_SCRIPT="maintenance/scripts/database/MigrarIndice.py"

if [ -f "$POSTINGS_DEV" ] || [ -f "$POSTINGS_PROD" ] || [ -f "$POSTINGS_ROOT" ]; then
    echo "[OK] Artefatos binarios de busca detectados em data/."
elif [ -f "$INDICE_FONTE" ]; then
    if [ -f "$MIGRATION_SCRIPT" ]; then
        echo "[INFO] Indice fonte encontrado. Iniciando conversao para formato binario..."
        python "$MIGRATION_SCRIPT"
    else
        echo "[AVISO] Script de migracao '$MIGRATION_SCRIPT' nao encontrado."
    fi
else
    echo "[AVISO] Artefatos binarios nao encontrados em data/dev/, data/prod/ ou data/."
    echo "        Para testes unitarios/CI, o conftest.py gera dados sinteticos automaticamente."
fi

for env_file in .env.dev .env.prod; do
    if [ -f "$env_file" ]; then
        echo "[OK] Arquivo '$env_file' detectado."
    else
        echo "[AVISO] Arquivo '$env_file' nao encontrado (ignorado pelo Git; crie/copie antes de subir o Docker)."
    fi
done

echo -e "\n=========================================================="
echo " AMBIENTE CONFIGURADO COM SUCESSO (LINUX / WSL)"
echo "=========================================================="
echo -e "\n[ATIVAR AMBIENTE VIRTUAL]"
echo "  source .venv/bin/activate"
echo -e "\n[BACKEND - RECOMENDADO (DOCKER + MONGODB)]"
echo "  Dev:   docker compose -f docker-compose.dev.yml up -d --build"
echo "  Prod:  docker compose -f docker-compose.prod.yml up -d --build"
echo -e "\n[BACKEND - EXECUCAO LOCAL DIRETA]"
echo "  python -m uvicorn runtime.main:app --host 0.0.0.0 --port 8001 --reload"
echo -e "\n[FRONTEND - EXTENSAO DO CHROME]"
echo "  1. Acesse chrome://extensions/ no Google Chrome"
echo "  2. Ative o 'Modo do desenvolvedor'"
echo "  3. Clique em 'Carregar sem compactacao' e selecione a pasta 'extension'"
echo -e "\n[TESTES]"
echo "  Suite completa: pytest tests/ -v"
echo "  Stress Test (requer --full): python tests/start_stress_test.py"
echo "=========================================================="
