{{/*
The name of the chart, or the one given as nameOverride.
*/}}
{{- define "blob-serve.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
The name of the objects: the release name and the name of the chart, unless the release
name already holds it. With nameOverride "serve" and the release "blob" it is "blob-serve".
*/}}
{{- define "blob-serve.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Chart name and version, as one of the labels.
*/}}
{{- define "blob-serve.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
The labels of every object.
*/}}
{{- define "blob-serve.labels" -}}
helm.sh/chart: {{ include "blob-serve.chart" . }}
{{ include "blob-serve.selectorLabels" . }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
The labels that select the pods: the Service and the Deployment share them.
*/}}
{{- define "blob-serve.selectorLabels" -}}
app.kubernetes.io/name: {{ include "blob-serve.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}
