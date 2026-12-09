#pragma once
// MonitorSchema - the monitor_watch DDL, shared by the v067 migration and by
// the in-memory self-test so the tested schema is exactly the shipped one.

namespace fincept::monitor {

inline constexpr const char* kMonitorWatchSchema[] = {
    "CREATE TABLE IF NOT EXISTS monitor_watch ("
    " id TEXT PRIMARY KEY,"
    " symbol TEXT NOT NULL UNIQUE,"
    " category TEXT NOT NULL DEFAULT '',"
    " timeframes TEXT NOT NULL DEFAULT 'H4,H1,M15,M5,M1',"
    " enabled INTEGER NOT NULL DEFAULT 1,"
    " sort_order INTEGER NOT NULL DEFAULT 0,"
    " created_at TEXT NOT NULL DEFAULT '',"
    " updated_at TEXT NOT NULL DEFAULT ''"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_monitor_watch_enabled ON monitor_watch(enabled)",
};

inline constexpr int kMonitorWatchSchemaCount =
    static_cast<int>(sizeof(kMonitorWatchSchema) / sizeof(kMonitorWatchSchema[0]));

} // namespace fincept::monitor
