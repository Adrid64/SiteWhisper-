#!/usr/bin/env bash
# Ejecuta los tests dentro del contenedor de la aplicación, desde cualquier carpeta.
#
# Uso:
#   ./scripts/run_tests.sh                     todos los tests
#   ./scripts/run_tests.sh --cov               con informe de cobertura (terminal y coverage_html/)
#   ./scripts/run_tests.sh -m "not integration" cualquier opción de pytest
set -e

# Git Bash reescribe rutas como /app si no se desactiva
export MSYS_NO_PATHCONV=1

# docker compose busca docker-compose.yml en la raíz del repositorio, dos carpetas por encima
cd "$(dirname "$0")/../.."

coverage=()
if [ "$1" = "--cov" ]; then
    shift
    coverage=(--cov --cov-report=term --cov-report=html)
fi

# La imagen solo trae las dependencias de la aplicación: las de los tests se instalan la primera vez
docker compose exec -T sitewhisper \
    pip install -q --user --no-warn-script-location -r requirements-dev.txt -c constraints.txt
docker compose exec -T sitewhisper python -m pytest "${coverage[@]}" "$@"
