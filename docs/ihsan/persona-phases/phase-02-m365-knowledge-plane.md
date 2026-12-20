# Phase 2 — Microsoft 365 and knowledge plane

- Parent plan: `../IHSAN_PERSONA_DELIVERY_PLAN.md`
- Status: not built for production; offline mock plane only.

## Build

1. Entra/Microsoft Graph authentication.
2. SharePoint document access.
3. SharePoint List/register synchronization.
4. Outlook mail read/draft/send-after-approval.
5. Teams notification/chat surface.
6. Calendar read/tentative hold/update-after-approval.
7. Word/PDF ingestion and generation.
8. Excel ingestion/generation with live formulas.
9. Document classification and citation metadata.
10. Versioning and file naming.

## Exit tests

- Document round trip preserves template and formatting.
- Workbook keeps live formulas.
- Permissions are enforced server-side and in retrieval.
- Unlabelled content is treated as Confidential.
- Source conflicts are flagged.
- No local cache becomes the system of record.

## Offline prototype evidence

The mock plane demonstrates classification defaults, tainted external mail, source-conflict surfacing, permission-scope blocking and read-only ERP exposure. It does not authenticate to Microsoft or prove server-side SharePoint permissions.
