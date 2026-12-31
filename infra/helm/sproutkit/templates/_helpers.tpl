{{- define "sproutkit.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "sproutkit.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* databaseUrl and natsUrl, or the instances this chart deploys. */}}
{{- define "sproutkit.databaseUrl" -}}
{{- if .Values.databaseUrl -}}
{{- .Values.databaseUrl -}}
{{- else if .Values.postgres.enabled -}}
{{- $password := .Values.postgres.password | toString | urlquery | replace "+" "%20" -}}
{{- printf "postgresql+asyncpg://sproutkit:%s@%s-postgres:5432/sproutkit" $password (include "sproutkit.fullname" .) -}}
{{- else -}}
{{- fail "set databaseUrl, or postgres.enabled=true" -}}
{{- end -}}
{{- end -}}

{{- define "sproutkit.natsUrl" -}}
{{- if .Values.natsUrl -}}
{{- .Values.natsUrl -}}
{{- else if .Values.nats.enabled -}}
{{- printf "nats://%s-nats:4222" (include "sproutkit.fullname" .) -}}
{{- else if eq .Values.eventBusDriver "nats" -}}
{{- fail "set natsUrl, or nats.enabled=true" -}}
{{- end -}}
{{- end -}}
