@echo off
REM Script de inicializacao e configuracao do ambiente Phishio para Windows.
setlocal
chcp 65001 > nul
cd /d "%~dp0"

set "VENV_DIR=.venv"
set "INSTALL_MODE=runtime"
set "NO_PAUSE=0"

for %%A in (%*) do (
    if /i "%%~A"=="--full" set "INSTALL_MODE=full"
    if /i "%%~A"=="--no-pause" set "NO_PAUSE=1"
)

echo ==============================================================
echo  PHISHIO - CONFIGURACAO DO AMBIENTE LOCAL (WINDOWS)
echo  Modo de dependencias: %INSTALL_MODE% (use --full para completo)
echo ==============================================================
echo.

echo [1/6] Criando Ambiente Virtual (%VENV_DIR%)...
if exist "%VENV_DIR%\Scripts\activate.bat" (
    echo [INFO] Ambiente virtual '%VENV_DIR%' ja existe. Pulando criacao.
    goto :Step2
)

where py > nul 2>&1
if %errorlevel%==0 (
    py -m venv "%VENV_DIR%"
) else (
    python -m venv "%VENV_DIR%"
)

if not exist "%VENV_DIR%\Scripts\activate.bat" goto :VenvError
echo [OK] Ambiente virtual '%VENV_DIR%' criado com sucesso.
goto :Step2

:VenvError
echo.
echo ==============================================================
echo [ERRO CRITICO] Falha ao criar o ambiente virtual '%VENV_DIR%'.
echo Verifique se o Python esta instalado e disponivel via 'py' ou 'python'.
echo ==============================================================
if "%NO_PAUSE%"=="0" pause
exit /b 1

:Step2
echo.
echo [2/6] Ativando ambiente virtual...
call "%VENV_DIR%\Scripts\activate.bat"
if errorlevel 1 goto :VenvError

echo.
echo [3/6] Atualizando o PIP...
python -m pip install --upgrade pip
if errorlevel 1 goto :PipError

echo.
echo [4/6] Instalando dependencias do projeto (%INSTALL_MODE%)...
if /i "%INSTALL_MODE%"=="full" (
    if not exist "requirements.txt" (
        echo [ERRO] requirements.txt nao encontrado na raiz do projeto.
        goto :PipError
    )
    echo [INFO] Instalando pacotes completos via requirements.txt...
    pip install -r requirements.txt
    if errorlevel 1 goto :PipError
) else (
    if not exist "requirements.runtime.txt" (
        echo [ERRO] requirements.runtime.txt nao encontrado na raiz do projeto.
        goto :PipError
    )
    echo [INFO] Instalando dependencias de runtime e testes...
    pip install -r requirements.runtime.txt pytest httpx pytest-cov pytest-asyncio
    if errorlevel 1 goto :PipError
)
goto :Step5

:PipError
echo.
echo ==============================================================
echo [ERRO CRITICO] Falha ao instalar dependencias Python.
echo Dica: se estiver no Python 3.14 com --full, tente rodar sem --full.
echo ==============================================================
if "%NO_PAUSE%"=="0" pause
exit /b 1

:Step5
echo.
echo [5/6] Baixando recursos do NLTK...
python -m nltk.downloader -q stopwords punkt punkt_tab
if errorlevel 1 (
    echo [AVISO] Nao foi possivel baixar todos os recursos do NLTK agora.
) else (
    echo [OK] Dados linguisticos verificados/baixados.
)

echo.
echo [6/6] Verificando artefatos de dados e configuracao de ambiente...
set "INDICE_JSON=maintenance\data-raw\indice_invertido.json"
set "POSTINGS_DEV=data\dev\postings.bin"
set "POSTINGS_ROOT=data\postings.bin"
set "MIGRATION_SCRIPT=maintenance\scripts\database\MigrarIndice.py"

if exist "%POSTINGS_DEV%" (
    echo [OK] Artefatos de dados encontrados em 'data\dev\'.
) else if exist "%POSTINGS_ROOT%" (
    echo [OK] Artefatos de dados encontrados em 'data\'.
) else if exist "%INDICE_JSON%" (
    if exist "%MIGRATION_SCRIPT%" (
        echo [INFO] Indice monolitico encontrado. Iniciando migracao para formato otimizado...
        python "%MIGRATION_SCRIPT%"
    ) else (
        echo [AVISO] Script de migracao '%MIGRATION_SCRIPT%' nao encontrado.
    )
) else (
    echo [AVISO] Artefatos binarios nao encontrados em 'data\dev\' nem em 'data\'.
    echo        Para rodar apenas testes unitarios/CI, o conftest.py gera dados sinteticos automaticamente.
)

if not exist ".env.dev" (
    echo [AVISO] Arquivo '.env.dev' nao encontrado na raiz do projeto.
    echo        Crie '.env.dev' com MONGO_URI para executar a API conectada ao MongoDB.
) else (
    echo [OK] Arquivo '.env.dev' detectado.
)

echo.
echo ==============================================================
echo  AMBIENTE CONFIGURADO COM SUCESSO (WINDOWS)
echo ==============================================================
echo.
echo [ATIVAR AMBIENTE VIRTUAL]
echo  - PowerShell:  .\.venv\Scripts\Activate.ps1
echo  - CMD:         .\.venv\Scripts\activate.bat
echo.
echo [BACKEND - RECOMENDADO (DOCKER + MONGODB NO WSL)]
echo  - Dev:   docker compose -f docker-compose.dev.yml up -d
echo  - Prod:  docker compose -f docker-compose.prod.yml up -d
echo.
echo [BACKEND - EXECUCAO LOCAL DIRETA NO WINDOWS]
echo  - python -m uvicorn runtime.main:app --reload --port 8001
echo.
echo [FRONTEND - EXTENSAO DO CHROME]
echo  1. Acesse chrome://extensions/ no Google Chrome
echo  2. Ative o "Modo do desenvolvedor"
echo  3. Clique em "Carregar sem compactacao" e selecione a pasta 'extension'
echo.
echo [TESTES]
echo  - Suite completa: pytest tests/ -v
echo  - Stress Test (requer --full): python tests\start_stress_test.py
echo ==============================================================
echo.

if "%NO_PAUSE%"=="0" pause
endlocal
