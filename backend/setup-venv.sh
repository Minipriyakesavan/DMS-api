#!/usr/bin/env bash
# setup-venv.sh — Create Python virtual environment for DMS backend (Linux/macOS/WSL)
# Usage:
#   ./setup-venv.sh          # production deps
#   ./setup-venv.sh --dev    # production + dev deps

set -euo pipefail

DEV=0
for arg in "$@"; do [[ "$arg" == "--dev" ]] && DEV=1; done

VENV_DIR=".venv"
CYAN="\033[0;36m"; GREEN="\033[0;32m"; YELLOW="\033[1;33m"; RED="\033[0;31m"; RESET="\033[0m"

echo -e "${CYAN}=== Enterprise DMS - Backend venv setup ===${RESET}"

# ── Locate Python 3.12+ ──────────────────────────────────────────────────────
PYTHON=""
for cmd in python3.12 python3.13 python3 python; do
    if command -v "$cmd" &>/dev/null; then
        PYTHON="$cmd"
        break
    fi
done

if [[ -z "$PYTHON" ]]; then
    echo -e "${RED}Python not found. Install Python 3.12+ first.${RESET}"
    exit 1
fi

PY_VER=$("$PYTHON" -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
PY_MAJ=$("$PYTHON" -c "import sys; print(sys.version_info.major)")
PY_MIN=$("$PYTHON" -c "import sys; print(sys.version_info.minor)")

echo -e "${GREEN}Using Python $PY_VER at $(command -v $PYTHON)${RESET}"

if [[ "$PY_MAJ" -lt 3 ]] || [[ "$PY_MAJ" -eq 3 && "$PY_MIN" -lt 12 ]]; then
    echo -e "${RED}Python 3.12+ required. Found $PY_VER${RESET}"
    exit 1
fi

# ── Create venv ──────────────────────────────────────────────────────────────
if [[ ! -d "$VENV_DIR" ]]; then
    echo -e "${CYAN}Creating virtual environment at $VENV_DIR ...${RESET}"
    "$PYTHON" -m venv "$VENV_DIR"
    echo -e "${GREEN}Created $VENV_DIR${RESET}"
else
    echo -e "${YELLOW}Virtual environment already exists at $VENV_DIR${RESET}"
fi

# ── Activate ─────────────────────────────────────────────────────────────────
# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"
echo -e "${GREEN}Activated $VENV_DIR${RESET}"

# ── Upgrade pip ──────────────────────────────────────────────────────────────
echo -e "${CYAN}Upgrading pip...${RESET}"
pip install --upgrade pip --quiet

# ── Install project ──────────────────────────────────────────────────────────
if [[ "$DEV" -eq 1 ]]; then
    echo -e "${CYAN}Installing production + dev dependencies...${RESET}"
    pip install -e ".[dev]"
else
    echo -e "${CYAN}Installing production dependencies...${RESET}"
    pip install -e "."
fi
echo -e "${GREEN}Dependencies installed.${RESET}"

# ── .env file ────────────────────────────────────────────────────────────────
if [[ ! -f ".env" && -f "../.env.example" ]]; then
    cp "../.env.example" ".env"
    echo -e "${YELLOW}Copied .env.example -> .env${RESET}"
    echo -e "${YELLOW}  >>> Fill in ANTHROPIC_API_KEY, POSTGRES_PASSWORD, SECRET_KEY${RESET}"
fi

# ── Done ─────────────────────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}=== Setup complete ===${RESET}"
echo ""
echo -e "${CYAN}Next steps:${RESET}"
echo "  1. Activate venv (if not already active):"
echo "       source .venv/bin/activate"
echo ""
echo "  2. Start PostgreSQL + Redis (Docker):"
echo "       docker compose up -d postgres redis ragflow"
echo ""
echo "  3. Run database migrations:"
echo "       alembic upgrade head"
echo ""
echo "  4. Seed roles and initial admin user:"
echo "       python scripts/seed_roles.py"
echo ""
echo "  5. Start the dev server:"
echo "       uvicorn app.main:app --reload"
