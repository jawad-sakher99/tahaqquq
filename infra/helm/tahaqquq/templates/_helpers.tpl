{{- define "tahaqquq.selectorLabels" -}}
app.kubernetes.io/name: tahaqquq
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{- define "tahaqquq.labels" -}}
{{ include "tahaqquq.selectorLabels" . }}
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
helm.sh/chart: {{ .root.Chart.Name }}-{{ .root.Chart.Version }}
{{- end }}

{{- define "tahaqquq.tag" -}}
{{ .Values.image.tag | default .Chart.AppVersion }}
{{- end }}

{{/* Pod settings that every workload shares. */}}
{{- define "tahaqquq.podDefaults" -}}
automountServiceAccountToken: false
enableServiceLinks: false
{{- with .Values.imagePullSecrets }}
imagePullSecrets:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end }}

{{- define "tahaqquq.podSecurity" -}}
runAsNonRoot: true
runAsUser: {{ . }}
runAsGroup: {{ . }}
seccompProfile: { type: RuntimeDefault }
{{- end }}

{{- define "tahaqquq.containerSecurity" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities: { drop: [ALL] }
{{- end }}

{{- define "tahaqquq.spread" -}}
- maxSkew: 1
  topologyKey: kubernetes.io/hostname
  whenUnsatisfiable: ScheduleAnyway
  labelSelector:
    matchLabels:
      {{- include "tahaqquq.selectorLabels" . | nindent 6 }}
{{- end }}

{{/* The backend's settings are written into the pods, so changing one replaces the pods. The migration hook runs before any ConfigMap exists. */}}
{{- define "tahaqquq.backendEnv" -}}
- { name: ENVIRONMENT, value: production }
- { name: APP_VERSION, value: {{ include "tahaqquq.tag" . | quote }} }
- { name: LOG_LEVEL, value: {{ .Values.logLevel | quote }} }
- { name: METRICS_PORT, value: "9464" }
- { name: PUBLIC_URL, value: {{ required "publicUrl is required" .Values.publicUrl | quote }} }
- { name: TRUSTED_PROXY_COUNT, value: {{ .Values.trustedProxyCount | quote }} }
- { name: SMTP_HOST, value: {{ required "smtp.host is required" .Values.smtp.host | quote }} }
- { name: SMTP_PORT, value: {{ .Values.smtp.port | quote }} }
- { name: SMTP_STARTTLS, value: {{ .Values.smtp.starttls | quote }} }
- { name: EMAIL_FROM, value: {{ required "emailFrom is required" .Values.emailFrom | quote }} }
{{- range $key := list "DATABASE_URL" "SECRET_KEY" "SMTP_USERNAME" "SMTP_PASSWORD" }}
- name: {{ $key }}
  valueFrom:
    secretKeyRef:
      name: {{ $.Values.existingSecret }}
      key: {{ $key }}
      optional: {{ hasPrefix "SMTP_" $key }}
{{- end }}
{{- end }}
