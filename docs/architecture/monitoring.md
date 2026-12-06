# Monitoring integrations (MonetX)

`monitoring_integrations` reads MonetX; it never monitors (ADR-017, D-001). S6 reads health and
topology (GET only, through `app/shared/egress`). S7a turns MonetX's problems into incidents by
the tenant's policy, through work items' entry point (D-050, #647).

## The problem webhook (S7a)

MonetX posts problems to:

```
POST /api/v1/monitoring/webhooks/{tenant_id}/{connection_id}
```

- **The URL isn't a secret.** It names the tenant and the connection, and the connection screen
  shows it in full for the MonetX admin to copy. What proves a delivery is MonetX's is the
  **signing secret**: HMAC-SHA256 over `"<timestamp>.<raw body>"`, sent as
  `X-SupportX-Timestamp` and `X-SupportX-Signature: v1=<hex>` (`app/shared/crypto/signing.py`,
  the same scheme as SupportX's own webhooks). The secret is made by SupportX, shown once, and
  kept in integrations' secret store. A new one keeps the previous valid for a day, so MonetX can
  be switched over without a missed delivery.
- **The tenant comes only from the URL.** Both segments are parsed as UUIDs. The tenant's own
  session is opened (`SET LOCAL app.tenant_id`), and the connection is looked up under ordinary
  RLS. There is no cross-tenant read and no definer for it. A tenant's connection ID under
  another tenant's ID finds nothing.
- **One answer for everything unverified.** A malformed ID, an unknown or unlicensed tenant, an
  unknown, disabled or other tenant's connection, no secret set, a bad signature, an altered
  body, a missing header, or a timestamp more than five minutes off either way all get the same
  `401 monitoring_webhook_refused`. The HMAC is computed every time (with a fixed dummy key when
  there's nothing real to check against). The timing is close but not uniform: a known
  connection costs a query and a decrypt more, which says little as its IDs are in the URL.
- **Bounded:** 64 KB a delivery, at most 100 problems; limits per source address and per
  `(tenant, connection)` path. Each delivery ID (`X-MonetX-Delivery`) is remembered for a day, so
  a repeat is a no-op.
- **A missed delivery isn't a missed incident:** every 5 minutes each connection with an enabled
  policy reads problems changed since its cursor (never more than 7 days back).

## A read-only licence (D-201, ADR-055)

- **Problems keep coming in.** MonetX alerts are intake, so the webhook and the catch-up need only
  MonetX in the plan (`has_feature`). A read-only (suspended or lapsed) tenant still gets its
  incidents created and updated.
- **The topology import pauses.** It changes CI records in the background, so its schedule
  declares `Skip(PausedCategory.TOPOLOGY_IMPORT)` and walks tenants with `each_tenant`. A
  read-only tenant is left out, and its waiting or due runs go ahead at the normal hourly rate on
  restore. The admin banner lists it as paused.

## Handling a problem

One problem (connection, MonetX ID) is handled once per version, as the policy's **service
account** (a real service account holding the incident and CMDB rights the entry point checks;
enabling a policy refuses otherwise). Release 1's policy (D-194) has no screening: every problem
makes an incident. It holds a severity → priority map, a MonetX host group → support group map
with a fallback group (host groups from the devices S6 imported, then the problem's own; every
group checked live on save), the template, the service account and the default requester.
Screening and simulation stay in the domain as dormant code (`domain/problems.Screen`). Every outcome is a code kept on
the problem's row: IDs and codes only, never MonetX's title, which goes to the incident's subject
only. Once a problem has an incident, only that incident is ever updated or recovered: an incident
a person closed or deleted is never made again. Recovery resolves an incident no person has worked on
(on by default, approved by Haider 2026-12-01); a worked one stays open with the note and its
assignee is told (D-050). A policy can turn resolving off.
