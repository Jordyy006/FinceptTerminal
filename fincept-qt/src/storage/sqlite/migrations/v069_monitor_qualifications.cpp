// v069_monitor_qualifications - P4.3 qualifications, research jobs and budget.
//
//   monitor_qualification          one row per market situation (state machine)
//   monitor_qualification_history  every state transition with its reason
//   monitor_research_job           idempotent research jobs (trigger_key UNIQUE)
//   monitor_budget_ledger          reported tokens per research
//
// The research policy settings live in SettingsRepository (monitor.*), like
// every other user setting - no redundant table.
//
// SAFE ON A POPULATED DATABASE AND IDEMPOTENT: CREATE ... IF NOT EXISTS only.
//
// REGISTRATION: declared in MigrationRunner.h, called from main.cpp after
// register_migration_v068(), listed in LegacyRootAdoption.cpp.

#include "monitor/MonitorSchema.h"
#include "storage/sqlite/migrations/MigrationRunner.h"

#include <QSqlError>
#include <QSqlQuery>

namespace fincept {

void register_migration_v069();

namespace {

Result<void> apply_v069(QSqlDatabase& db) {
    for (int i = 0; i < monitor::kMonitorQualificationSchemaCount; ++i) {
        QSqlQuery query(db);
        if (!query.exec(QString::fromLatin1(monitor::kMonitorQualificationSchema[i])))
            return Result<void>::err(
                QStringLiteral("v069: %1").arg(query.lastError().text()).toStdString());
    }
    return Result<void>::ok();
}

} // namespace

void register_migration_v069() {
    static bool done = false;
    if (done)
        return;
    done = true;
    MigrationRunner::register_migration({69, "monitor_qualifications", apply_v069});
}

} // namespace fincept
