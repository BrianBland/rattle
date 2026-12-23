#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# test-tls.sh: runs stack/guide/test.py against a real PostgreSQL that speaks TLS. It makes two roots and a server
# certificate for `localhost` (ECDSA P-384, like the certificates of a hosted database), starts the `postgres`
# image in a container that takes TLS 1.3 only and a password proof with SCRAM-SHA-256, and runs the test with
# PGSSLMODE=verify-full, the right root, and a second root to be refused. The server ends a session that has been idle
# for 20 seconds, as a hosted database does when it goes to sleep. The container and the folder are removed
# at the end. Needs docker, openssl, python3 and rustc (what test.py itself needs).
#
# GUIDE_TEST_COMMAND replaces the command that runs the test (default `python3 -B stack/guide/test.py`), for a
# machine where the compiler is in a container of its own. IMAGE is the PostgreSQL image (default postgres:17).
set -euo pipefail
cd "$(dirname "$0")/../.."
image=${IMAGE:-postgres:17}
dir=$(mktemp -d)
name=guide-pg-tls-$$
trap 'docker rm -f "$name" > /dev/null 2>&1 || true; rm -rf "$dir"' EXIT

root() { # root NAME: a self-signed CA key and certificate
  openssl ecparam -name secp384r1 -genkey -noout -out "$dir/$1.key"
  openssl req -new -x509 -key "$dir/$1.key" -sha384 -days 2 -subj "/CN=Guide Test $1" -out "$dir/$1.pem" \
    -addext basicConstraints=critical,CA:TRUE -addext keyUsage=critical,keyCertSign
}
root root
root other
openssl ecparam -name secp384r1 -genkey -noout -out "$dir/server.key"
openssl req -new -key "$dir/server.key" -subj "/CN=localhost" -out "$dir/server.csr"
printf 'subjectAltName=DNS:localhost\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n' > "$dir/server.ext"
openssl x509 -req -in "$dir/server.csr" -CA "$dir/root.pem" -CAkey "$dir/root.key" -CAcreateserial -sha384 -days 2 \
  -extfile "$dir/server.ext" -out "$dir/server.pem"
chmod 644 "$dir"/*

port=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
docker run -d --name "$name" --cpus 1 --memory 1g -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=guide \
  -e POSTGRES_HOST_AUTH_METHOD=scram-sha-256 -e POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 \
  -v "$dir:/certs:ro" -p "127.0.0.1:$port:5432" --entrypoint bash "$image" -c '
    install -o postgres -g postgres -m 600 /certs/server.key /var/lib/postgresql/server.key
    install -o postgres -g postgres -m 644 /certs/server.pem /var/lib/postgresql/server.pem
    exec docker-entrypoint.sh postgres -c ssl=on -c ssl_cert_file=/var/lib/postgresql/server.pem \
      -c ssl_key_file=/var/lib/postgresql/server.key -c ssl_min_protocol_version=TLSv1.3 -c idle_session_timeout=20000' > /dev/null
# the image starts a server for the set-up first, then the real one: wait until the real one answers over TCP
for _ in $(seq 120); do
  if docker exec -e PGPASSWORD=secret "$name" psql "host=localhost port=5432 user=postgres dbname=guide sslmode=require" -At -c 'show ssl' 2> /dev/null | grep -qx on; then
    break
  fi
  sleep 1
done
docker exec -e PGPASSWORD=secret "$name" psql "host=localhost port=5432 user=postgres dbname=guide sslmode=require" -At -c 'show ssl' | grep -qx on

export PGHOST=localhost PGPORT=$port PGUSER=postgres PGPASSWORD=secret PGDATABASE=guide
export PGSSLMODE=verify-full PGSSLROOTCERT="$dir/root.pem" GUIDE_OTHER_ROOT="$dir/other.pem"
export GUIDE_SERVER_ENDS_IDLE=1
bash -c "${GUIDE_TEST_COMMAND:-python3 -B stack/guide/test.py}"
