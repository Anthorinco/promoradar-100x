#!/usr/bin/env bash
set -euo pipefail

# Instalador idempotente para Oracle Cloud VPS (ARM64 / AMD64 - Ubuntu, Debian ou Oracle Linux)
# Uso:
#   curl/clone do repo e rode: sudo bash deploy/install_oracle_vps.sh [URL_DO_REPO]

INSTALL_DIR="/opt/promoradar"
SERVICE_FILE="/etc/systemd/system/promoradar.service"
REPO_URL="${1:-https://github.com/Anthorinco/promoradar-100x.git}"

echo "=== Instalador PromoRadar 100x (Oracle VPS 24/7) ==="

if ! command -v python3 >/dev/null 2>&1; then
  echo "Erro: python3 não encontrado. Instale Python 3.10+ antes de continuar." >&2
  exit 1
fi

PY_OK=$(python3 -c 'import sys; print(1 if sys.version_info >= (3, 10) else 0)')
if [ "$PY_OK" != "1" ]; then
  echo "Erro: Python 3.10+ é obrigatório (versão atual: $(python3 --version))." >&2
  exit 1
fi

if ! command -v git >/dev/null 2>&1; then
  echo "Erro: git não encontrado. Instale git antes de continuar." >&2
  exit 1
fi

if [ "$(id -u)" -ne 0 ]; then
  SUDO="sudo"
else
  SUDO=""
fi

if [ -d "$INSTALL_DIR/.git" ]; then
  echo "Atualizando repositório existente em $INSTALL_DIR..."
  $SUDO git -C "$INSTALL_DIR" pull --ff-only
elif [ -f "./promoradar/__main__.py" ] && [ "$(pwd)" != "$INSTALL_DIR" ]; then
  echo "Copiando projeto local para $INSTALL_DIR..."
  $SUDO mkdir -p "$INSTALL_DIR"
  $SUDO cp -r . "$INSTALL_DIR"
else
  echo "Clonando $REPO_URL em $INSTALL_DIR..."
  $SUDO git clone "$REPO_URL" "$INSTALL_DIR"
fi

$SUDO mkdir -p "$INSTALL_DIR/data"

if [ ! -f "$INSTALL_DIR/.env" ] && [ -f "$INSTALL_DIR/.env.example" ]; then
  $SUDO cp "$INSTALL_DIR/.env.example" "$INSTALL_DIR/.env"
  echo "Criado $INSTALL_DIR/.env a partir do modelo. Preencha seus tokens antes do go-live!"
fi

echo "Instalando serviço systemd em $SERVICE_FILE..."
$SUDO cp "$INSTALL_DIR/deploy/promoradar.service" "$SERVICE_FILE"
$SUDO systemctl daemon-reload
$SUDO systemctl enable promoradar

if grep -qE '^TELEGRAM_BOT_TOKEN=.+' "$INSTALL_DIR/.env"; then
  echo "Inicializando banco e tópicos (se necessário) e iniciando serviço..."
  (cd "$INSTALL_DIR" && $SUDO python3 -m promoradar doctor --no-github || true)
  $SUDO systemctl restart promoradar
  echo "Serviço ativo! Acompanhe os logs com: sudo journalctl -u promoradar -f"
else
  echo "Serviço habilitado, aguardando preenchimento de TELEGRAM_BOT_TOKEN em $INSTALL_DIR/.env"
  echo "Depois de editar o .env, rode:"
  echo "  cd $INSTALL_DIR && sudo python3 -m promoradar go-live && sudo systemctl restart promoradar"
fi
