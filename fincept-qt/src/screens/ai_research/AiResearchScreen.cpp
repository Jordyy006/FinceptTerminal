#include "screens/ai_research/AiResearchScreen.h"

#include "datahub/DataHub.h"
#include "python/PythonRunner.h"
#include "services/llm/LlmService.h"

#include <QAbstractItemView>
#include <QComboBox>
#include <QDir>
#include <QFile>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QJsonDocument>
#include <QLabel>
#include <QListWidget>
#include <QPointer>
#include <QPushButton>
#include <QSplitter>
#include <QTableWidget>
#include <QTableWidgetItem>
#include <QTextBrowser>
#include <QTimer>
#include <QUuid>
#include <QVBoxLayout>

#include <algorithm>
#include <vector>

namespace fincept::screens {

namespace {

constexpr const char* kResearchAnalyst = "custom/analyst.py";
const QStringList kTimeframes{QStringLiteral("H4"), QStringLiteral("H1"),
                              QStringLiteral("M15"), QStringLiteral("M5"),
                              QStringLiteral("M1")};

} // namespace

AiResearchScreen::AiResearchScreen(QWidget* parent) : QWidget(parent) {
    build_ui();
    subscribe_topics();

    timer_ = new QTimer(this);
    timer_->setInterval(2000);
    connect(timer_, &QTimer::timeout, this, &AiResearchScreen::refresh_market);
    timer_->start();

    connect(&ai_chat::LlmService::instance(), &ai_chat::LlmService::finished_streaming,
            this, [this](const ai_chat::LlmResponse& response) { on_llm_finished(response); });

    request_data();
    load_history();
}

void AiResearchScreen::build_ui() {
    auto* root = new QVBoxLayout(this);
    root->setContentsMargins(8, 8, 8, 8);

    auto* bar = new QHBoxLayout;
    bar->addWidget(new QLabel(tr("Instrument"), this));
    instrument_ = new QComboBox(this);
    instrument_->addItems({"Volatility 75 Index", "EURUSD", "GBPUSD", "USDJPY", "XAUUSD"});
    bar->addWidget(instrument_);
    bar->addWidget(new QLabel(tr("Category"), this));
    category_ = new QComboBox(this);
    category_->addItems({"auto", "synthetic", "fx", "index", "commodity", "crypto"});
    category_->setCurrentIndex(0);
    bar->addWidget(category_);
    run_ = new QPushButton(tr("Run research"), this);
    cancel_ = new QPushButton(tr("Cancel"), this);
    cancel_->setEnabled(false);
    bar->addWidget(run_);
    bar->addWidget(cancel_);
    status_ = new QLabel(tr("Idle."), this);
    bar->addWidget(status_, 1);
    root->addLayout(bar);

    auto* split = new QSplitter(Qt::Horizontal, this);
    auto* left = new QWidget(split);
    auto* left_layout = new QVBoxLayout(left);
    left_layout->setContentsMargins(0, 0, 0, 0);
    left_layout->addWidget(new QLabel(tr("Research history"), left));
    history_ = new QListWidget(left);
    left_layout->addWidget(history_, 1);
    split->addWidget(left);

    auto* right = new QWidget(split);
    auto* right_layout = new QVBoxLayout(right);
    right_layout->setContentsMargins(0, 0, 0, 0);
    agent_table_ = new QTableWidget(right);
    agent_table_->setColumnCount(3);
    agent_table_->setHorizontalHeaderLabels({tr("Agent"), tr("Status"), tr("Chars")});
    agent_table_->horizontalHeader()->setStretchLastSection(true);
    agent_table_->setEditTriggers(QAbstractItemView::NoEditTriggers);
    right_layout->addWidget(agent_table_, 1);
    decision_view_ = new QTextBrowser(right);
    context_view_ = new QTextBrowser(right);
    right_layout->addWidget(decision_view_, 2);
    right_layout->addWidget(context_view_, 1);
    split->addWidget(right);
    split->setStretchFactor(0, 0);
    split->setStretchFactor(1, 1);
    root->addWidget(split, 1);

    connect(run_, &QPushButton::clicked, this, &AiResearchScreen::start_research);
    connect(cancel_, &QPushButton::clicked, this, &AiResearchScreen::cancel_research);
    connect(history_, &QListWidget::itemClicked, this, &AiResearchScreen::open_session);
    connect(instrument_, &QComboBox::currentTextChanged, this,
            [this](const QString&) {
                // Never keep a category picked for another instrument: "auto"
                // lets the Python classifier decide (EURUSD is not synthetic).
                category_->setCurrentIndex(0);
                request_data();
            });
}

void AiResearchScreen::subscribe_topics() {
    datahub::DataHub::instance().subscribe_pattern(
        this, "smc:candle:*", [this](const QString&, const QVariant&) { refresh_market(); });
}

void AiResearchScreen::request_data() {
    QStringList topics;
    for (const QString& tf : kTimeframes)
        topics << QStringLiteral("smc:candle:%1:%2").arg(instrument_->currentText(), tf);
    datahub::DataHub::instance().request(topics, /*force=*/true);
}

void AiResearchScreen::refresh_market() {
    auto& hub = datahub::DataHub::instance();
    QStringList parts;
    int total = 0;
    for (const QString& tf : kTimeframes) {
        const QVariantList raw =
            hub.peek_raw(QStringLiteral("smc:candle:%1:%2").arg(instrument_->currentText(), tf)).toList();
        QVector<QVariantMap> rows;
        rows.reserve(raw.size());
        for (const QVariant& value : raw) {
            const QVariantMap row = value.toMap();
            if (!row.value("timestamp").toString().isEmpty())
                rows.append(row);
        }
        std::sort(rows.begin(), rows.end(), [](const QVariantMap& a, const QVariantMap& b) {
            return a.value("timestamp").toString() < b.value("timestamp").toString();
        });
        candles_[tf] = rows;
        total += rows.size();
        parts << QStringLiteral("%1:%2").arg(tf).arg(rows.size());
    }
    if (total > 0 && pending_session_.isEmpty() && agent_prompts_.isEmpty())
        set_status(tr("Candles loaded - %1").arg(parts.join(QStringLiteral(" "))));
}

QByteArray AiResearchScreen::frames_payload() const {
    QJsonObject frames;
    for (const QString& tf : kTimeframes) {
        QJsonArray rows;
        for (const QVariantMap& candle : candles_.value(tf))
            rows.append(QJsonObject::fromVariantMap(candle));
        frames[tf] = rows;
    }
    return QJsonDocument(frames).toJson(QJsonDocument::Compact);
}

void AiResearchScreen::start_research() {
    if (candles_.value(QStringLiteral("M1")).isEmpty() ||
        candles_.value(QStringLiteral("H4")).isEmpty()) {
        set_status(tr("Waiting for MT5 candles..."));
        request_data();
        return;
    }
    agent_prompts_ = QJsonArray();
    agent_answers_ = QJsonObject();
    agent_index_ = 0;
    agent_retries_ = 0;
    cancelled_ = false;
    session_id_.clear();
    run_->setEnabled(false);
    cancel_->setEnabled(true);
    set_status(tr("Building the shared market context..."));
    const QByteArray data = frames_payload();
    const QString instrument = instrument_->currentText();
    const QString category = category_->currentText();

    call_python(kResearchAnalyst, {"context", "--data", "-", "--instrument", instrument,
                           "--category", category}, data,
                [this, instrument](const QJsonObject& context) {
                    const QJsonObject info = context.value("instrument").toObject();
                    if (info.value("category_mismatch").toBool()) {
                        set_status(tr("Category mismatch: %1 looks like %2, not %3.")
                                       .arg(info.value("symbol").toString(),
                                            info.value("inferred_category").toString(),
                                            info.value("requested_category").toString()));
                        run_->setEnabled(true);
                        cancel_->setEnabled(false);
                        return;
                    }
                    context_path_ = temp_json(context);
                    // The session stores the category the context resolved
                    // (V75 -> synthetic), never the raw "auto" from the combo.
                    const QString resolved_category = info.value("category").toString();
                    context_view_->setPlainText(
                        QString::fromUtf8(QJsonDocument(context).toJson(QJsonDocument::Indented)));
                    call_python(kResearchAnalyst, {"workspace", "--action", "start", "--instrument", instrument,
                                           "--category", resolved_category,
                                           "--timeframes", "H4,H1,M15,M5,M1"}, {},
                                [this](const QJsonObject& session) {
                                    session_id_ = session.value("id").toString();
                                    call_python(kResearchAnalyst, {"research-plan", "--context",
                                                           QStringLiteral("@") + context_path_}, {},
                                                [this](const QJsonObject& plan) {
                                                    agent_prompts_ = plan.value("agents").toArray();
                                                    agent_table_->setRowCount(int(agent_prompts_.size()));
                                                    for (int i = 0; i < agent_prompts_.size(); ++i) {
                                                        const QJsonObject entry =
                                                            agent_prompts_.at(i).toObject();
                                                        agent_table_->setItem(i, 0, new QTableWidgetItem(
                                                            entry.value("agent").toString()));
                                                        agent_table_->setItem(i, 1, new QTableWidgetItem(
                                                            tr("pending")));
                                                        agent_table_->setItem(i, 2, new QTableWidgetItem(
                                                            QStringLiteral("0")));
                                                    }
                                                    start_next_agent();
                                                });
                                });
                });
}

void AiResearchScreen::start_next_agent() {
    if (agent_index_ >= agent_prompts_.size()) {
        evaluate();
        return;
    }
    const QJsonObject entry = agent_prompts_.at(agent_index_).toObject();
    current_agent_ = entry.value("agent").toString();
    const QJsonArray messages = entry.value("messages").toArray();
    std::vector<ai_chat::ConversationMessage> history;
    QString user_message;
    for (const QJsonValue& value : messages) {
        const QJsonObject message = value.toObject();
        if (message.value("role").toString() == QStringLiteral("system"))
            history.push_back({QStringLiteral("system"), message.value("content").toString()});
        else
            user_message += message.value("content").toString();
    }
    if (user_message.isEmpty())
        user_message = QStringLiteral("Continue.");

    reply_buffer_.clear();
    pending_session_ = QStringLiteral("research-%1").arg(
        QUuid::createUuid().toString(QUuid::WithoutBraces));
    if (agent_table_->item(agent_index_, 1))
        agent_table_->item(agent_index_, 1)->setText(tr("running"));
    set_status(tr("Agent %1/%2: %3").arg(agent_index_ + 1).arg(int(agent_prompts_.size())).arg(current_agent_));

    ai_chat::LlmService::instance().chat_streaming(
        user_message, history,
        [this](const QString& chunk, bool) {
            // on_chunk runs on a background thread: marshal to the UI thread.
            QMetaObject::invokeMethod(this, [this, chunk] { reply_buffer_ += chunk; },
                                      Qt::QueuedConnection);
        },
        ai_chat::LlmService::ToolPolicy::None, pending_session_);
}

void AiResearchScreen::on_llm_finished(const ai_chat::LlmResponse& response) {
    if (pending_session_.isEmpty() || response.origin_session_id != pending_session_)
        return;
    pending_session_.clear();

    if (response.cancelled) {
        if (agent_table_->item(agent_index_, 1))
            agent_table_->item(agent_index_, 1)->setText(tr("cancelled"));
        cancel_research();
        return;
    }

    if (!response.success && agent_retries_ < 2 && !cancelled_) {
        ++agent_retries_;
        if (agent_table_->item(agent_index_, 1))
            agent_table_->item(agent_index_, 1)->setText(tr("retry %1").arg(agent_retries_));
        set_status(tr("Agent %1 failed (%2) - retry %3/2")
                       .arg(current_agent_, response.error.left(80))
                       .arg(agent_retries_));
        QTimer::singleShot(1500 * agent_retries_, this, [this] {
            if (!cancelled_)
                start_next_agent();
        });
        return;
    }
    agent_retries_ = 0;

    if (!response.success) {
        QJsonObject error;
        error.insert(QStringLiteral("error"), response.error);
        agent_answers_.insert(current_agent_, QJsonValue(error));
    } else {
        agent_answers_.insert(current_agent_, QJsonValue(reply_buffer_));
    }
    if (agent_table_->item(agent_index_, 1))
        agent_table_->item(agent_index_, 1)->setText(response.success ? tr("done") : tr("error"));
    if (agent_table_->item(agent_index_, 2))
        agent_table_->item(agent_index_, 2)->setText(QString::number(reply_buffer_.size()));

    ++agent_index_;
    start_next_agent();
}

void AiResearchScreen::evaluate() {
    set_status(tr("Evaluating the team reports..."));
    const QString reports_path = temp_json(agent_answers_);
    call_python(kResearchAnalyst, {"research-evaluate", "--context", QStringLiteral("@") + context_path_,
                           "--reports", QStringLiteral("@") + reports_path}, {},
                [this](const QJsonObject& result) {
                    decision_view_->setPlainText(QString::fromUtf8(
                        QJsonDocument(result.value("decision").toObject())
                            .toJson(QJsonDocument::Indented)));
                    const QString result_path = temp_json(result);
                    call_python(kResearchAnalyst, {"workspace", "--action", "save", "--session", session_id_,
                                           "--result", QStringLiteral("@") + result_path}, {},
                                [this](const QJsonObject& saved) {
                                    set_status(tr("Research saved (%1).")
                                                   .arg(saved.value("status").toString()));
                                    run_->setEnabled(true);
                                    cancel_->setEnabled(false);
                                    load_history();
                                });
                });
}

void AiResearchScreen::cancel_research() {
    cancelled_ = true;
    if (!pending_session_.isEmpty()) {
        ai_chat::LlmService::instance().cancel_active_request(pending_session_);
        pending_session_.clear();
    }
    if (!session_id_.isEmpty()) {
        call_python(kResearchAnalyst, {"workspace", "--action", "cancel", "--session", session_id_}, {},
                    [this](const QJsonObject&) {
                        set_status(tr("Research cancelled."));
                        run_->setEnabled(true);
                        cancel_->setEnabled(false);
                        load_history();
                    });
    } else {
        run_->setEnabled(true);
        cancel_->setEnabled(false);
    }
}

void AiResearchScreen::load_history() {
    call_python(kResearchAnalyst, {"workspace", "--action", "list", "--limit", "30"}, {},
                [this](const QJsonObject& out) {
                    history_->clear();
                    for (const QJsonValue& value : out.value("sessions").toArray()) {
                        const QJsonObject session = value.toObject();
                        auto* item = new QListWidgetItem(
                            QStringLiteral("%1  %2  %3")
                                .arg(session.value("instrument").toString(),
                                     session.value("status").toString(),
                                     session.value("created_at").toString()));
                        item->setData(Qt::UserRole, session.value("id").toString());
                        history_->addItem(item);
                    }
                });
}

void AiResearchScreen::open_session(QListWidgetItem* item) {
    const QString id = item->data(Qt::UserRole).toString();
    call_python(kResearchAnalyst, {"workspace", "--action", "get", "--session", id}, {},
                [this](const QJsonObject& session) {
                    const QJsonValue result = session.value("result");
                    if (result.isObject())
                        decision_view_->setPlainText(QString::fromUtf8(
                            QJsonDocument(result.toObject()).toJson(QJsonDocument::Indented)));
                    else
                        decision_view_->setPlainText(tr("Session %1: no result yet.")
                                                         .arg(session.value("status").toString()));
                });
}

void AiResearchScreen::call_python(const QString& script, const QStringList& args,
                                   const QByteArray& stdin_data,
                                   std::function<void(const QJsonObject&)> on_json) {
    QPointer<AiResearchScreen> self(this);
    python::PythonRunner::instance().run(
        script, args,
        [self, on_json](python::PythonResult result) {
            if (!self)
                return;
            if (!result.success) {
                self->set_status(tr("Python error: %1").arg(result.error.left(200)));
                return;
            }
            const QJsonDocument doc =
                QJsonDocument::fromJson(python::extract_json(result.output).toUtf8());
            if (!doc.isObject()) {
                self->set_status(tr("Invalid JSON: %1").arg(result.output.left(120)));
                return;
            }
            const QJsonObject object = doc.object();
            if (object.contains(QStringLiteral("error"))) {
                self->set_status(object.value(QStringLiteral("error")).toString());
                return;
            }
            on_json(object);
        },
        {}, stdin_data);
}

QString AiResearchScreen::temp_json(const QJsonObject& obj) const {
    const QString path = QDir(QDir::tempPath()).filePath(
        QStringLiteral("fincept_research_%1.json")
            .arg(QUuid::createUuid().toString(QUuid::WithoutBraces)));
    QFile file(path);
    if (file.open(QIODevice::WriteOnly))
        file.write(QJsonDocument(obj).toJson(QJsonDocument::Compact));
    return path;
}

void AiResearchScreen::set_status(const QString& text) {
    if (status_)
        status_->setText(text);
}

} // namespace fincept::screens
