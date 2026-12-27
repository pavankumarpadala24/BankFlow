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
{{- with secret "bankflow/data/api" -}}{{ .Data.data.maker }}{{- end -}}
EOT
  destination = "/rendered/MAKER_PASSWORD"
  perms = "0444"
  backup = false
  error_on_missing_key = true
}
template {
  contents = <<EOT
{{- with secret "bankflow/data/api" -}}{{ .Data.data.checker }}{{- end -}}
EOT
  destination = "/rendered/CHECKER_PASSWORD"
  perms = "0444"
  backup = false
  error_on_missing_key = true
}
template {
  contents = <<EOT
{{- with secret "bankflow/data/api" -}}{{ .Data.data.jwt }}{{- end -}}
EOT
  destination = "/rendered/BANKFLOW_JWT_SECRET"
  perms = "0444"
  backup = false
  error_on_missing_key = true
}
template {
  contents = <<EOT
{{- with secret "bankflow/data/database" -}}{{ .Data.data.password }}{{- end -}}
EOT
  destination = "/rendered/spring.datasource.password"
  perms = "0444"
  backup = false
  error_on_missing_key = true
}
