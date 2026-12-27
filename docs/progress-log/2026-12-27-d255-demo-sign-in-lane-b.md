### 2026-12-27 — D-255: the demo sign-in page (lane B)

**Scope.** D-255 (Haider, through the coordinator, 12-27): the 8 Jan demo signs its personas in
through the dev quick sign-in at its own address, instead of enrolling two-step sign-in for six
personas by hand. It reverses D-245's "hidden for the demo". Lane C OK'd the two bank personas
in this PR (rule 8, the bank seed is theirs) with five conditions, all met below.

**Built.**
- `/demo-signin` opens the quick sign-in page in the console and portal (`isDevSignIn`); never
  linked from the normal sign-in page. `/dev/sign-in` stays for QA.
- Bank personas: no admin; a Technician (Kamran Aslam, `kamran.aslam@`) and a Requester (Saima
  Qureshi, `saima.qureshi@`, the portal) added. Invented people, built-in roles only.
- The seed (`tooling/showcase_seed.py`): the two are add-only (`SignIn.add_only`): a user with
  their address that holds no seed authenticator is someone else's and is left as it is. A
  sign-in that is no longer a persona loses the seed's own authenticator (by its label; a
  person's own is never touched), and SupportX forgets the enrolment it stood for.
- Demo sessions (`quick.session_limits`): 2 hours idle, 8 hours in all, whatever the
  installation's limits; Keycloak's dev realm limits are longer (7 days).
- "Demo mode" (the header tag's label, en/ar/ur); persona labels for the two new people.
- docs/decisions/D-255.md; docs/dev-setup.md (the address, and the SSH tunnel to the VM).

**Unchanged on purpose.** The dev-only setting (and the Helm chart's refusal), the host
allow-list, the QA tenant list, each tenant's audited switch (off by default), the loopback
guard, the audit of every sign-in, and recent sign-in (REQ-SEC-027): a demo session's
confirmation still goes to the sign-in page, and in the demo's areas only revealing licence keys
asks for it (the coordinator checks the script).

**Tests.** `tests/test_showcase_bank_personas.py` (personas, two runs make them once with the
built-in roles, someone else's user left alone, the admin's seed authenticator removed and a
person's kept); the quick sign-in domain test (the bank's list, the demo limits); the host tests;
Vitest (`/demo-signin`, "Demo mode").
