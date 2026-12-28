# Security policy

Do not open a public issue for a suspected vulnerability or leaked credential. Report it
privately to the repository owner with the affected version, reproduction steps, and
impact. This repository must never contain production provider keys, signing secrets,
credentials, raw licensed datasets, or personal data.

The Phase 1 threat boundary and authentication decisions are documented under
`docs/adr`. Authentication in the web shell is a convenience boundary; FastAPI remains
the authorization authority for every protected operation.
