### 2026-12-06 — WP-014b PR 1: the on-prem monitoring chart (lane B, Release 1)

**Built (branch `feat/wp-014b-monitoring-chart`, no migration).** A separate chart,
`deploy/helm/supportx-monitoring`, in its own namespace. It contains VictoriaMetrics single-node
(open-source v1.157.0, pinned by tag and digest, with a registry override for air-gapped
mirrors), a scrape config limited to the SupportX and CloudNativePG namespaces (namespaced Roles,
no ClusterRole), and NetworkPolicies. It also ships 18 alert rules in five groups as a ConfigMap,
which nothing evaluates yet. `docs/runbooks/alerts.md` has one section per rule. `make chart-lint`
covers the chart per profile (single-node, ha, ci) with kubeconform, a golden file, its own size
budget, refusals, an air-gap check and `deploy/scripts/check-alert-rules.py` (also run by
`backend/tests/test_chart_monitoring.py`). The app chart is unchanged: its metrics ports already
admit every namespace.

**Left out (no exported metric):** AuditVerificationFailure and ClamavSignaturesStale. Their
instruments use OpenTelemetry's global meter, which no process gives a provider, so they never
reach `/metrics`.

**Waiting:** A1 (Alertmanager), A3 (vmalert, vmagent, vmalert-tool), A5/A6 (kube-state-metrics,
node-exporter).
