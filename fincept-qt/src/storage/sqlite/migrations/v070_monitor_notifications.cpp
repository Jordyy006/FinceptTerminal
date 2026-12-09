// v070_monitor_notifications - P4.5 local notification history and delivery
// attempts.
//
//   monitor_notification           one row per semantic notification
//                                  (dedup_key UNIQUE), never proof of delivery
//   monitor_notification_delivery  one row per channel with attempts, next
//                                  retry, delivered_at and the last error
//
// SAFE ON A POPULATED DATABASE AND IDEMPOTENT: CREATE ... IF NOT EXISTS only.
//
// REGISTRATION: declared in MigrationRunner.h, called from main.cpp after
// register_migration_v069(), listed in LegacyRootAdoption.cpp.

#include "monitor/MonitorSchema.h"
#include "storage/sqlite/migrations/MigrationRunner.h"

#include <QSqlError>
#include <QSqlQuery>

namespace fincept {

void register_migration_v070();

namespace {

Result<void> apply_v070(QSqlDatabase& db) {
    for (int i = 0; i < monitor::kMonitorNotificationSchemaCount; ++i) {
        QSqlQuery query(db);
        if (!query.exec(QString::fromLatin1(monitor::kMonitorNotificationSchema[i])))
            return Result<void>::err(
                QStringLiteral("v070: %1").arg(query.lastError().text()).toStdString());
    }
    return Result<void>::ok();
}

} // namespace

void register_migration_v070() {
    static bool done = false;
    if (done)
        return;
    done = true;
    MigrationRunner::register_migration({70, "monitor_notifications", apply_v070});
}

} // namespace fincept
