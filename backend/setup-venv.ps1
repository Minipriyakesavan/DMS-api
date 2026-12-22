# setup-venv.ps1 — Create Python virtual environment for DMS backend (Windows)
# Usage:
#   .\setup-venv.ps1          # production deps
#   .\setup-venv.ps1 -Dev     # production + dev deps

param([switch]$Dev)

$ErrorActionPreference = "Stop"
$VenvDir = ".venv"
$PythonMin = @{ Major = 3; Minor = 12 }

Write-Host "=== Enterprise DMS - Backend venv setup ===" -ForegroundColor Cyan

# ── Locate Python ────────────────────────────────────────────────────────────
$candidates = @("python3.12", "python3", "python")
$PythonExe = $null
foreach ($cmd in $candidates) {
    try {
        $ver = & $cmd --version 2>&1
        if ($LASTEXITCODE -eq 0) { $PythonExe = $cmd; break }
    } catch {}
}
if (-not $PythonExe) {
    Write-Error "Python not found. Install Python 3.12+ and add it to PATH."
    exit 1
}

$verStr = & $PythonExe --version 2>&1   # e.g. "Python 3.12.4"
Write-Host "Using: $verStr  ($PythonExe)" -ForegroundColor Green

# ── Check version ────────────────────────────────────────────────────────────
$parts = ($verStr -replace "Python ", "").Split(".")
$major = [int]$parts[0]
$minor = [int]$parts[1]
if ($major -lt $PythonMin.Major -or ($major -eq $PythonMin.Major -and $minor -lt $PythonMin.Minor)) {
    Write-Error "Python $($PythonMin.Major).$($PythonMin.Minor)+ required. Found $major.$minor"
    exit 1
}

# ── Create venv ──────────────────────────────────────────────────────────────
if (-not (Test-Path $VenvDir)) {
    Write-Host "Creating virtual environment at $VenvDir ..." -ForegroundColor Cyan
    & $PythonExe -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { Write-Error "venv creation failed."; exit 1 }
    Write-Host "Created $VenvDir" -ForegroundColor Green
} else {
    Write-Host "Virtual environment already exists at $VenvDir" -ForegroundColor Yellow
}

# ── Paths inside venv ────────────────────────────────────────────────────────
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$VenvPip    = Join-Path $VenvDir "Scripts\pip.exe"

# ── Upgrade pip ──────────────────────────────────────────────────────────────
Write-Host "Upgrading pip inside venv..." -ForegroundColor Cyan
& $VenvPython -m pip install --upgrade pip --quiet

# ── Install project ──────────────────────────────────────────────────────────
if ($Dev) {
    Write-Host "Installing production + dev dependencies (pip install -e '.[dev]')..." -ForegroundColor Cyan
    & $VenvPip install -e ".[dev]"
} else {
    Write-Host "Installing production dependencies (pip install -e '.')..." -ForegroundColor Cyan
    & $VenvPip install -e "."
}
if ($LASTEXITCODE -ne 0) { Write-Error "pip install failed."; exit 1 }
Write-Host "Dependencies installed." -ForegroundColor Green

# ── .env file ────────────────────────────────────────────────────────────────
if (-not (Test-Path ".env")) {
    $envExample = Join-Path ".." ".env.example"
    if (Test-Path $envExample) {
        Copy-Item $envExample ".env"
        Write-Host "Copied .env.example -> .env" -ForegroundColor Yellow
        Write-Host "  >>> Fill in ANTHROPIC_API_KEY, POSTGRES_PASSWORD, SECRET_KEY before running." -ForegroundColor Yellow
    }
}

# ── Done ─────────────────────────────────────────────────────────────────────
Write-Host ""
Write-Host "=== Setup complete ===" -ForegroundColor Green
Write-Host ""
Write-Host "Next steps:" -ForegroundColor Cyan
Write-Host "  1. Activate venv:"
Write-Host "       .\.venv\Scripts\Activate.ps1" -ForegroundColor White
Write-Host ""
Write-Host "  2. Start PostgreSQL + Redis (Docker):"
Write-Host "       docker compose up -d postgres redis ragflow" -ForegroundColor White
Write-Host ""
Write-Host "  3. Run database migrations:"
Write-Host "       alembic upgrade head" -ForegroundColor White
Write-Host ""
Write-Host "  4. Seed roles and initial admin user:"
Write-Host "       python scripts/seed_roles.py" -ForegroundColor White
Write-Host ""
Write-Host "  5. Start the dev server:"
Write-Host "       uvicorn app.main:app --reload" -ForegroundColor White
