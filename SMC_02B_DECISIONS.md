# SMC-02B decisions (dated)

## 2026-12-11 - D-1: zone lifecycle semantics

**Approved.** A zone that has been touched but not invalidated stays **active**.
`TOUCHED` is not an invalidation; `MITIGATED` remains a rule of 02B-2.

## 2026-12-11 - D-4: new REJECTs from 02B-1b

**Option B retained by the project owner.** New REJECTs produced by the Validator
as a direct consequence of the 02B-1b migration are approved in advance
(invalidated zones, deduplicated order blocks).

Not covered: trading-policy changes (thresholds, score rules, new criteria),
any production step (merge to `main`, deployment, order execution), and any
claim that 02B-1b is validated.

Traceability requirement (not a veto): the 02B-1b report must list every new
REJECT with its cause.

## 2026-12-11 - MS-2

Deferred to 02B-2. No reclassification.
