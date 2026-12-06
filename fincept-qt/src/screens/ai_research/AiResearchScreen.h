#pragma once
// AiResearchScreen - AI Research Center.
//
// Runs the ten-agent research team on the terminal's existing LLM route:
//   DataHub (smc:candle:*) -> analyst.py context -> analyst.py research-plan
//   -> LlmService::chat_streaming per agent -> analyst.py research-evaluate
//   -> research workspace (SQLite) -> this screen.
//
// No financial logic here: SMC verdicts, agent prompts, validation, Red Team
// and the final decision all come from the Python engines.

#include <QHash>
#include <QJsonArray>
#include <QJsonObject>
#include <QVariantMap>
#include <QVector>
#include <QWidget>

#include <functional>

class QComboBox;
class QLabel;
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

    void start_research();
    void start_next_agent();
    void on_llm_finished(const fincept::ai_chat::LlmResponse& response);
    void evaluate();
    void cancel_research();

    void load_history();
    void open_session(QListWidgetItem* item);

    void call_python(const QString& script, const QStringList& args, const QByteArray& stdin_data,
                     std::function<void(const QJsonObject&)> on_json);
    QByteArray frames_payload() const;
    QString temp_json(const QJsonObject& obj) const;
    void set_status(const QString& text);

    QHash<QString, QVector<QVariantMap>> candles_;
    QJsonArray agent_prompts_;
    QJsonObject agent_answers_;
    int agent_index_ = 0;
    int agent_retries_ = 0;
    bool cancelled_ = false;
    QString current_agent_;
    QString pending_session_;
    QString reply_buffer_;
    QString context_path_;
    QString session_id_;

    QComboBox* instrument_ = nullptr;
    QComboBox* category_ = nullptr;
    QLabel* status_ = nullptr;
    QPushButton* run_ = nullptr;
    QPushButton* cancel_ = nullptr;
    QListWidget* history_ = nullptr;
    QTableWidget* agent_table_ = nullptr;
    QTextBrowser* decision_view_ = nullptr;
    QTextBrowser* context_view_ = nullptr;
    QTimer* timer_ = nullptr;
};

} // namespace fincept::screens
