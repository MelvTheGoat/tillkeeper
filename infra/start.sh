#!/bin/bash
# Builds and starts the version that is checked out here, on a server. Running it again is safe.
# It needs DOMAIN, EMAIL and SECRET from /etc/tillkeeper.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
if [ -f /etc/tillkeeper ]; then
  set -a && . /etc/tillkeeper && set +a
fi
export COMPOSE_FILE=compose.yaml:compose.server.yaml COMPOSE_PROFILES=playground,monitoring
export COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-tillkeeper}"
export KEYS="${KEYS:-/run/tillkeeper}" # In memory, so no key is ever on the disk.

build() {
  # Some settings are needed even to build, but only the real start uses their values.
  DATABASE_PASSWORD=x SERVICE_PASSWORD=x SIGNER_SECRET=x SHOP_WALLET=x docker compose build --quiet
}

make_keys() {
  echo "This server has no keys yet. Making them."
  local run=(docker run --rm --network none --user 0 -v "$KEYS:/keys")
  "${run[@]}" "$COMPOSE_PROJECT_NAME-api" python -m tillkeeper.service new-keys /keys
  "${run[@]}" "$COMPOSE_PROJECT_NAME-facilitator" python -m tillkeeper_demo.keys /keys
  for name in database service signer; do openssl rand -hex 24 > "$KEYS/$name.password"; done
  (cd "$KEYS" && for file in *; do
    jq -Rs --arg name "$file" '{($name): .}' "$file"
  done | jq -s add) > "$KEYS/.all"
  aws secretsmanager put-secret-value --secret-id "$SECRET" \
    --secret-string "file://$KEYS/.all" > /dev/null
  rm "$KEYS/.all"
}

read_keys() {
  aws secretsmanager get-secret-value --secret-id "$SECRET" --query SecretString --output text |
    jq -r 'to_entries[] | [.key, (.value | @base64)] | @tsv' |
    while read -r name value; do base64 -d <<< "$value" > "$KEYS/$name"; done
}

build
mkdir -p "$KEYS"
# Only a secret that never had a value gets new keys. If we cannot ask, stop: new keys would lock us
# out of the old database and wallet.
versions=$(aws secretsmanager list-secret-version-ids --secret-id "$SECRET" \
  --query 'length(Versions)' --output text)
if [ "$versions" = 0 ]; then make_keys; else read_keys; fi
chmod 444 "$KEYS"/* # Containers run as other users. Nobody else can open the folder.

DATABASE_PASSWORD=$(cat "$KEYS/database.password")
SERVICE_PASSWORD=$(cat "$KEYS/service.password")
SIGNER_SECRET=$(cat "$KEYS/signer.password")
SHOP_WALLET=$(cat "$KEYS/shop.address")
export DATABASE_PASSWORD SERVICE_PASSWORD SIGNER_SECRET SHOP_WALLET

# The tables belong to one database user, and the service runs as another one with fewer rights.
docker compose up --detach --wait postgres redis
docker compose exec -T postgres psql -qU postgres -v ON_ERROR_STOP=1 << SQL
SELECT 'CREATE USER tillkeeper_service'
  WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'tillkeeper_service') \gexec
ALTER USER tillkeeper_service PASSWORD '$SERVICE_PASSWORD';
SQL
docker compose run --rm --no-deps \
  -e TILLKEEPER_DATABASE_URL="postgresql://postgres:$DATABASE_PASSWORD@postgres/postgres" \
  api python -m tillkeeper.service migrate --app-user tillkeeper_service

docker compose up --detach --wait --remove-orphans
docker image prune --force > /dev/null
echo "Tillkeeper runs on https://$DOMAIN"
