#pragma once
// AiResearchScreen - AI Research Center.
//
// Runs the ten-agent research team on the terminal's existing LLM route:
//   DataHub (mt5:symbols, smc:candle:*) -> analyst.py context
//   -> analyst.py research-plan -> LlmService::chat_streaming per agent
//   -> analyst.py research-evaluate -> research workspace (SQLite) -> here.
//
// No financial logic here: SMC verdicts, agent prompts, validation, Red Team
// and the final decision all come from the Python engines.

#include <QHash>
#include <QJsonArray>
#include <QJsonObject>
#include <QSet>
#include <QStringList>
#include <QVariantMap>
#include <QVector>
#include <QWidget>

#include <functional>

class QComboBox;
class QLabel;
class QLineEdit;
class QListWidget;
class QListWidgetItem;
class QPushButton;
class QTableWidget;
class QTextBrowser;
class QTimer;

namespace fincept::ai_chat {
struct LlmResponse;
}

namespace fincept::screens {

class AiResearchScreen : public QWidget {
    Q_OBJECT
  public:
    explicit AiResearchScreen(QWidget* parent = nullptr);

  private:
    void build_ui();
    void subscribe_topics();
    void request_data();
    void refresh_market();

    void apply_catalog();
    void refresh_catalog(bool manual);

    void launch(bool diagnostic_mode);
    void start_research() { launch(false); }
    void run_diagnostics() { launch(true); }
    void start_next_agent();
    void dispatch_agent(const QString& agent, const QJsonArray& messages);
    void record_not_applicable(const QString& agent);
    void on_llm_finished(const fincept::ai_chat::LlmResponse& response);
    void evaluate();
    void save_evaluation(const QJsonObject& result);
    bool begin_repairs(const QJsonObject& result);
    void run_next_repair();
    void cancel_research();

    void load_history();
    void open_session(QListWidgetItem* item);

    void diagnostic(const QString& name, bool ok, const QString& detail = {});
    void fail_stage(const QString& stage, const QString& error, bool mark_failed);
    void call_python(const QString& stage, const QString& script, const QStringList& args,
                     const QByteArray& stdin_data,
                     std::function<void(const QJsonObject&)> on_json,
                     std::function<void(const QString&)> on_error = {});
    QByteArray frames_payload() const;
    QString temp_json(const QJsonObject& obj) const;
    void set_status(const QString& text);

    QHash<QString, QVector<QVariantMap>> candles_;
    QVector<QVariantMap> catalog_;
    QJsonArray agent_prompts_;
    QJsonObject agent_answers_;
    QSet<QString> prior_agents_; // debate/closing/synthesis: re-planned with the real reports
    int agent_index_ = 0;
    int agent_retries_ = 0;       // request failures
    int agent_parse_retries_ = 0; // received but non-JSON answers
    QSet<QString> repair_attempted_;
    QStringList repair_queue_;
    QHash<QString, QString> repair_instructions_;
    QString repairing_agent_;
    bool cancelled_ = false;
    bool diagnostic_mode_ = false;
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
    QStringList diagnostic_lines_;

    QComboBox* instrument_ = nullptr;
    QLineEdit* symbol_search_ = nullptr;
    QComboBox* symbol_filter_ = nullptr;
    QComboBox* category_ = nullptr;
    QLabel* status_ = nullptr;
    QLabel* llm_label_ = nullptr;
    QPushButton* run_ = nullptr;
    QPushButton* cancel_ = nullptr;
    QListWidget* history_ = nullptr;
    QTableWidget* agent_table_ = nullptr;
    QTextBrowser* decision_view_ = nullptr;
    QTextBrowser* context_view_ = nullptr;
    QTextBrowser* diagnostics_view_ = nullptr;
    QTimer* timer_ = nullptr;
};

} // namespace fincept::screens
