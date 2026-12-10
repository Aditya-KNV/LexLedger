{{- define "lexledger.labels" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/part-of: lexledger
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
{{- end }}

{{/* Digest when known (what was signed and verified), otherwise the tag. */}}
{{- define "lexledger.image" -}}
{{- $image := .root.Values.image -}}
{{- $repository := printf "%s/%s/%s" $image.registry $image.repositoryPrefix .name -}}
{{- if .service.digest -}}
{{ $repository }}@{{ .service.digest }}
{{- else -}}
{{ $repository }}:{{ $image.tag }}
{{- end -}}
{{- end }}

{{- define "lexledger.containerSecurity" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop: [ALL]
{{- end }}

{{- define "lexledger.databaseEnv" -}}
- name: POSTGRES_PASSWORD
  valueFrom:
    secretKeyRef: {name: {{ .root.Values.existingSecret }}, key: POSTGRES_PASSWORD}
{{- if eq .service.runtime "python" }}
- name: DATABASE_URL
  value: postgresql://lexledger:$(POSTGRES_PASSWORD)@postgres:5432/lexledger
{{- else }}
- name: DATABASE_JDBC_URL
  value: jdbc:postgresql://postgres:5432/lexledger
- name: DATABASE_USER
  value: lexledger
- name: DATABASE_PASSWORD
  value: $(POSTGRES_PASSWORD)
{{- end }}
{{- end }}
