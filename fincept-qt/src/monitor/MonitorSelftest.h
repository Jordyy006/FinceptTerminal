#pragma once

namespace fincept::monitor {

/// Headless self-test of P4.1: watchlist SQL (CRUD + restore), catalog,
/// freshness/health rules, single-flight gate and batch planning.
/// Registered as --selftest-monitor. Returns 0 when every check passes.
int run_monitor_selftest();

} // namespace fincept::monitor
