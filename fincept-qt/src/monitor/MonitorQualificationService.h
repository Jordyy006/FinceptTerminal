#pragma once
// MonitorQualificationService - P4.3 autonomy layer.
//
// Periodically turns persisted SMC events into qualifications (via the batched
// `analyst.py monitor-qualify`, one process per cycle), persists their state,
// applies the research policy and - only when the user enabled automatic
// research - starts a headless ResearchSessionRunner.
//
// It never places an order, never duplicates the Agent Engine and never calls
// an LLM itself: the runner owns the LlmService calls.

#include "monitor/MonitorQualificationStore.h"
#include "monitor/MonitorTypes.h"

#include <QJsonObject>
#include <QObject>
#include <QString>

class QTimer;

namespace fincept::services {
class ResearchSessionRunner;
}

namespace fincept::monitor {

class MonitorQualificationService : public QObject {
    Q_OBJECT
  public:
    static MonitorQualificationService& instance();
    ~MonitorQualificationService() override;

    void start();
    void stop();
    bool started() const { return started_; }

    /// Off by default; persisted in SettingsRepository.
    bool automaticResearchEnabled() const;
    void setAutomaticResearchEnabled(bool enabled);

    /// Runs one cycle immediately (timer path is 60 s).
    void cycle_now();

  signals:
    void cycle_finished(int qualifications, int jobsStarted);
    void qualification_updated(const QString& id, const QString& state);
    void research_job_changed(const QString& jobId, const QString& state);
    void error_occurred(const QString& message);

  private:
    MonitorQualificationService();

    void cycle();
    void dispatch_pending();
    void start_job(const ResearchJob& job);
    void clear_running_job();
    bool gather_candles(const MonitorInstrument& instrument, QJsonObject* frames) const;
    QJsonObject policy_json() const;

    QTimer* timer_ = nullptr;
    services::ResearchSessionRunner* runner_ = nullptr;
    ResearchJob running_job_;
    QString running_symbol_;
    int job_prompt_tokens_ = 0;
    int job_completion_tokens_ = 0;
    bool started_ = false;
    bool in_flight_ = false;
    bool shutting_down_ = false;
};

} // namespace fincept::monitor
