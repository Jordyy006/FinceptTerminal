#pragma once
// ResearchSessionRunner - headless execution of the AI Research workflow.
//
// Same Python contracts (analyst.py context / research-plan / research-evaluate
// / workspace) and the same LlmService as the AI Research screen, with no
// widget: the screen is a view over one instance, and the autonomous
// monitoring dispatcher owns another. There is one Agent Engine only.
//
// The runner owns the whole run (context, session, per-agent prompts, retries,
// targeted repairs, prior-report re-planning, evaluation, save) and reports it
// through signals. It never opens a screen and never places an order.

#include <QHash>
#include <QJsonArray>
#include <QJsonObject>
#include <QObject>
#include <QSet>
#include <QStringList>

#include <functional>

namespace fincept::ai_chat {
struct LlmResponse;
}

namespace fincept::services {

class ResearchSessionRunner : public QObject {
    Q_OBJECT
  public:
    struct LaunchRequest {
        QString instrument;
        QString category = QStringLiteral("auto");
        QStringList timeframes;
        QJsonObject frames;          // {timeframe: [candles]}
        QStringList agents;          // empty = every role of research-plan
        QString origin = QStringLiteral("manual"); // manual | monitor
        bool diagnostic = false;
    };

    explicit ResearchSessionRunner(QObject* parent = nullptr);
    ~ResearchSessionRunner() override;

    void start(const LaunchRequest& request);
    void cancel();
    bool running() const { return running_; }
    QString sessionId() const { return session_id_; }
    QString origin() const { return origin_; }

  signals:
    void status_changed(const QString& text);
    void context_ready(const QJsonObject& context, const QString& path);
    void plan_ready(const QJsonArray& agents);
    void agent_started(const QString& agent, int index, int total);
    void agent_finished(const QString& agent, int index, bool success, int chars, int attempts);
    void agent_skipped(const QString& agent, int index, const QString& reason);
    void decision_ready(const QJsonObject& result);
    void saved(const QString& sessionId, const QString& status);
    void failed(const QString& stage, const QString& error);
    void cancelled();
    void diagnostic(const QString& name, bool ok, const QString& detail);
    /// Cumulative reported tokens of this run (only what the provider sent).
    void usage_reported(int promptTokens, int completionTokens);
    /// Exactly once per run, whatever the outcome.
    void run_finished();

  private:
    void start_next_agent();
    void dispatch_agent(const QString& agent, const QJsonArray& messages);
    void record_not_applicable(const QString& agent);
    void on_llm_finished(const fincept::ai_chat::LlmResponse& response);
    void evaluate();
    void save_evaluation(const QJsonObject& result);
    bool begin_repairs(const QJsonObject& result);
    void run_next_repair();
    void fail_stage(const QString& stage, const QString& error, bool mark_failed);
    void call_python(const QString& stage, const QString& script, const QStringList& args,
                     const QByteArray& stdin_data,
                     std::function<void(const QJsonObject&)> on_json,
                     std::function<void(const QString&)> on_error = {});
    QString temp_json(const QJsonObject& obj) const;
    void finish_run();
    void set_status(const QString& text) { emit status_changed(text); }
    void reset_state();

    LaunchRequest request_;
    QString origin_;
    QJsonArray agent_prompts_;
    QJsonObject agent_answers_;
    QSet<QString> prior_agents_;
    int agent_index_ = 0;
    int agent_retries_ = 0;
    int agent_parse_retries_ = 0;
    QSet<QString> repair_attempted_;
    QStringList repair_queue_;
    QHash<QString, QString> repair_instructions_;
    QString repairing_agent_;
    bool cancelled_ = false;
    bool diagnostic_mode_ = false;
    bool running_ = false;
    QString current_agent_;
    QString pending_session_;
    QString reply_buffer_;
    QString llm_provider_;
    QString llm_model_;
    QString agent_started_at_;
    QStringList current_prior_agents_;
    QStringList current_prior_parseable_;
    QStringList current_prior_unusable_;
    QString current_replanning_status_;
    QString context_path_;
    QString session_id_;
    QString resolved_category_;
    int run_prompt_tokens_ = 0;
    int run_completion_tokens_ = 0;
};

} // namespace fincept::services
