### 2026-12-28 — An asset's hostname, MAC and IP address (BID-007, lane A, S1 backend)

**Why.** BID-007 asks for device identity on assets. Main kept MAC and IP only as custom fields,
so they were neither checked nor matched on import. Plan approved by the coordinator on
2026-12-27; built on a branch, ready and queued after 8 Jan. **The migration number (9007) is a
placeholder**: the real one is booked at its turn, after the location chain (0293/0294).

**Changed.**
- **Migration 9007 (placeholder):** `assets.hostname` (253), `assets.mac_address` (17) and
  `assets.ip_address` (inet), all nullable, plus a non-unique index on live MACs (a duplicate MAC
  is a review signal, never an error). The report view `rpt_assets_asset` gains the three at its
  end, internal. The downgrade refuses while any tenant has one set.
- **One normal form** (`assets/domain/identity.py`, pure): a MAC as `aa:bb:cc:dd:ee:ff` from any
  common form (all-zero and broadcast refused); an IP as one host address, v4 or v6; a hostname
  lower-case by RFC 1123. A wrong value is refused with its own labelled code; "" clears.
- **API:** the three fields on create, update and the asset record; the list filters by hostname
  and MAC. The IP reads back as text everywhere (an `inet` type that returns text), so field
  history and events carry it as JSON.
- **Import:** the three columns are mappable ("MAC address", "MAC", "IP address", "Hostname" …)
  and pass through the same checks. Matched by serial (D-246): a row whose serial is one asset's
  while its MAC is another live asset's goes to review with both candidates, never an overwrite
  of either (the coordinator's condition); a row with no serial names the asset holding its MAC.
- **Labels** in en, ar and ur: the fields, the import columns, the report fields, the three
  problems and the new review reason.

**Tests.**
- Unit: every MAC form, refused MACs (short, EUI-64, mixed separators, all-zero, broadcast),
  IPv4/IPv6 and refused IPs, hostnames incl. the 253 limit; empty clears.
- DB: kept normalised and cleared; refused with each code; the list filters by MAC; the serial/MAC
  review never changes either asset; the migration (columns, inet, view, downgrade guard).

**Not in this PR (S2).** The console form, record page, list columns and the review candidate
label for "MAC"; MAC as its own import match key (matching by MAC when no serial).
