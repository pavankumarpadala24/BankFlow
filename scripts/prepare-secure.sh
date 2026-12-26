#!/usr/bin/env bash
# Generate local CA, leaf keys and file-backed secrets; never print credentials.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
dir=.bankflow-secure
if [[ -d "$dir" ]]; then
  for f in ca.crt ca.key web.crt web.key db.crt db.key maker checker jwt db_password repl_password; do
    [[ -s "$dir/$f" ]] || { echo "Incomplete private lab directory; inspect before regenerating." >&2; exit 1; }
  done
  openssl verify -CAfile "$dir/ca.crt" "$dir/web.crt" "$dir/db.crt" >/dev/null
  echo "Keeping existing private lab certificates and secrets."
  exit 0
fi
tmp=$(mktemp -d .bankflow-secure.tmp.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
cat > "$tmp/ca.cnf" <<'CONF'
[req]
distinguished_name=dn
x509_extensions=ca
prompt=no
[dn]
CN=BankFlow local development CA
[ca]
basicConstraints=critical,CA:true
keyUsage=critical,keyCertSign,cRLSign
subjectKeyIdentifier=hash
CONF
openssl req -new -x509 -newkey rsa:2048 -nodes -sha256 -days 365 \
  -config "$tmp/ca.cnf" -keyout "$tmp/ca.key" -out "$tmp/ca.crt" 2>/dev/null
make_leaf() {
  local name=$1 san=$2
  printf 'basicConstraints=critical,CA:false\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=%s\n' "$san" > "$tmp/$name.ext"
  openssl req -new -newkey rsa:2048 -nodes -sha256 -subj "/CN=$name" \
    -keyout "$tmp/$name.key" -out "$tmp/$name.csr" 2>/dev/null
  openssl x509 -req -in "$tmp/$name.csr" -CA "$tmp/ca.crt" -CAkey "$tmp/ca.key" \
    -CAcreateserial -days 30 -sha256 -extfile "$tmp/$name.ext" -out "$tmp/$name.crt" 2>/dev/null
}
make_leaf web 'DNS:localhost,IP:127.0.0.1'
make_leaf db 'DNS:db'
for name in maker checker db_password repl_password; do
  printf '%s' "$(openssl rand -hex 24)" > "$tmp/$name"
done
printf '%s' "$(openssl rand -base64 32)" > "$tmp/jwt"
# Compose file-backed secrets are read by nonroot UIDs. The enclosing host
# directory is 0700; only the selected file is mounted into each container.
chmod 444 "$tmp"/{ca.crt,web.crt,web.key,db.crt,db.key,maker,checker,jwt,db_password,repl_password}
chmod 600 "$tmp/ca.key"
rm -f "$tmp"/*.csr "$tmp"/*.ext "$tmp"/ca.srl "$tmp"/ca.cnf
mv "$tmp" "$dir"
trap - EXIT
echo "Created private local lab certificates and mounted secret files."
