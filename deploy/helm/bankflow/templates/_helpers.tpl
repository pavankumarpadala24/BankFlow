{{- define "bankflow.labels" -}}
app.kubernetes.io/name: bankflow
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}
{{- define "bankflow.selector" -}}
app.kubernetes.io/name: bankflow
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}
