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

## 2026-12-11 - D-4 (extension): VALID -> CAUTION downgrades from 02B-1b

**Approved.** Under 02B-1b, the Validator in strict zone mode may downgrade a
setup from VALID to CAUTION when a zone required by the spec (`require.zone`:
`order_block` or `fvg`) is present only as invalidated zones. An invalidated
zone no longer counts as present; the setup is then missing a requirement, not
blocked.

**Not covered:**
- any new REJECT (still governed by D-4 option B, with listing);
- any change to `invalidate` rules, or any zone-based blocker (no REJECT is
  created by zone state);
- any CAUTION -> REJECT change;
- FVG zones, which are unchanged in 02B-1b.

**Implementation constraint:** the Validator's `invalidate` checks keep reading
the legacy zone lists in 02B-1b. Filtering invalidated zones there could
*remove* a REJECT, which neither this extension nor D-5 covers.

**Traceability (required in the 02B-1b report):** every VALID -> CAUTION
downgrade, with timestamp, symbol, timeframe, spec name, and the zone(s) that
became invalidated.

## 2026-12-11 - D-5: MTF zone state in 02B-1b (strict mode)

**Approved, in writing, as a consequence of removing invalidated zones.**
Under `zone_mode="strict"`, the MTF zone checks (availability, interaction,
rejection) consider only zones not invalidated by `zone_lifecycle`. Because the
interaction check tests the last active zone, a setup may change status:
- VALID -> CAUTION downgrades: approved (already in the D-4 extension);
- CAUTION -> VALID upgrades (gains): approved only when the upgrade is
  attributable to an invalidated zone that was removed and whose previous
  interaction was on that zone. Every upgrade is listed, with its cause.

**Not covered:** upgrades caused by any other change; REJECT creation; changes
to alignment, bias, structure, or thresholds; any merge or deployment.

**Scope notes:**
- FVG zones pass through unchanged: `zone_lifecycle` covers order blocks only.
- Zone identity is matched by `(direction, created_index)`; an unmatched legacy
  zone is an error, not silently kept.
- The legacy zone order is preserved (no sort by `origin_index`).
- Zone counters keep their legacy meaning in 02B-1b.

**Gate:** no merge until the 5-timeframe measurement is complete and every
verdict change is listed and attributed. Any change not attributable to
invalidated-zone removal stops the step.

## 2026-12-12 - D-6: execution limit

**Approved by the decider's written instruction.** No code path able to send,
size or trigger an order before (a) the end of phase E and (b) the dated freeze
of PRE-FNCPT-001 (commit a9d0b11). Phase G is mapping and specification only;
the risk module may exist as non-executing code. The four execution modes are
not confirmed by this entry.

## 2026-12-13 - D-7: suspension of remaining 02B-1b migrations

**Decider ruling 2026-12-13.** The remaining 02B-1b consumer migrations
(strict zones in `mtf.py`, `market_context.py`, `monitor_events.py`,
backtest engine) are suspended until a new hypothesis is pre-registered
on virgin forward data under a successor protocol. Already-committed
02B-1a/02B-1b work on this branch stands as-is. The Validator measurement
manifest (`SMC-02B-1A_MTF_EVIDENCE/manifest.json`, `measure_validator_5tf`)
is marked obsolete: the measurement was non-discriminating, so
regenerating it would cost more than it reports. Do not regenerate.
