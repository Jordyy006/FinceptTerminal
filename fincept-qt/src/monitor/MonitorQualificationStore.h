#pragma once
// MonitorQualificationStore - SQL for P4.3 qualifications, idempotent research
// jobs and the token ledger, over an injected QSqlDatabase.

#include "core/result/Result.h"
#include "monitor/MonitorTypes.h"

#include <QJsonObject>
#include <QSqlDatabase>
#include <QStringList>

namespace fincept::monitor {

struct ResearchJob {
    QString id;
    QString qualificationId;
    QString triggerKey;
    QString profile;
    QStringList agents;
    QString state;
    QString sessionId;
    QString provider;
    QString model;
    int promptTokens = -1;
    int completionTokens = -1;
    QString error;
    QString createdAt;
    QString startedAt;
    QString completedAt;
    bool created = false;
};

class MonitorQualificationStore {
  public:
    explicit MonitorQualificationStore(QSqlDatabase db);
    static Result<void> ensure_schema(QSqlDatabase& db);

    /// Insert or update a situation. A state change appends one history row.
    Result<void> upsert(const QJsonObject& qualification, const QString& state,
                        const QString& reason, const QString& triggerKey,
                        const QString& profile, const QStringList& agents);
    Result<QVector<QJsonObject>> recent(int limit = 100) const;
    Result<QJsonObject> get(const QString& id) const;
    Result<int> history_count(const QString& id) const;

    /// Idempotent by trigger_key: the second call returns the existing job
    /// with created=false (never two jobs for one material situation).
    Result<ResearchJob> reserve_job(const QString& qualificationId,
                                    const QString& triggerKey, const QString& profile,
                                    const QStringList& agents);
    Result<void> update_job(const ResearchJob& job);
    Result<QVector<ResearchJob>> jobs(const QString& state = {}, int limit = 50) const;
    Result<void> record_budget(const QString& day, const QString& symbol,
                               const QString& qualificationId, const QString& jobId,
                               int promptTokens, int completionTokens);
    /// Usage fields expected by monitor_qualification.policy_decision(usage=...).
    Result<QJsonObject> usage_for(const QString& symbol) const;
    /// Aggregate of the ledger for `day`: total, per instrument and per job.
    Result<QJsonObject> budget_summary(const QString& day) const;

  private:
    QSqlDatabase db_;
};

} // namespace fincept::monitor
