$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $root

Write-Host "[1/3] Compilando contratos/facturacion.proto..." -ForegroundColor Cyan
python -m grpc_tools.protoc -I./contratos --python_out=./generated --grpc_python_out=./generated ./contratos/facturacion.proto

if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Fallo la compilacion con protoc." -ForegroundColor Red
    exit 1
}

Write-Host "[2/3] Corrigiendo import relativo en generated/facturacion_pb2_grpc.py..." -ForegroundColor Cyan
$grpcFile = Join-Path $root "generated\facturacion_pb2_grpc.py"
$content = Get-Content -Path $grpcFile -Raw
$content = $content -replace "(?m)^import facturacion_pb2 as facturacion__pb2", "from . import facturacion_pb2 as facturacion__pb2"
$utf8 = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText($grpcFile, $content, $utf8)

if (-not (Test-Path (Join-Path $root "generated\__init__.py"))) {
    New-Item -ItemType File -Path (Join-Path $root "generated\__init__.py") | Out-Null
}

Write-Host "[3/3] Verificando importacion de stubs en Python..." -ForegroundColor Cyan
python -c "from generated import facturacion_pb2, facturacion_pb2_grpc; print('OK: Stubs gRPC listos en generated/')"