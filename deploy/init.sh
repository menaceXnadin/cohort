#!/bin/sh
# Writes .env with new secrets for this server: ./init.sh cohort.example.edu
set -eu
cd "$(dirname "$0")"
case "${1:-}" in
  "" | *[!a-zA-Z0-9.-]*) echo "Usage: ./init.sh <public name, such as cohort.example.edu>" >&2; exit 1 ;;
esac
if [ -e .env ]; then
  echo ".env already exists. Nothing was changed." >&2 # a new password would lock the app out of its database
  exit 1
fi
secret() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; }
umask 077
cat > .env <<END
# Secrets of this server. Keep a copy somewhere safe: they are not in the backups.
SITE_ADDRESS=$1
POSTGRES_PASSWORD=$(secret)
SECRET_KEY=$(secret)
END
echo "Wrote .env. Next: docker compose up -d --build"
