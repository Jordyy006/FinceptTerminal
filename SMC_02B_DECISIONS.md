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

## 2026-12-12 - D-6: execution limit

**Approved by the decider's written instruction.** No code path able to send,
size or trigger an order before (a) the end of phase E and (b) the dated freeze
of PRE-FNCPT-001 (commit a9d0b11). Phase G is mapping and specification only;
the risk module may exist as non-executing code. The four execution modes are
not confirmed by this entry.

_Consigned on `main` 2026-12-13 under the decider's distinct written
authorization. Source: `smc-02b1` commit 167b715._
