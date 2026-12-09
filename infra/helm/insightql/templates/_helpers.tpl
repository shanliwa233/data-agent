{{- define "insightql.name" -}}
{{- printf "%s-insightql" .Release.Name -}}
{{- end -}}

{{- define "insightql.uniauthName" -}}
{{- printf "%s-uniauth" .Release.Name -}}
{{- end -}}

{{- define "insightql.labels" -}}
app.kubernetes.io/name: insightql
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
app.kubernetes.io/part-of: text2sql
{{- end -}}
