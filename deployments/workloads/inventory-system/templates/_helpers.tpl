{{- define "inventory-system.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "inventory-system.image" -}}
{{- $registry := .registry | default "" -}}
{{- if $registry }}{{ $registry }}/{{ end }}{{ .repository }}:{{ .tag }}
{{- end }}

{{/* The Secret holding the database URLs: a hand-made one, or the chart's own for the local Postgres. */}}
{{- define "inventory-system.secretName" -}}
{{- if .Values.existingSecret -}}
{{ .Values.existingSecret }}
{{- else if .Values.postgres.enabled -}}
{{ .Release.Name }}-env
{{- else -}}
{{ fail "Set existingSecret, or postgres.enabled=true for the chart's local database" }}
{{- end -}}
{{- end }}
