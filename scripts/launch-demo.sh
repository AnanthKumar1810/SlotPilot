#!/usr/bin/env bash
# First installation on a dedicated Docker host with DNS pointing here.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
domain=${1:-}
if [[ $# != 1 || ${#domain} -gt 253 || ! $domain =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$ ]]; then
  echo "Supply a single lowercase DNS hostname without a scheme, port or path." >&2
  exit 2
fi
envfile="$HOME/slotpilot.env"
if [[ -e "$envfile" || -L "$envfile" ]]; then
  echo "Existing environment detected. Use the recovery or upgrade instructions in deploy/README.md." >&2
  exit 1
fi
for tool in docker openssl curl; do command -v "$tool" >/dev/null; done
docker compose version >/dev/null
docker info >/dev/null
# Avoid accidentally inheriting another project's secrets.
unset DB_PASSWORD API_PASSWORD READER_PASSWORD AGENT_PASSWORD API_TOKEN PUBLIC_HOST AGENT_MODEL AGENT_MODEL_URL AGENT_MODEL_KEY AGENT_EXPLICIT_ROUTING
tmp=$(mktemp "$HOME/.slotpilot.XXXXXXXX")
trap 'rm -f "$tmp"' EXIT
{
  echo "PUBLIC_HOST=$domain"
  for name in DB_PASSWORD API_PASSWORD READER_PASSWORD AGENT_PASSWORD API_TOKEN; do
    secret=$(openssl rand -hex 32)
    [[ $secret =~ ^[a-f0-9]{64}$ ]]
    printf '%s=%s\n' "$name" "$secret"
  done
} > "$tmp"
ln "$tmp" "$envfile"
compose=(docker compose --env-file "$envfile" -f deploy/compose.yaml)
"${compose[@]}" --profile setup config -q
"${compose[@]}" --profile setup run --build --rm provision
"${compose[@]}" up -d --build web ingress
base="https://$domain"
ready=$(curl --write-out "%{http_code}" --fail --silent --show-error --retry 30 --retry-all-errors --retry-delay 3 --max-time 8 "$base/ready")
if [[ $ready != '{"status":"ready"}200' ]]; then
  echo "Unexpected readiness response. Verify DNS and inspect Caddy and gateway logs." >&2
  exit 1
fi
# Verify internal services. A separate external client must still verify public auth.
"${compose[@]}" exec -T -e BASE_URL=http://127.0.0.1:10000 web python -m deploy.verify
printf '\nREST docs  %s/docs\nMCP  %s/mcp\nChat  %s/agent/chat\n' "$base" "$base" "$base"
echo "Protect $envfile. Verify authenticated access from a separate machine before sharing links."
