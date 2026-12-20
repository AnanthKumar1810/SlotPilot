#!/usr/bin/env bash
# Configure a dedicated seeded demo after launch-demo.sh, without shell history secrets.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
file="$HOME/slotpilot.env"
[[ -f "$file" && ! -L "$file" ]] || { echo "Run launch-demo.sh first"; exit 1; }
unset AGENT_MODEL AGENT_MODEL_URL AGENT_MODEL_KEY AGENT_EXPLICIT_ROUTING SLOTPILOT_DEMO_NAMES
read -rp "Trusted HTTPS chat completions URL (full endpoint): " url
read -rp "Hosted model ID: " model
read -rsp "Provider API key (hidden): " key
echo
endpoint='^https://[a-zA-Z0-9.-]+(:[0-9]+)?/[a-zA-Z0-9._/-]+([?][a-zA-Z0-9._~%+=&/-]+)?$'
[[ $url =~ $endpoint && $model =~ ^[a-zA-Z0-9._/:-]+$ && $key =~ ^[a-zA-Z0-9._~+/=-]+$ ]] || { echo "Invalid URL, model or key format"; exit 2; }
tmp=$(mktemp "$HOME/.slotpilot-hosted.XXXXXXXX")
trap 'rm -f "$tmp"' EXIT
grep -Ev '^(AGENT_MODEL|AGENT_MODEL_URL|AGENT_MODEL_KEY|AGENT_EXPLICIT_ROUTING|SLOTPILOT_DEMO_NAMES)=' "$file" > "$tmp"
printf '\nAGENT_MODEL_URL=%s\nAGENT_MODEL=%s\nAGENT_MODEL_KEY=%s\nAGENT_EXPLICIT_ROUTING=0\nSLOTPILOT_DEMO_NAMES=1\n' "$url" "$model" "$key" >> "$tmp"
unset key
docker compose --env-file "$tmp" -f deploy/compose.yaml config -q
cp -p "$file" "$tmp.backup"
chmod 600 "$tmp.backup"
echo "Private rollback file: $tmp.backup"
mv "$tmp" "$file"
docker compose --env-file "$file" -f deploy/compose.yaml up -d --build web ingress
echo "Wait for /ready, then run python -m deploy.verify and python -m deploy.reviewer from another machine."
