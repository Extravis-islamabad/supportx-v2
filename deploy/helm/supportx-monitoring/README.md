# supportx-monitoring

The on-prem monitoring bundle for SupportX (WP-014b; D-037, D-038 item 4). It is a separate chart
in its own namespace. SaaS does not install it, and the app chart (`deploy/helm/supportx`) has no
switch for it.

## What this release contains

- **VictoriaMetrics single-node** (the open-source image, Apache-2.0, pinned by tag and digest),
  with a volume and 30 days of retention by default. It scrapes:

  | Job | Where | Port |
  |---|---|---|
  | `supportx` | every SupportX pod (API and workers) | 9464 |
  | `keycloak` | Keycloak's management port | 9000 |
  | `cnpg` | the release's CloudNativePG instances | 9187 |
  | `cnpg-operator` | the CloudNativePG operator (`cnpg-system`) | 8080 |
  | `nats` | the NATS exporter sidecar | 7777 |
  | `valkey` | the Valkey exporter sidecar (single-node, and each HA Valkey pod) | 9121 |
  | `victoriametrics` | itself (localhost) | 8428 |

  Off for now: `centrifugo` (the app chart doesn't admit other namespaces on 8000 yet),
  `temporal` (no ingress rule for 9090 yet) and `kubelet` (needs a ClusterRole; the chart
  refuses it).
- **Alert rules as data**: `files/rules/*.yaml` (groups `supportx-api`, `supportx-events`,
  `supportx-data`, `supportx-identity`, `supportx-platform`), shipped as the ConfigMap
  `<release>-rules`. **Nothing evaluates them yet.** Each rule links to its section in
  [docs/runbooks/alerts.md](../../../docs/runbooks/alerts.md).
- **Least privilege**: target discovery reads pods, endpoints and services in the SupportX
  namespace and the CloudNativePG namespace only (a Role in each, no ClusterRole). NetworkPolicies
  deny ingress except VictoriaMetrics' 8428 from this namespace. Egress is limited to DNS, the
  Kubernetes API and the scraped metrics ports. The pod runs as non-root with a read-only root
  filesystem, no capabilities and the RuntimeDefault seccomp profile.

There is no PodDisruptionBudget, because there is only one copy.

## Install

The app chart first. Then, with the same release name and namespace values:

```sh
helm install supportx-monitoring deploy/helm/supportx-monitoring \
  --namespace supportx-monitoring --create-namespace \
  -f deploy/helm/supportx-monitoring/values-single-node.yaml \
  --set supportx.namespace=supportx --set supportx.release=supportx
```

The Roles live in the SupportX and CloudNativePG namespaces, so the installing user needs rights
there too. `helm template` and GitOps tools can't read the control plane's addresses: set
`networkPolicies.kubeApiCidrs` (see `kubectl get endpointslice -n default kubernetes`).

Air-gapped: set `images.registry` to your mirror (for example `zot.local`). The image keeps its
digest, so the mirror must carry that exact image.

| Values file | For |
|---|---|
| `values-single-node.yaml` | the single-node appliance: 30 days, 20 GiB |
| `values-ha.yaml` | HA installs. Render-only for now: still one VictoriaMetrics copy, more storage |
| `values-ci.yaml` | CI's k3d cluster: 1 day, 1 GiB, small requests |

## Next

1. **vmalert and Alertmanager**, after the product owner answers A1 and A3. They will be added
   behind `vmalert.enabled` and `alertmanager.enabled`. These are TODO blocks in `values.yaml`
   for now, with no templates.
2. A nightly k3d fault test that proves the alerts fire.
3. After Release 1: logs (VictoriaLogs), dashboards (Perses), traces (Jaeger),
   kube-state-metrics and node-exporter (A5, A6).

## Checks

`make chart-lint` lints and renders every profile and validates it with kubeconform. It compares
the single-node render with `tests/golden/single-node.yaml` (run `UPDATE_GOLDEN=1 make chart-lint`
after a reviewed change), keeps the release under its size budget, checks that the air-gapped
render has no public registry, and runs `deploy/scripts/check-alert-rules.py`.
