### 2026-12-23 — WP-065 item 44, contract documents (lane B)

DIBPL Annexure B item 44: upload a contract's documents. It is committed for 2 January.

**Built.**
- **Migration 0284:** `file_links.owner_type` admits `contract`, the check as 0279 left it plus the new type. The downgrade is refused while any tenant has a file on a contract.
- **`procurement.service.contract_files`:** the files port's access for contracts. It follows lane A's licence-documents pattern (#1014).
  - An agreement shows the price, and a contract's cost has its own right (D-164, withheld on read). So viewing needs `contracts.view_costs`, and attaching or removing needs `contracts.edit` as well.
  - These are the coordinator's interim rule (12-23). Haider decides it in the 24 Dec report, together with the licence documents' `software.view`. Both rights live in `READ` and `MANAGE`, so a change is one line.
  - Without the cost right the reply is 404, never "it exists". With it but without edit, an upload gets 403.
  - A trashed contract's files are only for `contracts.delete` holders, as its channel.
  - The contract is read in the tenant's session, so RLS keeps other tenants' contracts out. Scanning, quarantine and short-lived links are the shared files service's.
- **Live:** the existing `contract:{id}` channel carries `files.changed` as each scan finishes. No new channel.
- **Console:** a titled "Documents" section on the contract's Details tab, after the clauses (no card in a card, QA-1222-3). It reuses the shared Attachments component and isn't shown at all without the cost right. Labels in en/ar/ur.

**Tests.**
- DB:
  - the cost right reads and opens the agreement, while `contracts.view` alone gets 404;
  - the cost right without edit gets 403 on attach, and edit without the cost right gets 404;
  - a trashed contract's files are only for those who see the trash;
  - another tenant's contract is unreachable;
  - an infected upload is blocked.
- The 0284 migration: the check across up, down and up.
- Vitest: the section is hidden without the cost right (no files request), and listed with the upload target with it.
