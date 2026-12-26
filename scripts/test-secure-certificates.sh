#!/usr/bin/env bash
# Isolated certificate regression: never touch the live lab directory.
set -euo pipefail
cd "$(dirname "$0")/.."
source_script="$PWD/scripts/prepare-secure.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/scripts"
cp "$source_script" "$work/scripts/"
cd "$work"
bash scripts/prepare-secure.sh
dir=.bankflow-secure
strict_verify() {
  openssl verify -x509_strict -purpose sslserver -verify_ip 127.0.0.1 -CAfile "$dir/ca.crt" "$dir/web.crt"
  openssl verify -x509_strict -purpose sslserver -verify_hostname db -CAfile "$dir/ca.crt" "$dir/db.crt"
}
strict_verify
# Copy protected state only into this disposable directory for byte comparison.
mkdir before
for name in ca.crt ca.key web.key db.key maker checker jwt db_password repl_password; do
  cp "$dir/$name" "before/$name"
done
# Emulate a legacy certificate with no AKI even on a newer OpenSSL.
openssl req -new -key "$dir/web.key" -subj /CN=web -out legacy.csr
cat > legacy.ext <<'CONF'
basicConstraints=critical,CA:false
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:localhost,IP:127.0.0.1
subjectKeyIdentifier=hash
authorityKeyIdentifier=none
CONF
if ! openssl x509 -req -in legacy.csr -CA "$dir/ca.crt" -CAkey "$dir/ca.key" \
  -set_serial 12345 -days 30 -sha256 -extfile legacy.ext -out legacy.crt; then
  # OpenSSL versions predating automatic AKI insertion may not accept "none".
  sed '/^authorityKeyIdentifier=/d' legacy.ext > legacy-old.ext
  openssl x509 -req -in legacy.csr -CA "$dir/ca.crt" -CAkey "$dir/ca.key" \
    -set_serial 12345 -days 30 -sha256 -extfile legacy-old.ext -out legacy.crt
fi
mv -f legacy.crt "$dir/web.crt"
if openssl verify -x509_strict -CAfile "$dir/ca.crt" "$dir/web.crt"; then
  echo "Strict verification unexpectedly accepted legacy certificate" >&2; exit 1
fi
if bash scripts/prepare-secure.sh; then
  echo "Legacy certificates should require explicit renewal" >&2; exit 1
fi
bash scripts/prepare-secure.sh --renew-certificates
strict_verify
for name in ca.crt ca.key web.key db.key maker checker jwt db_password repl_password; do
  cmp "$dir/$name" "before/$name"
done
bash scripts/prepare-secure.sh
echo "PASS: strict certificates, legacy rejection, renewal and unchanged CA/keys/credentials"
