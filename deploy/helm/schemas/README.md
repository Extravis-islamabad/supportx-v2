# Vendored CRD schemas for kubeconform

`deploy/scripts/chart-lint.sh` validates every rendered profile with kubeconform. Built-in kinds
use kubeconform's default schemas; the **CRDs' schemas are these files**, read from the repository
so the lint needs no network for them (a download that gave up dropped queue run 51748847710,
#1079, 12-25; the coordinator chose vendoring over retries: deterministic, and in line with the
air-gapped direction).

**Source:** [datreeio/CRDs-catalog](https://github.com/datreeio/CRDs-catalog) at commit
`501527ab9c40` (the commit chart-lint.sh pinned before), unchanged, at the catalog's own paths
(`<group>/<kind>_<version>.json`, as kubeconform's `{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}`).
`backend/tests/test_chart_crd_schemas.py` checks each file against the sha256 below.

**Adding one:** when the chart starts rendering another CRD, the lint fails with "could not find
schema"; download that kind's file from the same commit into its group's folder and add its line.
Updating a CRD's version means a new catalog commit: change it here and re-download all of them.

| File | sha256 |
|---|---|
| `barmancloud.cnpg.io/objectstore_v1.json` | `bc4e8f8ad33e925b190e0697c49917193193d6d9f0324e2a02fb91152ce249ff` |
| `cert-manager.io/certificate_v1.json` | `fe38e572b5fd9ec49631044b6c4207863126d0465ce9b6e0673ce200fca471ba` |
| `cert-manager.io/issuer_v1.json` | `5af0fcc3a27a471d3c9e373555a51aff68354e57a9add50d7df38e61d0eaac25` |
| `gateway.networking.k8s.io/gateway_v1.json` | `85575b3a7d79416f8b09658cf6a3f9a6b79544bbf10c4c465c78bdaab1ea0364` |
| `gateway.networking.k8s.io/httproute_v1.json` | `e5692e62edd9b8a14bd2527d0a732e174a649131aa4d47159737dc6527c59ca5` |
| `monitoring.coreos.com/podmonitor_v1.json` | `a33fd47f73be948090327c6d2076f4739217111e1caf8a2999a5562c59eade9c` |
| `postgresql.cnpg.io/cluster_v1.json` | `b58695a447c9be7cc5e49faeba0280ec13a34a7b067ce26ed9f8d616717df960` |
| `postgresql.cnpg.io/database_v1.json` | `4536480e580227a97c54f730bdd299c332af5a84b72a25261e741bdd4e3b6495` |
| `postgresql.cnpg.io/pooler_v1.json` | `9c7c5d55c4455c081e808bff22ca6e3db7ea9e25a09879d325b3e508d60c29fd` |
| `postgresql.cnpg.io/scheduledbackup_v1.json` | `975bdd33e518a9bf45c50703cff4c6843daa62d68fc5ea164f69c4618d344657` |
