#!/usr/bin/env bash
# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

# Script de inicialização diária dos serviços do Phishio no WSL/Linux após ligar o Windows.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="${PHISHIO_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}"
RUNNER_DIR="${ACTIONS_RUNNER_DIR:-$HOME/actions-runner}"

DO_BUILD=false
WITH_DEV=false
SKIP_RUNNER=false
SKIP_FUNNEL=false
SYNC_EXTENSION=false
STATUS_ONLY=false

usage() {
  cat <<'EOF'
Uso: ./scripts/start_wsl_services.sh [opções]

Inicia e valida no WSL/Linux todos os serviços necessários para a extensão Phishio:
  1. Docker Engine
  2. Validação de .env.prod e artefatos em data/prod/
  3. Contêineres de produção (phishio-api-prod + phishio-mongo-prod) e healthcheck HTTP
  4. Tailscale + Tailscale Funnel apontando exclusivamente para a porta 8000
  5. GitHub Actions Self-Hosted Runner (se instalado)

Opções:
  --build           Reconstroi a imagem Docker da API antes de subir (--build)
  --with-dev        Sobe também o ambiente de desenvolvimento (docker-compose.dev.yml)
  --sync-extension  Regenera extension/config.local.js a partir de .env.prod
  --no-funnel       Não verifica nem altera o Tailscale / Tailscale Funnel
  --no-runner       Não verifica nem inicia o GitHub Actions Self-Hosted Runner
  --status          Apenas exibe o estado atual dos serviços sem iniciar ou alterar nada
  -h, --help        Exibe esta ajuda
EOF
}

for arg in "$@"; do
  case "$arg" in
    --build)
      DO_BUILD=true
      ;;
    --with-dev)
      WITH_DEV=true
      ;;
    --no-runner)
      SKIP_RUNNER=true
      ;;
    --no-funnel)
      SKIP_FUNNEL=true
      ;;
    --sync-extension)
      SYNC_EXTENSION=true
      ;;
    --status)
      STATUS_ONLY=true
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[ERRO] Opção desconhecida: $arg" >&2
      usage >&2
      exit 1
      ;;
  esac
done

cd "$PROJECT_DIR"

has_systemd() {
  command -v systemctl >/dev/null 2>&1 && [ "$(cat /proc/1/comm 2>/dev/null || true)" = "systemd" ]
}

detect_tailscale_bin() {
  if command -v tailscale >/dev/null 2>&1; then
    echo "tailscale"
  elif command -v tailscale.exe >/dev/null 2>&1; then
    echo "tailscale.exe"
  else
    echo ""
  fi
}

read_env_value() {
  local file_path="$1"
  local target_key="$2"
  if [ ! -f "$file_path" ]; then
    return 0
  fi
  if command -v python3 >/dev/null 2>&1; then
    python3 - "$file_path" "$target_key" <<'PY'
import sys
from pathlib import Path

env_path = Path(sys.argv[1])
key_name = sys.argv[2]
for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
    line = raw_line.rstrip("\r").strip()
    if not line or line.startswith("#"):
        continue
    if line.startswith("export "):
        line = line[len("export "):].strip()
    if "=" not in line:
        continue
    k, v = line.split("=", 1)
    if k.strip() == key_name:
        v = v.strip()
        if len(v) >= 2 and ((v[0] == '"' and v[-1] == '"') or (v[0] == "'" and v[-1] == "'")):
            v = v[1:-1]
        print(v.strip())
        break
PY
  else
    grep -E "^[[:space:]]*${target_key}=" "$file_path" | tail -n 1 | cut -d'=' -f2- | tr -d '\r' | sed -E 's/^["'"'"']|["'"'"']$//g'
  fi
}

show_status() {
  echo "=========================================================="
  echo " PHISHIO - ESTADO ATUAL DOS SERVIÇOS (WSL)"
  echo " Diretório: $PROJECT_DIR"
  echo "=========================================================="

  echo -e "\n[Docker Engine]"
  if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    echo "  [OK] Docker ativo."
    echo -e "\n[Contêineres]"
    local api_state mongo_state
    api_state=$(docker inspect -f '{{.State.Status}}' phishio-api-prod 2>/dev/null || echo "absent")
    mongo_state=$(docker inspect -f '{{.State.Status}}' phishio-mongo-prod 2>/dev/null || echo "absent")
    echo "  phishio-api-prod:   $api_state"
    echo "  phishio-mongo-prod: $mongo_state"
  else
    echo "  [INATIVO] Docker Engine não está respondendo."
  fi

  echo -e "\n[API Local (http://127.0.0.1:8000/)]"
  if command -v curl >/dev/null 2>&1; then
    local resp
    resp=$(curl -fsS --max-time 3 http://127.0.0.1:8000/ 2>/dev/null || true)
    if [ -n "$resp" ]; then
      echo "  [OK] $resp"
    else
      echo "  [INATIVO] Sem resposta em http://127.0.0.1:8000/"
    fi
  else
    echo "  [AVISO] curl não encontrado."
  fi

  echo -e "\n[Tailscale Funnel]"
  local ts_bin
  ts_bin="$(detect_tailscale_bin)"
  if [ -n "$ts_bin" ]; then
    if "$ts_bin" status >/dev/null 2>&1; then
      echo "  [OK] Tailscale conectado ($ts_bin)."
      "$ts_bin" funnel status 2>/dev/null | sed 's/^/  /' || echo "  [AVISO] Funnel não configurado."
    else
      echo "  [INATIVO] Tailscale desconectado ou sem permissão ($ts_bin)."
    fi
  else
    echo "  [AUSENTE] Binário tailscale/tailscale.exe não encontrado no PATH."
  fi

  echo -e "\n[GitHub Actions Self-Hosted Runner]"
  if [ -f "$RUNNER_DIR/svc.sh" ]; then
    if has_systemd && systemctl list-units --type=service --all "actions.runner.*" 2>/dev/null | grep -q "actions.runner."; then
      systemctl status "actions.runner.*" --no-pager -n 0 2>/dev/null | grep -E "●|Active:" | sed 's/^/  /' || true
    else
      (cd "$RUNNER_DIR" && sudo -n ./svc.sh status 2>/dev/null || echo "  [INFO] Execute 'cd $RUNNER_DIR && sudo ./svc.sh status' para inspecionar.")
    fi
  else
    echo "  [NÃO INSTALADO] $RUNNER_DIR/svc.sh não encontrado."
  fi

  echo "=========================================================="
}

if [ "$STATUS_ONLY" = true ]; then
  show_status
  exit 0
fi

echo "=========================================================="
echo " PHISHIO - INICIALIZAÇÃO DE SERVIÇOS NO WSL"
echo " Diretório: $PROJECT_DIR"
echo "=========================================================="

# ------------------------------------------------------------------
# [1/5] Docker Engine
# ------------------------------------------------------------------
echo -e "\n[1/5] Verificando Docker Engine..."
if ! command -v docker >/dev/null 2>&1; then
  echo "[ERRO] Comando 'docker' não encontrado no WSL." >&2
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  echo "[INFO] Docker Engine parado. Tentando iniciar..."
  if has_systemd; then
    sudo systemctl start docker || true
  elif command -v service >/dev/null 2>&1; then
    sudo service docker start || true
  fi

  DOCKER_OK=0
  for i in $(seq 1 15); do
    if docker info >/dev/null 2>&1; then
      DOCKER_OK=1
      break
    fi
    echo "  Aguardando Docker responder ($i/15)..."
    sleep 2
  done

  if [ "$DOCKER_OK" -ne 1 ]; then
    echo "[ERRO] Docker Engine não respondeu após 30s." >&2
    echo "       Verifique se o Docker Desktop (Windows) ou o serviço 'docker' no WSL está ativo" >&2
    echo "       e se seu usuário pertence ao grupo 'docker' (sudo usermod -aG docker \$USER)." >&2
    exit 1
  fi
fi
echo "[OK] Docker Engine ativo."

# ------------------------------------------------------------------
# [2/5] Pré-requisitos (.env.prod, data/prod/ e config.local.js)
# ------------------------------------------------------------------
echo -e "\n[2/5] Validando .env.prod e artefatos de produção..."
if [ ! -f ".env.prod" ]; then
  echo "[ERRO] Arquivo '.env.prod' não encontrado em $PROJECT_DIR." >&2
  echo "       Crie a partir de '.env.example' com MONGO_URI, PHISHIO_API_KEY e LGPD_IP_SALT." >&2
  exit 1
fi

ENDPOINT_CONFIGURED=false
if command -v python3 >/dev/null 2>&1 && [ -f "scripts/generate_extension_config.py" ]; then
  VALID_OUT="$(python3 scripts/generate_extension_config.py --env-file .env.prod --validate-prod-env)"
  echo "  $VALID_OUT"
  if echo "$VALID_OUT" | grep -q "PHISHIO_API_ENDPOINT_CONFIGURED=true"; then
    ENDPOINT_CONFIGURED=true
  fi
else
  for VAR_NAME in MONGO_URI PHISHIO_API_KEY LGPD_IP_SALT; do
    if ! grep -Eq "^[[:space:]]*${VAR_NAME}=.+" .env.prod; then
      echo "[ERRO] Variável obrigatória ${VAR_NAME} ausente ou vazia em .env.prod." >&2
      exit 1
    fi
  done
  echo "  [OK] Variáveis obrigatórias verificadas em .env.prod."
fi

for artifact in document_map.json norms.json idf_warm.db postings.bin; do
  if [ ! -f "data/prod/$artifact" ]; then
    echo "[AVISO] Artefato ausente em data/prod/: $artifact (SearchEngine pode falhar ao iniciar)."
  fi
done
if [ ! -f "data/prod/GeoLite2-City.mmdb" ]; then
  echo "[AVISO] GeoLite2-City.mmdb ausente em data/prod/ (geolocalização retornará 'Desconhecido')."
fi

if [ "$ENDPOINT_CONFIGURED" = true ] && { [ "$SYNC_EXTENSION" = true ] || [ ! -f "extension/config.local.js" ]; }; then
  python3 scripts/generate_extension_config.py --env-file .env.prod
fi

# ------------------------------------------------------------------
# [3/5] Contêineres Docker Compose + Healthcheck
# ------------------------------------------------------------------
echo -e "\n[3/5] Subindo contêineres de produção (docker-compose.prod.yml)..."
if [ "$DO_BUILD" = true ]; then
  docker compose -f docker-compose.prod.yml up -d --build --remove-orphans
else
  docker compose -f docker-compose.prod.yml up -d --remove-orphans
fi

if [ "$WITH_DEV" = true ]; then
  if [ -f ".env.dev" ]; then
    echo "[INFO] Subindo também ambiente de desenvolvimento (docker-compose.dev.yml)..."
    docker compose -f docker-compose.dev.yml up -d
  else
    echo "[AVISO] --with-dev informado, mas '.env.dev' não existe em $PROJECT_DIR. Pulando dev."
  fi
fi

API_STATE=$(docker inspect -f '{{.State.Status}}' phishio-api-prod 2>/dev/null || echo "missing")
MONGO_STATE=$(docker inspect -f '{{.State.Status}}' phishio-mongo-prod 2>/dev/null || echo "missing")
if [ "$API_STATE" != "running" ] || [ "$MONGO_STATE" != "running" ]; then
  echo "[ERRO] Contêineres de produção fora do estado esperado (api=$API_STATE, mongo=$MONGO_STATE)." >&2
  docker ps -a
  exit 1
fi

echo "  Aguardando API responder saudável em http://127.0.0.1:8000/..."
API_OK=0
API_HEALTH_JSON=""
for i in $(seq 1 20); do
  if command -v curl >/dev/null 2>&1; then
    API_HEALTH_JSON=$(curl -fsS --max-time 3 http://127.0.0.1:8000/ 2>/dev/null || true)
    if echo "$API_HEALTH_JSON" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"online"' \
      && echo "$API_HEALTH_JSON" | grep -Eq '"database_connected"[[:space:]]*:[[:space:]]*true'; then
      API_OK=1
      break
    fi
  fi
  echo "  Tentativa $i/20 aguardando inicialização..."
  sleep 2
done

if [ "$API_OK" -ne 1 ]; then
  echo "[ERRO] API de produção não respondeu saudável em http://127.0.0.1:8000/." >&2
  docker ps -a
  docker logs phishio-api-prod --tail 30 || true
  exit 1
fi
echo "[OK] API e MongoDB saudáveis: $API_HEALTH_JSON"

# ------------------------------------------------------------------
# [4/5] Tailscale + Tailscale Funnel (porta 8000)
# ------------------------------------------------------------------
FUNNEL_SUMMARY="ignorado (--no-funnel)"
if [ "$SKIP_FUNNEL" = false ]; then
  echo -e "\n[4/5] Verificando Tailscale e Tailscale Funnel (porta 8000)..."
  TS_BIN="$(detect_tailscale_bin)"
  if [ -z "$TS_BIN" ]; then
    echo "[ERRO] 'tailscale' (nem 'tailscale.exe') encontrado no PATH do WSL." >&2
    echo "       Instale o Tailscale ou rode com --no-funnel." >&2
    exit 1
  fi

  if [ "$TS_BIN" = "tailscale" ] && has_systemd; then
    if ! systemctl is-active --quiet tailscaled; then
      echo "  Iniciando serviço tailscaled..."
      sudo systemctl start tailscaled
    fi
  fi

  if ! "$TS_BIN" status >/dev/null 2>&1; then
    echo "[ERRO] Tailscale não está conectado/autenticado ($TS_BIN status falhou)." >&2
    echo "       Execute '$TS_BIN up' para autenticar e tente novamente." >&2
    exit 1
  fi

  FUNNEL_OUT="$("$TS_BIN" funnel status 2>/dev/null || true)"
  if echo "$FUNNEL_OUT" | grep -Eq '(127\.0\.0\.1:8000|localhost:8000|:8000)'; then
    echo "[OK] Tailscale Funnel já ativo na porta 8000."
  else
    echo "  Ativando Tailscale Funnel em segundo plano para a porta 8000..."
    if ! "$TS_BIN" funnel --bg 8000 >/dev/null 2>&1; then
      if [ "$TS_BIN" = "tailscale" ]; then
        sudo "$TS_BIN" funnel --bg 8000
      else
        "$TS_BIN" funnel --bg 8000
      fi
    fi
    FUNNEL_OUT="$("$TS_BIN" funnel status 2>/dev/null || true)"
    echo "[OK] Tailscale Funnel configurado para a porta 8000."
  fi

  if echo "$FUNNEL_OUT" | grep -q ":8001"; then
    echo "[AVISO] A porta de desenvolvimento (8001) apareceu no status do Funnel!"
  fi

  PUBLIC_ENDPOINT="$(read_env_value ".env.prod" "PHISHIO_API_ENDPOINT")"
  if [ -n "$PUBLIC_ENDPOINT" ] && command -v curl >/dev/null 2>&1; then
    PUBLIC_CHECK_URL="${PUBLIC_ENDPOINT%/}/"
    if curl -fsS --max-time 6 "$PUBLIC_CHECK_URL" >/dev/null 2>&1; then
      echo "[OK] Endpoint HTTPS público respondeu online ($PUBLIC_CHECK_URL)."
      FUNNEL_SUMMARY="ativo -> $PUBLIC_CHECK_URL"
    else
      echo "[AVISO] API local OK, mas $PUBLIC_CHECK_URL não respondeu em 6s (verifique DNS/Funnel)."
      FUNNEL_SUMMARY="configurado (porta 8000; checar resposta HTTPS externa)"
    fi
  else
    FUNNEL_SUMMARY="ativo na porta 8000"
  fi
else
  echo -e "\n[4/5] Verificação do Tailscale Funnel ignorada (--no-funnel)."
fi

# ------------------------------------------------------------------
# [5/5] GitHub Actions Self-Hosted Runner (opcional)
# ------------------------------------------------------------------
RUNNER_SUMMARY="ignorado (--no-runner)"
if [ "$SKIP_RUNNER" = false ]; then
  echo -e "\n[5/5] Verificando GitHub Actions Self-Hosted Runner..."
  if [ -f "$RUNNER_DIR/svc.sh" ]; then
    if has_systemd && systemctl list-units --type=service --all "actions.runner.*" 2>/dev/null | grep -q "actions.runner."; then
      if systemctl list-units --type=service --state=active "actions.runner.*" 2>/dev/null | grep -q "actions.runner."; then
        echo "[OK] Serviço systemd do Self-Hosted Runner já está ativo."
        RUNNER_SUMMARY="ativo (systemd)"
      else
        echo "  Iniciando serviço do Self-Hosted Runner..."
        (cd "$RUNNER_DIR" && sudo ./svc.sh start)
        RUNNER_SUMMARY="iniciado agora"
      fi
    else
      if (cd "$RUNNER_DIR" && sudo ./svc.sh status >/dev/null 2>&1); then
        echo "[OK] Serviço do Self-Hosted Runner ativo."
        RUNNER_SUMMARY="ativo"
      else
        echo "  Iniciando serviço do Self-Hosted Runner..."
        (cd "$RUNNER_DIR" && sudo ./svc.sh start)
        RUNNER_SUMMARY="iniciado agora"
      fi
    fi
  else
    echo "[INFO] Self-Hosted Runner não encontrado em $RUNNER_DIR (pulando)."
    RUNNER_SUMMARY="não instalado em $RUNNER_DIR"
  fi
else
  echo -e "\n[5/5] Verificação do Self-Hosted Runner ignorada (--no-runner)."
fi

echo -e "\n=========================================================="
echo " PHISHIO PRONTO PARA USO"
echo "=========================================================="
echo "  API Produção (local): http://127.0.0.1:8000/"
echo "  Tailscale Funnel:     $FUNNEL_SUMMARY"
echo "  Self-Hosted Runner:   $RUNNER_SUMMARY"
echo "  Ver status:           ./scripts/start_wsl_services.sh --status"
echo "  Parar produção:       docker compose -f docker-compose.prod.yml down"
echo "=========================================================="
