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

// P4.3: qualifications (a situation, not an event), their state history,
// research jobs (idempotent by trigger_key) and the token ledger.
// Research policy settings stay in SettingsRepository - no redundant table.
inline constexpr const char* kMonitorQualificationSchema[] = {
    "CREATE TABLE IF NOT EXISTS monitor_qualification ("
    " id TEXT PRIMARY KEY,"
    " symbol TEXT NOT NULL,"
    " scenario TEXT NOT NULL,"
    " direction TEXT NOT NULL DEFAULT '',"
    " state TEXT NOT NULL,"
    " anchor TEXT,"
    " event_ids TEXT,"
    " timeframes TEXT,"
    " context_hash TEXT,"
    " validator_verdict TEXT,"
    " mtf_verdict TEXT,"
    " checks TEXT,"
    " blockers TEXT,"
    " awaiting TEXT,"
    " next_expected TEXT,"
    " trigger_key TEXT,"
    " profile TEXT,"
    " agents TEXT,"
    " created_at TEXT NOT NULL DEFAULT '',"
    " updated_at TEXT NOT NULL DEFAULT ''"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_monitor_qualification_state "
    "ON monitor_qualification(state, updated_at)",
    "CREATE TABLE IF NOT EXISTS monitor_qualification_history ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " qualification_id TEXT NOT NULL,"
    " from_state TEXT,"
    " to_state TEXT NOT NULL,"
    " reason TEXT,"
    " at TEXT NOT NULL"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_monitor_qualification_history "
    "ON monitor_qualification_history(qualification_id, id)",
    "CREATE TABLE IF NOT EXISTS monitor_research_job ("
    " id TEXT PRIMARY KEY,"
    " qualification_id TEXT NOT NULL,"
    " trigger_key TEXT NOT NULL UNIQUE,"
    " profile TEXT,"
    " agents TEXT,"
    " state TEXT NOT NULL,"
    " session_id TEXT,"
    " provider TEXT,"
    " model TEXT,"
    " prompt_tokens INTEGER,"
    " completion_tokens INTEGER,"
    " error TEXT,"
    " created_at TEXT NOT NULL DEFAULT '',"
    " started_at TEXT,"
    " completed_at TEXT"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_monitor_research_job_state "
    "ON monitor_research_job(state, created_at)",
    "CREATE TABLE IF NOT EXISTS monitor_budget_ledger ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " day TEXT NOT NULL,"
    " symbol TEXT,"
    " qualification_id TEXT,"
    " job_id TEXT,"
    " prompt_tokens INTEGER NOT NULL DEFAULT 0,"
    " completion_tokens INTEGER NOT NULL DEFAULT 0,"
    " at TEXT NOT NULL"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_monitor_budget_day "
    "ON monitor_budget_ledger(day, symbol)",
};

inline constexpr int kMonitorQualificationSchemaCount =
    static_cast<int>(sizeof(kMonitorQualificationSchema) /
                     sizeof(kMonitorQualificationSchema[0]));

// P4.5: local notification history and per-channel delivery attempts.
// A local row is NOT a delivered notification.
inline constexpr const char* kMonitorNotificationSchema[] = {
    "CREATE TABLE IF NOT EXISTS monitor_notification ("
    " id TEXT PRIMARY KEY,"
    " dedup_key TEXT NOT NULL UNIQUE,"
    " symbol TEXT,"
    " category TEXT NOT NULL,"
    " event_type TEXT,"
    " priority INTEGER NOT NULL DEFAULT 0,"
    " title TEXT,"
    " message TEXT,"
    " reference_type TEXT,"
    " reference_id TEXT,"
    " status TEXT NOT NULL,"
    " created_at TEXT NOT NULL"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_monitor_notification_symbol "
    "ON monitor_notification(symbol, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_monitor_notification_status "
    "ON monitor_notification(status)",
    "CREATE TABLE IF NOT EXISTS monitor_notification_delivery ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " notification_id TEXT NOT NULL,"
    " channel TEXT NOT NULL,"
    " status TEXT NOT NULL,"
    " attempts INTEGER NOT NULL DEFAULT 0,"
    " last_attempt_at TEXT,"
    " next_attempt_at TEXT,"
    " delivered_at TEXT,"
    " last_error TEXT,"
    " UNIQUE(notification_id, channel)"
    ")",
    "CREATE INDEX IF NOT EXISTS idx_monitor_notification_delivery_due "
    "ON monitor_notification_delivery(status, next_attempt_at)",
};

inline constexpr int kMonitorNotificationSchemaCount =
    static_cast<int>(sizeof(kMonitorNotificationSchema) /
                     sizeof(kMonitorNotificationSchema[0]));

} // namespace fincept::monitor
