# Incidents from MonetX problems

When MonetX opens a problem, SupportX opens an incident for it, keeps it up to date while MonetX
updates the problem, and resolves it (or adds a note) when the problem recovers. MonetX decides
what a problem is; every problem makes one incident, and your policy says how (D-194).
SupportX keys each incident on MonetX's problem ID, so it's one incident per host and problem
because MonetX gives each host's problem its own ID; a later update or recovery of that ID changes
the same incident.

## Setting it up

> Incidents are made once the incidents side of this feature is switched on (WP-053 S7a's last
> step). Until then a verified delivery is answered "Incidents can't be made from MonetX
> problems yet."

You need the **Monitoring** right (`monitoring.manage`) and MonetX in your plan.

1. **Open the MonetX connection** (Admin → Integrations → Monitoring) and choose **New webhook
   secret**. Copy the secret now: it's shown only once.
2. **Copy the connection's webhook address** from the same screen into MonetX's webhook settings,
   with the secret. The address isn't a secret (it names your organisation and the connection);
   the secret is what proves a delivery comes from your MonetX. Keep the secret where you keep
   passwords.
3. **Write the policy:**
   - the **incident template**;
   - the **priority for each severity** (left as is: critical P1, major P2, minor P3,
     warning P4);
   - the **support group for each MonetX host group**, and a **fallback group** for problems on
     a host group you haven't mapped. Host groups come from the devices SupportX imported from
     MonetX;
   - an optional **default requester**;
   - **Resolve when recovered** (on by default, see below).
4. **Choose the service account** the incidents are made as. It needs to be able to create, view,
   edit, assign, re-prioritise and resolve incidents, and to view the CMDB. If it can't, enabling
   the policy tells you which rights are missing.
5. **Enable the policy.**

## Changing the secret

Choose **New webhook secret** again. The previous secret keeps working for a day, so you can
update MonetX in the meantime without missing a problem.

## What you'll see

- Each problem SupportX received, with what it did ("Incident created", "Updated", "Refused: the
  template can't be used", and so on).
- Incidents made from MonetX say so in their history. When a problem recovers, an incident nobody
  has worked on is **resolved**. One a person has worked on **stays open**: it gets a
  "recovered" note and its assignee is told, so nobody's work is closed under them. Turn
  **Resolve when recovered** off to only add the note.
- An incident someone closed or deleted is never opened again for the same problem. If the
  problem comes back, MonetX gives it a new ID, and that gets its own incident.

If deliveries are refused (a wrong secret or a clock far off), the system log shows it.
