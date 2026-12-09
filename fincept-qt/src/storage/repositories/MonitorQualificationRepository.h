#pragma once
// MonitorQualificationRepository - app-database singleton over
// MonitorQualificationStore.

#include "monitor/MonitorQualificationStore.h"
#include "storage/repositories/BaseRepository.h"

namespace fincept {

class MonitorQualificationRepository : public BaseRepository<monitor::MonitorInstrument> {
  public:
    static MonitorQualificationRepository& instance();

    Result<void> upsert(const QJsonObject& qualification, const QString& state,
                        const QString& reason, const QString& triggerKey,
                        const QString& profile, const QStringList& agents) const;
    Result<QVector<QJsonObject>> recent(int limit = 100) const;
    Result<QJsonObject> get(const QString& id) const;
    Result<int> history_count(const QString& id) const;
    Result<monitor::ResearchJob> reserve_job(const QString& qualificationId,
                                             const QString& triggerKey,
                                             const QString& profile,
                                             const QStringList& agents) const;
    Result<void> update_job(const monitor::ResearchJob& job) const;
    Result<QVector<monitor::ResearchJob>> jobs(const QString& state = {},
                                               int limit = 50) const;
    Result<void> record_budget(const QString& day, const QString& symbol,
                               const QString& qualificationId, const QString& jobId,
                               int promptTokens, int completionTokens) const;
    Result<QJsonObject> usage_for(const QString& symbol) const;
    Result<QJsonObject> budget_summary(const QString& day) const;

  private:
    MonitorQualificationRepository() = default;
};

} // namespace fincept
