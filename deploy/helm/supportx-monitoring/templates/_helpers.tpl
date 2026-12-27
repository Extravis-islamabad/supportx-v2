{{/* Common labels (the app chart's convention, with this chart's name). */}}
{{- define "monitoring.labels" -}}
app.kubernetes.io/name: supportx-monitoring
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
app.kubernetes.io/version: {{ .root.Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
app.kubernetes.io/part-of: supportx
helm.sh/chart: {{ printf "%s-%s" .root.Chart.Name .root.Chart.Version }}
{{- end -}}

{{- define "monitoring.selectorLabels" -}}
app.kubernetes.io/name: supportx-monitoring
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{/*
Image reference: repository:tag@digest, with images.registry replacing the repository's registry
(its first path segment when that names a host), as the app chart does. Tag and digest are both
required: the digest is what is pulled, the tag says which release it is.
*/}}
{{- define "monitoring.image" -}}
{{- $img := index .root.Values.images .name -}}
{{- $repo := required (printf "images.%s.repository is required" .name) $img.repository -}}
{{- if .root.Values.images.registry -}}
{{- $repo = printf "%s/%s" .root.Values.images.registry (regexReplaceAll "^([^/]*[.:][^/]*|localhost)/" $repo "") -}}
{{- end -}}
{{- $tag := required (printf "images.%s.tag is required" .name) $img.tag -}}
{{- if not (regexMatch "^sha256:[0-9a-f]{64}$" (toString $img.digest)) -}}
{{- fail (printf "images.%s.digest must be sha256:<64 hex digits> (got %q)" .name (toString $img.digest)) -}}
{{- end -}}
{{- if contains "enterprise" $tag -}}
{{- fail (printf "images.%s.tag %q: the open-source VictoriaMetrics image only (D-038), never -enterprise" .name $tag) -}}
{{- end -}}
{{- printf "%s:%s@%s" $repo $tag $img.digest -}}
{{- end -}}

{{- define "monitoring.pullSecrets" -}}
{{- with .Values.images.pullSecrets }}
imagePullSecrets:
{{- range . }}
  - name: {{ . }}
{{- end }}
{{- end }}
{{- end -}}

{{/* The namespaces this chart discovers targets in (a Role in each). */}}
{{- define "monitoring.scrapedNamespaces" -}}
{{- $j := .Values.scrape.jobs -}}
{{- $ns := list -}}
{{- if or $j.supportx.enabled $j.keycloak.enabled $j.cnpg.enabled $j.nats.enabled $j.valkey.enabled $j.centrifugo.enabled $j.temporal.enabled -}}
{{- $ns = append $ns .Values.supportx.namespace -}}
{{- end -}}
{{- if $j.cnpgOperator.enabled -}}
{{- $ns = append $ns .Values.cnpg.operatorNamespace -}}
{{- end -}}
{{- toJson (uniq $ns) -}}
{{- end -}}

{{/* The release namespace's metrics ports this chart scrapes (the egress allow-list). */}}
{{- define "monitoring.supportxPorts" -}}
{{- $j := .Values.scrape.jobs -}}
{{- $p := list -}}
{{- if $j.supportx.enabled }}{{ $p = append $p 9464 }}{{ end -}}
{{- if $j.keycloak.enabled }}{{ $p = append $p 9000 }}{{ end -}}
{{- if $j.cnpg.enabled }}{{ $p = append $p 9187 }}{{ end -}}
{{- if $j.nats.enabled }}{{ $p = append $p 7777 }}{{ end -}}
{{- if $j.valkey.enabled }}{{ $p = append $p 9121 }}{{ end -}}
{{- if $j.centrifugo.enabled }}{{ $p = append $p 8000 }}{{ end -}}
{{- if $j.temporal.enabled }}{{ $p = append $p 9090 }}{{ end -}}
{{- toJson $p -}}
{{- end -}}
