exit_after_auth = true
vault {
  address = "https://vault:8200"
  ca_cert = "/tls/ca.crt"
}
auto_auth {
  method "approle" {
    config = {
      role_id_file_path = "/auth/role_id"
      secret_id_file_path = "/auth/secret_id"
      remove_secret_id_file_after_reading = false
    }
  }
}
template_config {
  exit_on_retry_failure = true
}
template {
  contents = <<EOT
{{- with secret "bankflow/data/database" -}}{{ .Data.data.password }}{{- end -}}
EOT
  destination = "/rendered/password"
  perms = "0444"
  backup = false
  error_on_missing_key = true
}
