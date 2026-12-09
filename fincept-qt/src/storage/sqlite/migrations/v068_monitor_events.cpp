// v068_monitor_events - normalized SMC events for Autonomous Market
// Monitoring (P4.2).
//
//   monitor_event          one row per structural event, dedup_key UNIQUE
//                          (the persistent level of deduplication) with the
//                          original provenance and the source payload.
//   monitor_event_history  every confirmation change (provisional ->
//                          confirmed, -> invalidated), never overwriting the
//                          first detection.
//
// SAFE ON A POPULATED DATABASE AND IDEMPOTENT: CREATE ... IF NOT EXISTS only.
//
// REGISTRATION: declared in MigrationRunner.h, called from main.cpp after
// register_migration_v067(), listed in LegacyRootAdoption.cpp
// (kKnownHighestMigration).

#include "monitor/MonitorSchema.h"
#include "storage/sqlite/migrations/MigrationRunner.h"

#include <QSqlError>
#include <QSqlQuery>

namespace fincept {

void register_migration_v068();

namespace {

Result<void> apply_v068(QSqlDatabase& db) {
    for (int i = 0; i < monitor::kMonitorEventSchemaCount; ++i) {
        QSqlQuery query(db);
        if (!query.exec(QString::fromLatin1(monitor::kMonitorEventSchema[i])))
            return Result<void>::err(
                QStringLiteral("v068: %1").arg(query.lastError().text()).toStdString());
    }
    return Result<void>::ok();
}

} // namespace

void register_migration_v068() {
    static bool done = false;
    if (done)
        return;
    done = true;
    MigrationRunner::register_migration({68, "monitor_events", apply_v068});
}

} // namespace fincept
