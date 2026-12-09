#include "screens/ai_research/AiResearchScreen.h"

#include "core/config/AppPaths.h"
#include "datahub/DataHub.h"
#include "python/PythonRunner.h"
#include "services/llm/LlmService.h"

#include <QAbstractItemView>
#include <QComboBox>
#include <QDateTime>
#include <QDir>
#include <QFile>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QJsonDocument>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QPointer>
#include <QPushButton>
#include <QSignalBlocker>
#include <QSplitter>
#include <QTabWidget>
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
constexpr int kAgentRetries = 2;
constexpr int kParseRetries = 1; // a received but non-JSON answer gets one targeted retry

QString short_id(const QString& id) {
    return id.left(8);
}

// Single point for the AI Research output budget. By default every role uses
// the user's Max Tokens setting, passed explicitly so a per-profile 4096 can
// not silently override it. FINCEPT_AI_RESEARCH_TOKEN_POLICY is a JSON object
// {agent: tokens} for per-role tuning, e.g. {"red_team": 12000}.
int output_budget_for(const QString& agent) {
    static const QHash<QString, int> overrides = [] {
        QHash<QString, int> map;
        const QJsonObject obj = QJsonDocument::fromJson(
                                   qgetenv("FINCEPT_AI_RESEARCH_TOKEN_POLICY"))
                                   .object();
        for (auto it = obj.begin(); it != obj.end(); ++it)
            if (it.value().isDouble() && it.value().toInt() > 0)
                map.insert(it.key(), it.value().toInt());
        return map;
    }();
    const int role_cap = overrides.value(agent, 0);
    if (role_cap > 0)
        return role_cap;
    return qMax(0, ai_chat::LlmService::instance().active_max_tokens());
}

bool has_json_object(const QString& text) {
    const int start = text.indexOf(QLatin1Char('{'));
    const int end = text.lastIndexOf(QLatin1Char('}'));
    if (start < 0 || end <= start)
        return false;
    QJsonParseError error{};
    QJsonDocument::fromJson(text.mid(start, end - start + 1).toUtf8(), &error);
    return error.error == QJsonParseError::NoError;
}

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

    refresh_catalog(false);
    load_history();
}

void AiResearchScreen::build_ui() {
    auto* root = new QVBoxLayout(this);
    root->setContentsMargins(8, 8, 8, 8);

    auto* bar = new QHBoxLayout;
    bar->addWidget(new QLabel(tr("Instrument"), this));
    instrument_ = new QComboBox(this);
    instrument_->setMinimumWidth(240);
    bar->addWidget(instrument_);
    bar->addWidget(new QLabel(tr("Category"), this));
    category_ = new QComboBox(this);
    category_->addItems({"auto", "synthetic", "fx", "index", "commodity", "crypto"});
    bar->addWidget(category_);
    run_ = new QPushButton(tr("Run research"), this);
    cancel_ = new QPushButton(tr("Cancel"), this);
    cancel_->setEnabled(false);
    bar->addWidget(run_);
    bar->addWidget(cancel_);
    status_ = new QLabel(tr("Idle."), this);
    status_->setWordWrap(true);
    bar->addWidget(status_, 1);
    root->addLayout(bar);

    auto* bar2 = new QHBoxLayout;
    symbol_search_ = new QLineEdit(this);
    symbol_search_->setPlaceholderText(tr("Search an instrument by name or description..."));
    bar2->addWidget(symbol_search_, 1);
    symbol_filter_ = new QComboBox(this);
    symbol_filter_->addItems({"All", "Visible", "Synthetic", "Forex", "Index", "Commodity", "Crypto"});
    bar2->addWidget(symbol_filter_);
    auto* refresh_symbols = new QPushButton(tr("Refresh symbols"), this);
    auto* diagnostics_button = new QPushButton(tr("Diagnostic"), this);
    llm_label_ = new QLabel(tr("LLM: not configured"), this);
    bar2->addWidget(refresh_symbols);
    bar2->addWidget(diagnostics_button);
    bar2->addWidget(llm_label_);
    root->addLayout(bar2);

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
    auto* tabs = new QTabWidget(right);

    agent_table_ = new QTableWidget(right);
    agent_table_->setColumnCount(4);
    agent_table_->setHorizontalHeaderLabels({tr("Agent"), tr("Status"), tr("Chars"), tr("Attempts")});
    agent_table_->horizontalHeader()->setStretchLastSection(true);
    agent_table_->setEditTriggers(QAbstractItemView::NoEditTriggers);
    tabs->addTab(agent_table_, tr("Agents"));

    decision_view_ = new QTextBrowser(right);
    tabs->addTab(decision_view_, tr("Decision"));
    context_view_ = new QTextBrowser(right);
    tabs->addTab(context_view_, tr("Context"));
    diagnostics_view_ = new QTextBrowser(right);
    tabs->addTab(diagnostics_view_, tr("Diagnostics"));

    right_layout->addWidget(tabs, 1);
    split->addWidget(right);
    split->setStretchFactor(0, 0);
    split->setStretchFactor(1, 1);
    root->addWidget(split, 1);

    connect(run_, &QPushButton::clicked, this, &AiResearchScreen::start_research);
    connect(cancel_, &QPushButton::clicked, this, &AiResearchScreen::cancel_research);
    connect(diagnostics_button, &QPushButton::clicked, this, &AiResearchScreen::run_diagnostics);
    connect(refresh_symbols, &QPushButton::clicked, this, [this] { refresh_catalog(true); });
    connect(history_, &QListWidget::itemClicked, this, &AiResearchScreen::open_session);
    connect(symbol_search_, &QLineEdit::textChanged, this, [this](const QString&) { apply_catalog(); });
    connect(symbol_filter_, qOverload<int>(&QComboBox::currentIndexChanged), this,
            [this](int) { apply_catalog(); });
    connect(instrument_, &QComboBox::currentTextChanged, this, [this](const QString&) {
        // A category chosen for another instrument must not survive.
        category_->setCurrentIndex(0);
        const QVariantMap row = instrument_->currentData().toMap();
        if (!row.isEmpty())
            set_status(tr("%1 - %2 - %3")
                           .arg(instrument_->currentText(),
                                row.value("category").toString(),
                                row.value("path").toString()));
        request_data();
    });
}

void AiResearchScreen::subscribe_topics() {
    auto& hub = datahub::DataHub::instance();
    hub.subscribe_pattern(this, "smc:candle:*", [this](const QString&, const QVariant&) { refresh_market(); });
    hub.subscribe_pattern(this, "mt5:symbols*", [this](const QString&, const QVariant& value) {
        const QVariantMap payload = value.toMap();
        catalog_.clear();
        for (const QVariant& row : payload.value("symbols").toList())
            catalog_.append(row.toMap());
        apply_catalog();
    });
    hub.subscribe_pattern_errors(this, "mt5:symbols*", [this](const QString&, const QString& error) {
        set_status(tr("MT5 symbol catalog error: %1").arg(error));
    });
}

void AiResearchScreen::request_data() {
    if (instrument_->currentText().isEmpty())
        return;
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

void AiResearchScreen::refresh_catalog(bool manual) {
    set_status(tr("Loading MT5 instruments..."));
    datahub::DataHub::instance().request(
        manual ? QStringLiteral("mt5:symbols:manual") : QStringLiteral("mt5:symbols"), true);
}

void AiResearchScreen::apply_catalog() {
    const QString search = symbol_search_->text().trimmed().toLower();
    const QString filter = symbol_filter_->currentText();
    const QString previous = instrument_->currentText();
    {
        const QSignalBlocker blocker(instrument_);
        instrument_->clear();
        for (const QVariantMap& row : catalog_) {
            const QString name = row.value("name").toString();
            const QString description = row.value("description").toString();
            const QString category = row.value("category").toString();
            if (!search.isEmpty() && !name.toLower().contains(search) &&
                !description.toLower().contains(search))
                continue;
            if (filter == QStringLiteral("Visible") && !row.value("visible").toBool())
                continue;
            if (filter == QStringLiteral("Synthetic") && category != QStringLiteral("synthetic"))
                continue;
            if (filter == QStringLiteral("Forex") && category != QStringLiteral("fx"))
                continue;
            if (filter == QStringLiteral("Index") && category != QStringLiteral("index"))
                continue;
            if (filter == QStringLiteral("Commodity") && category != QStringLiteral("commodity"))
                continue;
            if (filter == QStringLiteral("Crypto") && category != QStringLiteral("crypto"))
                continue;
            instrument_->addItem(name, row);
        }
        const int index = instrument_->findText(previous);
        if (index >= 0)
            instrument_->setCurrentIndex(index);
    }
    if (!catalog_.isEmpty())
        set_status(tr("%1 instruments shown (%2 in the MT5 catalog)")
                       .arg(instrument_->count()).arg(catalog_.size()));
    // Only a real selection change triggers a data request - not every
    // keystroke in the search box.
    const QString selected = instrument_->currentText();
    if (!selected.isEmpty() && selected != previous) {
        category_->setCurrentIndex(0);
        request_data();
    } else if (!selected.isEmpty() && previous.isEmpty()) {
        request_data();
    }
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

void AiResearchScreen::launch(bool diagnostic_mode) {
    diagnostic_mode_ = diagnostic_mode;
    if (diagnostic_mode_) {
        diagnostic_lines_.clear();
        diagnostics_view_->clear();
    }

    if (instrument_->currentText().isEmpty()) {
        set_status(tr("Select an MT5 instrument first."));
        return;
    }
    if (catalog_.isEmpty()) {
        diagnostic(QStringLiteral("MT5 symbol catalog"), false, tr("empty"));
        set_status(tr("MT5 symbol catalog is not available yet."));
        return;
    }
    diagnostic(QStringLiteral("MT5 symbol catalog"), true,
               QStringLiteral("%1 symbols").arg(catalog_.size()));

    QStringList missing;
    for (const QString& tf : kTimeframes)
        if (candles_.value(tf).isEmpty())
            missing << tf;
    diagnostic(QStringLiteral("Five timeframes available"), missing.isEmpty(),
               missing.isEmpty() ? QString() : tr("missing %1").arg(missing.join(QStringLiteral(","))));
    if (!missing.isEmpty()) {
        set_status(tr("Waiting for MT5 candles: %1").arg(missing.join(QStringLiteral(","))));
        request_data();
        return;
    }
    diagnostic(QStringLiteral("Selected symbol"), true, instrument_->currentText());

    auto& llm = ai_chat::LlmService::instance();
    diagnostic(QStringLiteral("LLM provider configured"), llm.is_configured(),
               QStringLiteral("%1 / %2").arg(llm.active_provider(), llm.active_model()));
    llm_label_->setText(llm.is_configured()
                            ? tr("LLM: %1 / %2").arg(llm.active_provider(), llm.active_model())
                            : tr("LLM: not configured"));
    if (!llm.is_configured()) {
        set_status(tr("No LLM provider configured (Settings > LLM configuration)."));
        return;
    }

    cancelled_ = false;
    agent_retries_ = 0;
    agent_parse_retries_ = 0;
    agent_index_ = 0;
    agent_prompts_ = QJsonArray();
    agent_answers_ = QJsonObject();
    prior_agents_.clear();
    resolved_category_.clear();
    repair_attempted_.clear();
    repair_queue_.clear();
    repair_instructions_.clear();
    repairing_agent_.clear();
    session_id_.clear();
    run_->setEnabled(false);
    cancel_->setEnabled(true);

    const QByteArray data = frames_payload();
    const QString instrument = instrument_->currentText();
    const QString category = category_->currentText();
    set_status(tr("Building the shared market context..."));

    call_python(QStringLiteral("market_context"), kResearchAnalyst,
                {"context", "--data", "-", "--instrument", instrument, "--category", category},
                data,
                [this, instrument](const QJsonObject& context) {
                    const QJsonObject info = context.value("instrument").toObject();
                    diagnostic(QStringLiteral("Market context generated"), true,
                               context.value("context_hash").toString().left(12));
                    diagnostic(QStringLiteral("Category resolved"), true,
                               info.value("category").toString());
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
                    context_view_->setPlainText(
                        QString::fromUtf8(QJsonDocument(context).toJson(QJsonDocument::Indented)));
                    // The session stores the category the context resolved
                    // (V75 -> synthetic), never the raw "auto" from the combo.
                    const QString resolved_category = info.value("category").toString();
                    resolved_category_ = resolved_category;
                    call_python(QStringLiteral("workspace_start"), kResearchAnalyst,
                                {"workspace", "--action", "start", "--instrument", instrument,
                                 "--category", resolved_category,
                                 "--timeframes", "H4,H1,M15,M5,M1",
                                 "--as-of", context.value("as_of").toString(),
                                 "--context-hash", context.value("context_hash").toString()}, {},
                                [this](const QJsonObject& session) {
                                    session_id_ = session.value("id").toString();
                                    diagnostic(QStringLiteral("Workspace session created"), true,
                                               short_id(session_id_));
                                    call_python(QStringLiteral("research_plan"), kResearchAnalyst,
                                                {"research-plan", "--context", QStringLiteral("@") + context_path_},
                                                {},
                                                [this](const QJsonObject& plan) {
                                                    agent_prompts_ = plan.value("agents").toArray();
                                                    // Later rounds are re-planned with the real
                                                    // reports; the analysis round is not.
                                                    const QJsonObject rounds = plan.value("team_config").toObject()
                                                                                   .value("rounds").toObject();
                                                    for (auto it = rounds.begin(); it != rounds.end(); ++it) {
                                                        if (it.key() == QStringLiteral("analysis"))
                                                            continue;
                                                        for (const QJsonValue& value : it.value().toArray())
                                                            prior_agents_.insert(value.toString());
                                                    }
                                                    const bool ten = agent_prompts_.size() == 10;
                                                    diagnostic(QStringLiteral("Research plan contains 10 agents"),
                                                               ten, QString::number(agent_prompts_.size()));
                                                    if (!ten) {
                                                        fail_stage(QStringLiteral("research_plan"),
                                                                   tr("expected 10 agents, got %1")
                                                                       .arg(agent_prompts_.size()),
                                                                   true);
                                                        return;
                                                    }
                                                    agent_table_->setRowCount(int(agent_prompts_.size()));
                                                    for (int i = 0; i < agent_prompts_.size(); ++i) {
                                                        const QJsonObject entry = agent_prompts_.at(i).toObject();
                                                        agent_table_->setItem(i, 0, new QTableWidgetItem(
                                                            entry.value("agent").toString()));
                                                        agent_table_->setItem(i, 1, new QTableWidgetItem(tr("pending")));
                                                        agent_table_->setItem(i, 2, new QTableWidgetItem(QStringLiteral("0")));
                                                        agent_table_->setItem(i, 3, new QTableWidgetItem(QStringLiteral("0")));
                                                    }
                                                    start_next_agent();
                                                },
                                                [this](const QString& error) {
                                                    fail_stage(QStringLiteral("research_plan"), error, true);
                                                });
                                },
                                [this](const QString& error) {
                                    fail_stage(QStringLiteral("workspace_start"), error, false);
                                });
                },
                [this](const QString& error) {
                    fail_stage(QStringLiteral("market_context"), error, false);
                });
}

void AiResearchScreen::start_next_agent() {
    if (agent_index_ >= agent_prompts_.size()) {
        evaluate();
        return;
    }
    const QJsonObject entry = agent_prompts_.at(agent_index_).toObject();
    const QString agent = entry.value("agent").toString();
    // Applicability is decided BEFORE any model call: on a synthetic index,
    // macro and news cannot be directional inputs. They stay in the run with
    // an explicit NOT_APPLICABLE status instead of costing two LLM calls.
    if (resolved_category_ == QStringLiteral("synthetic") &&
        (agent == QStringLiteral("macro_analyst") || agent == QStringLiteral("news_analyst"))) {
        record_not_applicable(agent);
        return;
    }
    current_prior_agents_.clear();
    current_replanning_status_.clear();
    if (prior_agents_.contains(agent) && !agent_answers_.isEmpty()) {
        current_prior_agents_ = agent_answers_.keys();
        current_replanning_status_ = QStringLiteral("pending");
        // Split the prior answers: usable JSON is given to the agent as
        // material to audit, an empty/invalid answer only as a diagnosis -
        // never as if it were an analytic conclusion.
        current_prior_parseable_.clear();
        current_prior_unusable_.clear();
        QJsonObject prior;
        for (auto it = agent_answers_.begin(); it != agent_answers_.end(); ++it) {
            QJsonObject envelope = it.value().toObject();
            const QString text = envelope.value(QStringLiteral("response")).toString();
            const bool usable = envelope.value(QStringLiteral("error")).toString().isEmpty()
                                && has_json_object(text);
            envelope.insert(QStringLiteral("transport_status"),
                            usable ? QStringLiteral("usable")
                                   : (text.trimmed().isEmpty() ? QStringLiteral("empty")
                                                              : QStringLiteral("invalid_json")));
            if (usable)
                current_prior_parseable_.append(it.key());
            else
                current_prior_unusable_.append(it.key());
            prior.insert(it.key(), envelope);
        }
        // Re-plan this agent with the reports already produced: the Red Team
        // must audit real answers, not a plan built before they existed.
        const QString prior_path = temp_json(prior);
        set_status(tr("Preparing %1 with the other agents' reports...").arg(agent));
        call_python(QStringLiteral("research_plan_prior"), kResearchAnalyst,
                    {"research-plan", "--context", QStringLiteral("@") + context_path_,
                     "--agent", agent, "--prior", QStringLiteral("@") + prior_path}, {},
                    [this, agent, entry](const QJsonObject& plan) {
                        const QJsonArray agents = plan.value("agents").toArray();
                        if (agents.isEmpty()) {
                            current_replanning_status_ = QStringLiteral("empty_plan");
                            set_status(tr("%1: empty prior plan - static prompt used.").arg(agent));
                            dispatch_agent(agent, entry.value("messages").toArray());
                            return;
                        }
                        current_replanning_status_ = QStringLiteral("success");
                        dispatch_agent(agent, agents.at(0).toObject().value("messages").toArray());
                    },
                    [this, agent, entry](const QString& error) {
                        current_replanning_status_ = QStringLiteral("fallback");
                        set_status(tr("%1: prior reports unavailable (%2) - static prompt used.")
                                       .arg(agent, error.left(120)));
                        dispatch_agent(agent, entry.value("messages").toArray());
                    });
        return;
    }
    dispatch_agent(agent, entry.value("messages").toArray());
}

void AiResearchScreen::record_not_applicable(const QString& agent) {
    // Deterministic placeholder for a role that cannot contribute on this
    // instrument. It is labelled host_generated and never claims a model call.
    const bool macro = agent == QStringLiteral("macro_analyst");
    QJsonObject payload;
    payload.insert(QStringLiteral("agent"), agent);
    payload.insert(QStringLiteral("role"), macro ? QStringLiteral("Macro Analyst")
                                                : QStringLiteral("News Analyst"));
    payload.insert(QStringLiteral("findings"), QJsonArray());
    payload.insert(QStringLiteral("evidence"), QJsonArray());
    payload.insert(QStringLiteral("scenarios"),
                   QJsonObject{{QStringLiteral("bullish"), QJsonArray()},
                               {QStringLiteral("bearish"), QJsonArray()}});
    payload.insert(QStringLiteral("invalidations"), QJsonArray());
    payload.insert(QStringLiteral("confidence"), QStringLiteral("low"));
    payload.insert(QStringLiteral("insufficient_evidence"), true);
    payload.insert(QStringLiteral("host_generated"), true);
    payload.insert(QStringLiteral("note"), macro
                 ? QStringLiteral("NOT_APPLICABLE: synthetic index - macro is not a directional factor")
                 : QStringLiteral("NOT_APPLICABLE: synthetic index - news is informational only"));

    QJsonObject envelope;
    envelope.insert(QStringLiteral("response"),
                    QString::fromUtf8(QJsonDocument(payload).toJson(QJsonDocument::Compact)));
    envelope.insert(QStringLiteral("provider"), QString());
    envelope.insert(QStringLiteral("model"), QString());
    envelope.insert(QStringLiteral("attempts"), 0);
    envelope.insert(QStringLiteral("retry_count"), 0);
    envelope.insert(QStringLiteral("response_empty"), false);
    envelope.insert(QStringLiteral("error"), QString());
    envelope.insert(QStringLiteral("skipped"), QStringLiteral("not_applicable"));
    envelope.insert(QStringLiteral("reason"),
                    QStringLiteral("synthetic instrument: macro/news is not a directional input"));
    agent_answers_.insert(agent, envelope);

    if (agent_table_->item(agent_index_, 1))
        agent_table_->item(agent_index_, 1)->setText(tr("NOT_APPLICABLE"));
    if (agent_table_->item(agent_index_, 2))
        agent_table_->item(agent_index_, 2)->setText(QStringLiteral("0"));
    if (agent_table_->item(agent_index_, 3))
        agent_table_->item(agent_index_, 3)->setText(QStringLiteral("0"));
    ++agent_index_;
    start_next_agent();
}

void AiResearchScreen::dispatch_agent(const QString& agent, const QJsonArray& messages) {
    current_agent_ = agent;
    if (diagnostic_mode_ && agent_index_ == 0 && agent_retries_ == 0)
        diagnostic(QStringLiteral("First agent request dispatched"), true, current_agent_);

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
    agent_started_at_ = QDateTime::currentDateTimeUtc().toString(Qt::ISODate);
    llm_provider_ = ai_chat::LlmService::instance().active_provider();
    llm_model_ = ai_chat::LlmService::instance().active_model();
    pending_session_ = QStringLiteral("research-%1").arg(
        QUuid::createUuid().toString(QUuid::WithoutBraces));
    const int attempts_used = agent_retries_ + agent_parse_retries_;
    if (agent_table_->item(agent_index_, 1))
        agent_table_->item(agent_index_, 1)->setText(
            attempts_used ? tr("retry %1").arg(attempts_used) : tr("running"));
    set_status(tr("Agent %1/%2: %3").arg(agent_index_ + 1).arg(int(agent_prompts_.size())).arg(current_agent_));

    ai_chat::LlmService::instance().chat_streaming(
        user_message, history,
        [this](const QString& chunk, bool) {
            // on_chunk runs on a background thread: marshal to the UI thread.
            QMetaObject::invokeMethod(this, [this, chunk] { reply_buffer_ += chunk; },
                                      Qt::QueuedConnection);
        },
        ai_chat::LlmService::ToolPolicy::None, pending_session_, output_budget_for(agent));
}

void AiResearchScreen::on_llm_finished(const ai_chat::LlmResponse& response) {
    if (pending_session_.isEmpty() || response.origin_session_id != pending_session_)
        return;
    pending_session_.clear();

    if (diagnostic_mode_) {
        diagnostic(QStringLiteral("First LLM response received"), response.success,
                   response.success ? tr("%1 chars").arg(reply_buffer_.size())
                                    : response.error.left(120));
        diagnostic_mode_ = false;
        if (!session_id_.isEmpty())
            call_python(QStringLiteral("workspace_cancel"), kResearchAnalyst,
                        {"workspace", "--action", "cancel", "--session", session_id_},
                        {}, nullptr, nullptr);
        run_->setEnabled(true);
        cancel_->setEnabled(false);
        return;
    }

    if (response.cancelled) {
        if (agent_table_->item(agent_index_, 1))
            agent_table_->item(agent_index_, 1)->setText(tr("cancelled"));
        cancel_research();
        return;
    }

    // The final content is authoritative; the streamed buffer is only a
    // fallback because chunks are delivered asynchronously.
    const QString final_text = response.content.trimmed().isEmpty() ? reply_buffer_
                                                                     : response.content;
    const bool structural_failure = response.success && !has_json_object(final_text);

    // Two independent budgets: a request failure and a non-JSON answer are
    // different problems. No retry during a repair pass.
    if (!response.success && agent_retries_ < kAgentRetries && !cancelled_ &&
        repairing_agent_.isEmpty()) {
        ++agent_retries_;
        if (agent_table_->item(agent_index_, 3))
            agent_table_->item(agent_index_, 3)->setText(
                QString::number(agent_retries_ + agent_parse_retries_));
        if (agent_table_->item(agent_index_, 1))
            agent_table_->item(agent_index_, 1)->setText(tr("retry %1").arg(agent_retries_));
        set_status(tr("Agent %1 failed (%2) - retry %3/%4")
                       .arg(current_agent_, response.error.left(80))
                       .arg(agent_retries_).arg(kAgentRetries));
        QTimer::singleShot(1500 * agent_retries_, this, [this] {
            if (!cancelled_)
                start_next_agent();
        });
        return;
    }
    if (structural_failure && agent_parse_retries_ < kParseRetries && !cancelled_ &&
        repairing_agent_.isEmpty()) {
        ++agent_parse_retries_;
        if (agent_table_->item(agent_index_, 3))
            agent_table_->item(agent_index_, 3)->setText(
                QString::number(agent_retries_ + agent_parse_retries_));
        if (agent_table_->item(agent_index_, 1))
            agent_table_->item(agent_index_, 1)->setText(tr("retry %1").arg(agent_parse_retries_));
        set_status(tr("Agent %1 returned no JSON object - retry %2/%3")
                       .arg(current_agent_).arg(agent_parse_retries_).arg(kParseRetries));
        QTimer::singleShot(1500 * agent_parse_retries_, this, [this] {
            if (!cancelled_)
                start_next_agent();
        });
        return;
    }
    const bool repairing = !repairing_agent_.isEmpty();
    const int retries_used = agent_retries_ + agent_parse_retries_;
    agent_retries_ = 0;
    agent_parse_retries_ = 0;

    // Envelope (not raw text) so the Python trace can attribute provider,
    // model, timing and retries to each agent; research-evaluate also
    // accepts the legacy raw-string and {"error": ...} shapes.
    QJsonObject envelope;
    envelope.insert(QStringLiteral("response"), response.success ? final_text : QString());
    // Who actually answered, not who was configured at dispatch time.
    envelope.insert(QStringLiteral("provider"),
                    response.provider.isEmpty() ? llm_provider_ : response.provider);
    envelope.insert(QStringLiteral("model"),
                    response.model.isEmpty() ? llm_model_ : response.model);
    envelope.insert(QStringLiteral("started_at"), agent_started_at_);
    envelope.insert(QStringLiteral("completed_at"),
                    QDateTime::currentDateTimeUtc().toString(Qt::ISODate));
    envelope.insert(QStringLiteral("attempts"), retries_used + 1 + (repairing ? 1 : 0));
    envelope.insert(QStringLiteral("retry_count"), retries_used);
    envelope.insert(QStringLiteral("prompt_tokens"), response.prompt_tokens);
    envelope.insert(QStringLiteral("completion_tokens"), response.completion_tokens);
    envelope.insert(QStringLiteral("total_tokens"), response.total_tokens);
    envelope.insert(QStringLiteral("content_chars"), response.content.size());
    envelope.insert(QStringLiteral("buffer_chars"), reply_buffer_.size());
    envelope.insert(QStringLiteral("response_empty"), final_text.trimmed().isEmpty());
    envelope.insert(QStringLiteral("repair"), repairing);
    envelope.insert(QStringLiteral("requested_max_output_tokens"),
                    response.requested_max_output_tokens);
    envelope.insert(QStringLiteral("reasoning_tokens"), response.reasoning_tokens);
    envelope.insert(QStringLiteral("visible_output_tokens"), response.visible_output_tokens);
    envelope.insert(QStringLiteral("finish_reason"), response.finish_reason);
    envelope.insert(QStringLiteral("request_id"), response.request_id);
    envelope.insert(QStringLiteral("error"), response.success ? QString() : response.error);
    if (!current_prior_agents_.isEmpty()) {
        envelope.insert(QStringLiteral("prior_agents_received"),
                        QJsonArray::fromStringList(current_prior_agents_));
        envelope.insert(QStringLiteral("prior_reports_count"), current_prior_agents_.size());
        envelope.insert(QStringLiteral("prior_parseable_agents"),
                        QJsonArray::fromStringList(current_prior_parseable_));
        envelope.insert(QStringLiteral("prior_unusable_agents"),
                        QJsonArray::fromStringList(current_prior_unusable_));
        envelope.insert(QStringLiteral("replanning_status"), current_replanning_status_);
    }
    agent_answers_.insert(current_agent_, QJsonValue(envelope));
    if (agent_table_->item(agent_index_, 1))
        agent_table_->item(agent_index_, 1)->setText(
            repairing ? tr("repaired") : (response.success ? tr("done") : tr("error")));
    if (agent_table_->item(agent_index_, 2))
        agent_table_->item(agent_index_, 2)->setText(QString::number(final_text.size()));

    if (repairing) {
        repairing_agent_.clear();
        run_next_repair();
        return;
    }
    ++agent_index_;
    start_next_agent();
}

void AiResearchScreen::evaluate() {
    set_status(tr("Evaluating the team reports..."));
    const QString reports_path = temp_json(agent_answers_);
    call_python(QStringLiteral("research_evaluate"), kResearchAnalyst,
                {"research-evaluate", "--context", QStringLiteral("@") + context_path_,
                 "--reports", QStringLiteral("@") + reports_path}, {},
                [this](const QJsonObject& result) {
                    decision_view_->setPlainText(QString::fromUtf8(
                        QJsonDocument(result.value("decision").toObject())
                            .toJson(QJsonDocument::Indented)));
                    // A validation failure with a known repair gets one
                    // targeted pass before the result is saved.
                    if (begin_repairs(result))
                        return;
                    save_evaluation(result);
                },
                [this](const QString& error) {
                    fail_stage(QStringLiteral("research_evaluate"), error, true);
                });
}

void AiResearchScreen::save_evaluation(const QJsonObject& result) {
    const QString result_path = temp_json(result);
    call_python(QStringLiteral("workspace_save"), kResearchAnalyst,
                {"workspace", "--action", "save", "--session", session_id_,
                 "--result", QStringLiteral("@") + result_path}, {},
                [this](const QJsonObject& saved) {
                    set_status(tr("Research saved (%1).")
                                   .arg(saved.value("status").toString()));
                    run_->setEnabled(true);
                    cancel_->setEnabled(false);
                    load_history();
                },
                [this](const QString& error) {
                    fail_stage(QStringLiteral("workspace_save"), error, false);
                });
}

bool AiResearchScreen::begin_repairs(const QJsonObject& result) {
    const QJsonObject reports = result.value(QStringLiteral("reports")).toObject();
    repair_queue_.clear();
    repair_instructions_.clear();
    for (auto it = reports.begin(); it != reports.end(); ++it) {
        if (repair_attempted_.contains(it.key()))
            continue;
        const QJsonObject diagnostic = it.value().toObject();
        if (diagnostic.value(QStringLiteral("status")).toString()
            != QStringLiteral("validation_failed"))
            continue;
        QString errors;
        for (const QJsonValue& value : diagnostic.value(QStringLiteral("errors")).toArray())
            errors += value.toString() + QStringLiteral(" ");
        if (errors.contains(QStringLiteral("quoted a statistic"))) {
            repair_queue_ << it.key();
            repair_instructions_.insert(
                it.key(),
                tr("Your previous answer quoted a statistic unavailable in history_stats. "
                   "Remove that statistic and return only conclusions supported by the "
                   "supplied data. Set insufficient_evidence=true."));
        }
    }
    if (repair_queue_.isEmpty())
        return false;
    for (const QString& agent : repair_queue_)
        repair_attempted_.insert(agent);
    run_next_repair();
    return true;
}

void AiResearchScreen::run_next_repair() {
    if (repair_queue_.isEmpty()) {
        repairing_agent_.clear();
        evaluate();
        return;
    }
    const QString agent = repair_queue_.takeFirst();
    int index = -1;
    QJsonArray messages;
    for (int i = 0; i < agent_prompts_.size(); ++i) {
        const QJsonObject candidate = agent_prompts_.at(i).toObject();
        if (candidate.value(QStringLiteral("agent")).toString() == agent) {
            index = i;
            messages = candidate.value(QStringLiteral("messages")).toArray();
            break;
        }
    }
    if (index < 0) {
        run_next_repair();
        return;
    }
    QJsonObject instruction;
    instruction.insert(QStringLiteral("role"), QStringLiteral("user"));
    instruction.insert(QStringLiteral("content"), repair_instructions_.value(agent));
    messages.append(instruction);
    agent_index_ = index;
    repairing_agent_ = agent;
    set_status(tr("Repairing %1 after a validation failure...").arg(agent));
    dispatch_agent(agent, messages);
}

void AiResearchScreen::fail_stage(const QString& stage, const QString& error, bool mark_failed) {
    set_status(tr("Python error at stage: %1 - %2").arg(stage, error.left(300)));
    run_->setEnabled(true);
    cancel_->setEnabled(false);
    pending_session_.clear();
    cancelled_ = true;
    if (mark_failed && !session_id_.isEmpty()) {
        const QString id = session_id_;
        session_id_.clear();
        // Keep what happened in the session history: stage, error and the
        // answers already collected, so a failed run stays inspectable.
        QJsonObject partial;
        partial.insert(QStringLiteral("stage"), stage);
        partial.insert(QStringLiteral("error"), error);
        partial.insert(QStringLiteral("agent"), current_agent_);
        partial.insert(QStringLiteral("agent_index"), agent_index_);
        partial.insert(QStringLiteral("answers"), agent_answers_);
        const QString path = temp_json(partial);
        // Best effort: never recurse into another failure handler.
        call_python(QStringLiteral("workspace_save_failed"), kResearchAnalyst,
                    {"workspace", "--action", "save", "--session", id, "--status", "failed",
                     "--result", QStringLiteral("@") + path},
                    {},
                    [this](const QJsonObject&) { load_history(); },
                    [this](const QString&) { load_history(); });
    } else {
        load_history();
    }
}

void AiResearchScreen::cancel_research() {
    cancelled_ = true;
    if (!pending_session_.isEmpty()) {
        ai_chat::LlmService::instance().cancel_active_request(pending_session_);
        pending_session_.clear();
    }
    if (!session_id_.isEmpty()) {
        call_python(QStringLiteral("workspace_cancel"), kResearchAnalyst,
                    {"workspace", "--action", "cancel", "--session", session_id_}, {},
                    [this](const QJsonObject&) {
                        set_status(tr("Research cancelled."));
                        run_->setEnabled(true);
                        cancel_->setEnabled(false);
                        load_history();
                    },
                    nullptr);
    } else {
        run_->setEnabled(true);
        cancel_->setEnabled(false);
    }
}

void AiResearchScreen::load_history() {
    call_python(QStringLiteral("workspace_list"), kResearchAnalyst,
                {"workspace", "--action", "list", "--limit", "30"}, {},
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
                },
                nullptr);
}

void AiResearchScreen::open_session(QListWidgetItem* item) {
    const QString id = item->data(Qt::UserRole).toString();
    call_python(QStringLiteral("workspace_get"), kResearchAnalyst,
                {"workspace", "--action", "get", "--session", id}, {},
                [this](const QJsonObject& session) {
                    const QJsonValue result = session.value("result");
                    if (result.isObject())
                        decision_view_->setPlainText(QString::fromUtf8(
                            QJsonDocument(result.toObject()).toJson(QJsonDocument::Indented)));
                    else
                        decision_view_->setPlainText(tr("Session %1: no result yet.")
                                                         .arg(session.value("status").toString()));
                },
                nullptr);
}

void AiResearchScreen::diagnostic(const QString& name, bool ok, const QString& detail) {
    if (!diagnostic_mode_)
        return;
    diagnostic_lines_ << QStringLiteral("%1 %2%3")
                             .arg(ok ? QStringLiteral("PASS") : QStringLiteral("FAIL"), name,
                                  detail.isEmpty() ? QString() : QStringLiteral(" - ") + detail);
    diagnostics_view_->setPlainText(diagnostic_lines_.join(QLatin1Char('\n')));
}

void AiResearchScreen::call_python(const QString& stage, const QString& script,
                                   const QStringList& args, const QByteArray& stdin_data,
                                   std::function<void(const QJsonObject&)> on_json,
                                   std::function<void(const QString&)> on_error) {
    QPointer<AiResearchScreen> self(this);
    python::PythonRunner::instance().run(
        script, args,
        [self, stage, on_json, on_error](python::PythonResult result) {
            if (!self)
                return;
            if (!result.success) {
                const QString error = result.error.isEmpty() ? result.output.left(400) : result.error;
                self->set_status(tr("Python error at stage: %1 - %2").arg(stage, error.left(300)));
                self->diagnostic(QStringLiteral("Python stage ") + stage, false, error.left(160));
                if (on_error)
                    on_error(error);
                return;
            }
            const QJsonDocument doc =
                QJsonDocument::fromJson(python::extract_json(result.output).toUtf8());
            if (!doc.isObject()) {
                const QString error = QStringLiteral("invalid JSON: ") + result.output.left(200);
                self->set_status(tr("Python error at stage: %1 - %2").arg(stage, error));
                self->diagnostic(QStringLiteral("Python stage ") + stage, false, error.left(160));
                if (on_error)
                    on_error(error);
                return;
            }
            const QJsonObject object = doc.object();
            // A null/empty "error" is not a failure: session payloads carry a
            // nullable error field that is null on success.
            const QJsonValue error_value = object.value(QStringLiteral("error"));
            if (error_value.isString() && !error_value.toString().isEmpty()) {
                const QString error = error_value.toString();
                self->set_status(tr("Python error at stage: %1 - %2").arg(stage, error));
                self->diagnostic(QStringLiteral("Python stage ") + stage, false, error.left(160));
                if (on_error)
                    on_error(error);
                return;
            }
            if (on_json)
                on_json(object);
        },
        {}, stdin_data);
}

QString AiResearchScreen::temp_json(const QJsonObject& obj) const {
    // Edition-owned temp folder: the private build's uninstaller sweeps
    // %TEMP%\fincept_*, so a fixed shared name must never be used there.
    const QString path = AppPaths::temp_file(
        QStringLiteral("research_%1.json")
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
