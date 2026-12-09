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

// P4.2: normalized events, their identity and their status history.
// monitor_event.dedup_key is UNIQUE: the persistent level of deduplication.
inline constexpr const char* kMonitorEventSchema[] = {
    "CREATE TABLE IF NOT EXISTS monitor_event ("
    " id TEXT PRIMARY KEY,"
    " dedup_key TEXT NOT NULL UNIQUE,"
    " symbol TEXT NOT NULL,"
    " category TEXT NOT NULL DEFAULT '',"
    " timeframe TEXT NOT NULL DEFAULT '',"
    " event_type TEXT NOT NULL,"
    " direction TEXT NOT NULL DEFAULT '',"
    " level REAL,"
    " zone_low REAL,"
    " zone_high REAL,"
    " event_time TEXT,"
    " detected_at TEXT,"
    " as_of TEXT,"
    " source_topic TEXT,"
    " source_component TEXT,"
    " source_reference TEXT,"
    " confirmation_status TEXT NOT NULL,"
    " candle_closed INTEGER NOT NULL DEFAULT 0,"
    " data_quality TEXT,"
    " priority INTEGER NOT NULL DEFAULT 0,"
    " payload_version INTEGER NOT NULL DEFAULT 1,"
    " payload TEXT,"
    " created_at TEXT NOT NULL DEFAULT '',"
    " updated_at TEXT NOT NULL DEFAULT ''"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_monitor_event_symbol ON monitor_event(symbol, event_time)",
    "CREATE INDEX IF NOT EXISTS idx_monitor_event_status ON monitor_event(confirmation_status)",
    "CREATE TABLE IF NOT EXISTS monitor_event_history ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " event_id TEXT NOT NULL,"
    " from_status TEXT,"
    " to_status TEXT NOT NULL,"
    " at TEXT NOT NULL,"
    " detail TEXT"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_monitor_event_history ON monitor_event_history(event_id, id)",
    // Persistent edge state (sweep true/false per instrument|TF|side) so a
    // restart cannot re-emit a sweep that is still active.
    "CREATE TABLE IF NOT EXISTS monitor_flag_state ("
    " scope_key TEXT PRIMARY KEY,"
    " active INTEGER NOT NULL DEFAULT 0,"
    " updated_at TEXT NOT NULL DEFAULT ''"
    ")",
};

inline constexpr int kMonitorEventSchemaCount =
    static_cast<int>(sizeof(kMonitorEventSchema) / sizeof(kMonitorEventSchema[0]));

} // namespace fincept::monitor
