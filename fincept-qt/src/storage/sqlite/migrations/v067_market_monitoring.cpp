// v067_market_monitoring - Autonomous Market Monitoring (P4.1).
//
//   monitor_watch  one row per watched instrument: symbol (unique), category,
//                  monitored timeframes, individual enabled flag, order, times.
//
// The monitoring service (src/monitor/MonitorCoordinator) restores this table
// at startup; the MT5 catalog itself is never persisted (it is read live from
// the connected terminal through DataHub `mt5:symbols`).
//
// SAFE ON A POPULATED DATABASE AND IDEMPOTENT: CREATE ... IF NOT EXISTS only.
//
// REGISTRATION: declared in MigrationRunner.h, called from main.cpp after
// register_migration_v066(), listed in LegacyRootAdoption.cpp
// (kKnownHighestMigration).

#include "monitor/MonitorSchema.h"
#include "storage/sqlite/migrations/MigrationRunner.h"

#include <QSqlError>
#include <QSqlQuery>

namespace fincept {

void register_migration_v067();

namespace {

Result<void> apply_v067(QSqlDatabase& db) {
    for (int i = 0; i < monitor::kMonitorWatchSchemaCount; ++i) {
        QSqlQuery query(db);
        if (!query.exec(QString::fromLatin1(monitor::kMonitorWatchSchema[i])))
            return Result<void>::err(
                QStringLiteral("v067: %1").arg(query.lastError().text()).toStdString());
    }
    return Result<void>::ok();
}

} // namespace

void register_migration_v067() {
    static bool done = false;
    if (done)
        return;
    done = true;
    MigrationRunner::register_migration({67, "market_monitoring", apply_v067});
}

} // namespace fincept
