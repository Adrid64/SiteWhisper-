# Ejecuta los tests dentro del contenedor de la aplicación, desde cualquier carpeta.
#
# Uso:
#   .\scripts\run_tests.ps1                      todos los tests
#   .\scripts\run_tests.ps1 --cov                con informe de cobertura (terminal y coverage_html/)
#   .\scripts\run_tests.ps1 -m "not integration" cualquier opción de pytest

$pytestArgs = @($args)
if ($pytestArgs.Count -gt 0 -and $pytestArgs[0] -eq "--cov") {
    $pytestArgs = @("--cov", "--cov-report=term", "--cov-report=html") + $pytestArgs[1..($pytestArgs.Count)]
}

# docker-compose.yml está en la raíz del repositorio, dos carpetas por encima de este script
$composeFile = Join-Path $PSScriptRoot "..\..\docker-compose.yml"

# La imagen solo trae las dependencias de la aplicación: las de los tests se instalan la primera vez
docker compose -f $composeFile exec -T sitewhisper `
    pip install -q --user --no-warn-script-location -r requirements-dev.txt -c constraints.txt
docker compose -f $composeFile exec -T sitewhisper python -m pytest @pytestArgs
exit $LASTEXITCODE
