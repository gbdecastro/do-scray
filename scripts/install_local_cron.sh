#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNNER="$ROOT_DIR/scripts/run_restricted_crawlers.sh"
LOG_FILE="$ROOT_DIR/logs/local_restricted_cron.log"
BEGIN_MARKER="# BEGIN do-scray restricted crawlers"
END_MARKER="# END do-scray restricted crawlers"

if ! command -v crontab >/dev/null 2>&1; then
    echo "O comando 'crontab' não está instalado." >&2
    exit 1
fi

if [[ ! -x "$RUNNER" ]]; then
    echo "O executor não está disponível: $RUNNER" >&2
    exit 1
fi

mkdir -p "$ROOT_DIR/logs" "$ROOT_DIR/state" "$ROOT_DIR/DO" "$ROOT_DIR/reports"

current_crontab="$(mktemp)"
new_crontab="$(mktemp)"
trap 'rm -f "$current_crontab" "$new_crontab"' EXIT

crontab -l >"$current_crontab" 2>/dev/null || true

# Remove somente o bloco gerenciado por este instalador.
awk -v begin="$BEGIN_MARKER" -v end="$END_MARKER" '
    $0 == begin { managed = 1; next }
    $0 == end { managed = 0; next }
    !managed { print }
' "$current_crontab" >"$new_crontab"

{
    echo "$BEGIN_MARKER"
    echo "0 19 * * * $RUNNER >> $LOG_FILE 2>&1"
    echo "$END_MARKER"
} >>"$new_crontab"

crontab "$new_crontab"

timezone="$(timedatectl show --property=Timezone --value 2>/dev/null || true)"
echo "Cron instalado: CISMETRO e Boituva serão executados diariamente às 19:00."
echo "Log do agendamento: $LOG_FILE"
if [[ -n "$timezone" ]]; then
    echo "Fuso horário usado pelo cron: $timezone"
fi
echo
echo "Entrada instalada:"
sed -n "/^${BEGIN_MARKER//\//\\\/}$/,/^${END_MARKER//\//\\\/}$/p" "$new_crontab"
