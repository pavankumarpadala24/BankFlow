#!/usr/bin/env bash
# Generate local CA, leaf keys and Vault lab leaf keys; never print credentials.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
dir=.bankflow-vault
renew=false
case "${1:-}" in
  "") ;;
  --renew-certificates) renew=true ;;
  *) echo "Usage: $0 [--renew-certificates]" >&2; exit 2 ;;
esac
if [[ $# -gt 1 ]]; then echo "Unexpected arguments." >&2; exit 2; fi

verify_leaves() {
  local ca=$1 web=$2 db=$3 vault=$4 cert
  openssl verify -purpose sslserver -CAfile "$ca" "$web" "$db" "$vault" >/dev/null || return 1
  # Older LibreSSL does not expose -x509_strict; check these required leaf
  # extensions explicitly and use strict Python verification in secure-check.py.
  for cert in "$web" "$db" "$vault"; do
    local extensions
    extensions=$(openssl x509 -in "$cert" -noout -text) || return 1
    [[ "$extensions" == *"Authority Key Identifier"* && "$extensions" == *"Subject Key Identifier"* ]] || return 1
  done
}

make_leaf() {
  local name=$1 san=$2 key=$3
  printf 'basicConstraints=critical,CA:false\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=%s\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n' "$san" > "$tmp/$name.ext"
  openssl req -new -sha256 -subj "/CN=$name" -key "$key" \
    -out "$tmp/$name.csr" 2>/dev/null
  openssl x509 -req -in "$tmp/$name.csr" -CA "$ca" -CAkey "$ca_key" \
    -set_serial "0x$(openssl rand -hex 16)" -days 30 -sha256 \
    -extfile "$tmp/$name.ext" -out "$tmp/$name.crt" 2>/dev/null
}

if [[ -d "$dir" ]]; then
  for f in ca.crt ca.key web.crt web.key db.crt db.key vault.crt vault.key; do
    [[ -s "$dir/$f" ]] || { echo "Incomplete private lab directory; inspect before regenerating." >&2; exit 1; }
  done
  if ! "$renew"; then
    if ! verify_leaves "$dir/ca.crt" "$dir/web.crt" "$dir/db.crt" "$dir/vault.crt"; then
      echo "Existing TLS certificates need renewal. Stop the Vault Compose project (without -v), then run bash scripts/prepare-vault.sh --renew-certificates." >&2
      exit 1
    fi
    echo "Keeping existing private Vault lab certificates."
    exit 0
  fi
  # Caller must stop containers first: mounted files may otherwise use old inodes.
  tmp=$(mktemp -d "$dir/.renew.XXXXXXXX")
  trap 'rm -rf "$tmp"' EXIT
  ca="$dir/ca.crt"
  ca_key="$dir/ca.key"
  make_leaf web 'DNS:localhost,IP:127.0.0.1' "$dir/web.key"
  make_leaf db 'DNS:db' "$dir/db.key"
  make_leaf vault 'DNS:vault,IP:127.0.0.1' "$dir/vault.key"
  verify_leaves "$ca" "$tmp/web.crt" "$tmp/db.crt" "$tmp/vault.crt"
  chmod 444 "$tmp"/{web.crt,db.crt,vault.crt}
  mv -f "$tmp/web.crt" "$dir/web.crt"
  mv -f "$tmp/db.crt" "$dir/db.crt"
  mv -f "$tmp/vault.crt" "$dir/vault.crt"
  echo "Renewed three server certificates; existing CA, keys and credentials preserved."
  exit 0
fi
if "$renew"; then echo "No existing private lab to renew. Run bash scripts/start-vault.sh first." >&2; exit 1; fi

tmp=$(mktemp -d .bankflow-vault.tmp.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
cat > "$tmp/ca.cnf" <<'CONF'
[req]
distinguished_name=dn
x509_extensions=ca
prompt=no
[dn]
CN=BankFlow Vault lab CA
[ca]
basicConstraints=critical,CA:true
keyUsage=critical,keyCertSign,cRLSign
subjectKeyIdentifier=hash
CONF
ca="$tmp/ca.crt"
ca_key="$tmp/ca.key"
openssl req -new -x509 -newkey rsa:2048 -nodes -sha256 -days 365 \
  -config "$tmp/ca.cnf" -keyout "$ca_key" -out "$ca" 2>/dev/null
for name in web db vault; do
  openssl genrsa -out "$tmp/$name.key" 2048 2>/dev/null
done
make_leaf web 'DNS:localhost,IP:127.0.0.1' "$tmp/web.key"
make_leaf db 'DNS:db' "$tmp/db.key"
make_leaf vault 'DNS:vault,IP:127.0.0.1' "$tmp/vault.key"
verify_leaves "$ca" "$tmp/web.crt" "$tmp/db.crt" "$tmp/vault.crt"
chmod 444 "$tmp"/{ca.crt,web.crt,web.key,db.crt,db.key,vault.crt,vault.key}
chmod 600 "$tmp/ca.key"
rm -f "$tmp"/*.csr "$tmp"/*.ext "$tmp"/ca.cnf
mkdir -m 700 "$tmp/api-role" "$tmp/db-role"
mv "$tmp" "$dir"
trap - EXIT
echo "Created private TLS certificates; application credentials will be generated inside the Vault bootstrap."
