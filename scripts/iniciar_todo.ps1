$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..").Path
$activate = Join-Path $root ".venv\Scripts\Activate.ps1"

if (-not (Test-Path $activate)) {
    Write-Host "ERROR: No se encontro .venv. Ejecuta primero: python -m venv .venv" -ForegroundColor Red
    exit 1
}

function Start-Servicio($titulo, $comando) {
    $cmd = "`$Host.UI.RawUI.WindowTitle = '$titulo'; Set-Location '$root'; & '$activate'; $comando"
    Start-Process powershell -ArgumentList "-NoExit", "-Command", $cmd
}

Write-Host "Levantando Ecosistema Distribuido POS + SUNAT..." -ForegroundColor Cyan
Start-Servicio "1. Mock SUNAT/OSE (:8001)"    "uvicorn sunat_mock.main:app --host 127.0.0.1 --port 8001 --reload"
Start-Sleep -Seconds 1
Start-Servicio "2. Facturacion gRPC (:50051)" "python -m facturacion_grpc.server"
Start-Sleep -Seconds 1
Start-Servicio "3. Ventas API REST (:8000)"   "uvicorn ventas_api.main:app --host 127.0.0.1 --port 8000 --reload"
Start-Sleep -Seconds 1
Start-Servicio "4. Cliente POS (:3000)"       "python -m http.server 3000 --directory pos_client"

Write-Host ""
Write-Host "Servicios lanzados:" -ForegroundColor Green
Write-Host "  - Cliente POS:         http://127.0.0.1:3000"
Write-Host "  - Ventas Swagger UI:   http://127.0.0.1:8000/docs"
Write-Host "  - Mock SUNAT Swagger:  http://127.0.0.1:8001/docs"
Write-Host "  - Facturacion gRPC:    localhost:50051"