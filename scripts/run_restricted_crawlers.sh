#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# Cron starts with a small PATH. Include the usual Docker installation paths.
export PATH="/usr/local/bin:/usr/bin:/bin:${PATH:-}"
export LOCAL_UID="$(id -u)"
export LOCAL_GID="$(id -g)"

mkdir -p logs state DO reports

if ! command -v docker >/dev/null 2>&1; then
    echo "Docker não foi encontrado no PATH." >&2
    exit 127
fi

if ! docker compose version >/dev/null 2>&1; then
    echo "O plugin 'docker compose' não está disponível." >&2
    exit 127´
fi

run() {
    docker compose build

    docker compose run --rm --no-deps \
        crawler
}

# Impede que uma execução atrasada se sobreponha à próxima.
if command -v flock >/dev/null 2>&1; then
    exec 9>"$ROOT_DIR/state/restricted-crawlers.lock"
    if ! flock -n 9; then
        echo "Já existe uma execução de CISMETRO/Boituva em andamento." >&2
        exit 1
    fi
fi

run
