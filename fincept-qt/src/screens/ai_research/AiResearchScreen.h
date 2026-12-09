#pragma once
// AiResearchScreen - AI Research Center.
//
// A VIEW over services::ResearchSessionRunner (the headless workflow shared
// with the autonomous monitor):
//   DataHub (mt5:symbols, smc:candle:*) -> pick instrument and timeframes
//   -> runner (analyst.py context / research-plan / per-agent LlmService /
//      research-evaluate / research workspace) -> signals rendered here.
//
// No financial logic here: SMC verdicts, agent prompts, validation, Red Team
// and the final decision all come from the Python engines.

#include "screens/common/ISectionLinked.h"

#include <QHash>
#include <QJsonObject>
#include <QStringList>
#include <QVariantMap>
#include <QVector>
#include <QWidget>

class QComboBox;
class QLabel;
class QLineEdit;
class QListWidget;
class QListWidgetItem;
class QPushButton;
class QTableWidget;
class QTextBrowser;
class QTimer;

namespace fincept::services {
class ResearchSessionRunner;
}

namespace fincept::screens {

class AiResearchScreen : public QWidget, public ISectionLinked {
    Q_OBJECT
  public:
    explicit AiResearchScreen(QWidget* parent = nullptr);

    /// Deep link used by the monitoring dashboard:
    ///   {"screen_id": "ai_research", "section": "session", "focus": <id>}
    bool open_section(const QString& section, const QString& focus) override;

  private:
    void build_ui();
    void wire_runner();
    void subscribe_topics();
    void request_data();
    void refresh_market();

    void apply_catalog();
    void refresh_catalog(bool manual);

    void launch(bool diagnostic_mode);
    void start_research() { launch(false); }
    void run_diagnostics() { launch(true); }
    void cancel_research();

    void load_history();
    void open_session(QListWidgetItem* item);
    void open_session_id(const QString& id);

    void diagnostic(const QString& name, bool ok, const QString& detail = {});
    void call_python(const QString& stage, const QString& script, const QStringList& args,
                     const QByteArray& stdin_data,
                     std::function<void(const QJsonObject&)> on_json,
                     std::function<void(const QString&)> on_error = {});
    QJsonObject frames_payload() const;
    void set_status(const QString& text);

    QHash<QString, QVector<QVariantMap>> candles_;
    QVector<QVariantMap> catalog_;
    bool diagnostic_mode_ = false;
    QStringList diagnostic_lines_;
    fincept::services::ResearchSessionRunner* runner_ = nullptr;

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
