# Incidents from MonetX problems

When MonetX opens a problem on a device SupportX knows, SupportX can open an incident for it, keep
it up to date while MonetX updates the problem, and note (or resolve) it when the problem
recovers. MonetX decides what a problem is; SupportX only applies your policy.

## Setting it up

> The screens below come with the MonetX problems admin screen (a follow-up to WP-053 S7a). Until
> then, an administrator sets this up through the API (`/api/v1/monitoring/connections/…`).

You need the **Monitoring** right (`monitoring.manage`) and MonetX in your plan.

1. **Open the MonetX connection** (Admin → Integrations → Monitoring) and choose **New webhook
   secret**. Copy the secret now: it's shown only once.
2. **Copy the connection's webhook address** from the same screen into MonetX's webhook settings,
   with the secret. The address isn't a secret (it names your organisation and the connection);
   the secret is what proves a delivery comes from your MonetX. Keep the secret where you keep
   passwords.
3. **Write the policy:** which problems make incidents (lowest severity, kinds, MonetX groups, CI
   types), the incident template, the priority for each severity, the group, and the default
   requester. Use **Try it** to see what the policy would have done with recent problems; it
   changes nothing.
4. **Choose the service account** the incidents are made as. It needs to be able to create, view,
   edit, assign, re-prioritise and resolve incidents, and to view the CMDB. If it can't, enabling
   the policy tells you which rights are missing.
5. **Enable the policy.**

## Changing the secret

Choose **New webhook secret** again. The previous secret keeps working for a day, so you can
update MonetX in the meantime without missing a problem.

## What you'll see

- Each problem SupportX received, with what it did and why ("Incident created", "Ignored: below
  the policy's severity", and so on).
- Incidents made from MonetX say so in their history. When a problem recovers, the incident gets
  a note. If you turned on **Resolve when untouched**, an incident nobody has worked on is
  resolved instead.
- An incident someone closed or deleted is never opened again for the same problem. If the
  problem comes back, MonetX gives it a new ID, and that gets its own incident.

If deliveries are refused (a wrong secret or a clock far off), the system log shows it.
