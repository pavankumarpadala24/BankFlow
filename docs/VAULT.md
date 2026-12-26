# Vault-backed BankFlow local laboratory

This isolated Docker Compose project uses persistent, TLS-protected HashiCorp Vault (not dev mode), KV v2, distinct AppRole policies, and one-shot Vault Agents to render secrets into read-only application mounts. It uses port 8445 for BankFlow and 8205 for Vault, both bound to loopback, with separate database and Vault data volumes. Existing secure and Kubernetes environments are not changed.

## Run on macOS or Linux

Docker Desktop/Engine and Compose v2, Python 3, OpenSSL and curl are required.

```bash
bash scripts/start-vault.sh
python3 scripts/vault-lab.py verify --restart
```

Bootstrap generates a private local CA, initializes a persistent Vault when necessary, unseals it and creates static passwords/JWT material inside Vault. The API AppRole can only read its two KV paths; the database role can only read its database credential. Short-lived tokens authenticate Vault Agents; root and AppRole credentials are never mounted into application containers. Rendered files live in separate named volumes. Application traffic is authenticated over TLS and JDBC verifies the PostgreSQL server certificate.

The verifier tests TLS, scoped token TTLs, negative permission checks, both API replicas, encrypted JDBC, read-only secret mounts, and persistence after Vault restarts. The restart exercise deliberately seals only this disposable Vault instance; existing workloads continue using already-rendered secrets. Operator unseal restores the same KV data. Re-run startup before verification if its one-hour AppRole SecretIDs have expired.

Evidence: `test-results/vault/verification.json`. No application passwords, JWT keys, root token, unseal key, or AppRole SecretIDs are printed or uploaded. Never commit or share `.bankflow-vault/`; it contains confidential lab operator credentials and TLS private keys. Docker daemon access is privileged and can read the rendered secret volumes.

## Stop or renew

```bash
docker compose -f compose.vault.yml -p bankflow-vault stop
```

After stopping only this project, renew the 30-day leaf certificates if required with `bash scripts/prepare-vault.sh --renew-certificates`, then run startup again. It retains the CA, keys, database data and existing Vault secrets. Do not delete the operator file or Vault data volume independently; startup fails closed for inconsistent initialization state.

## Scope and production gaps

This is intentionally a single-node, root-run local Vault using file storage, a private local CA, and one local unseal key/root token kept together in a mode-0600 file under a mode-0700 directory. There is no production HA, independent key custody, auto-unseal/KMS, audit shipping, dynamic database credentials, live secret rotation or automatic application reload. Vault Agents run once and rendered static secrets remain on local named volumes; they are not continuously refreshed. Production use requires secure operators, least-privileged service UIDs, TLS lifecycle management, audit and recovery plans, and appropriate secret rotation. No cloud account is required.
