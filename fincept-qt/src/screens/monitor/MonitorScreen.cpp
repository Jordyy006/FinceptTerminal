#include "screens/monitor/MonitorScreen.h"

#include "core/events/EventBus.h"
#include "monitor/MonitorCoordinator.h"
#include "monitor/MonitorNotificationService.h"
#include "monitor/MonitorQualificationService.h"
#include "storage/repositories/MonitorEventRepository.h"
#include "storage/repositories/MonitorQualificationRepository.h"
#include "storage/repositories/MonitorWatchRepository.h"
#include "storage/repositories/SettingsRepository.h"
#include "ui/widgets/KpiStrip.h"
#include "ui/widgets/ScreenCommandBar.h"
#include "ui/widgets/ScreenStatusBar.h"
#include "ui/widgets/StatTile.h"

#include <QCheckBox>
#include <QComboBox>
#include <QDateTime>
#include <QFormLayout>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLabel>
#include <QLineEdit>
#include <QMessageBox>
#include <QPushButton>
#include <QSignalBlocker>
#include <QSpinBox>
#include <QSplitter>
#include <QTableWidget>
#include <QTabWidget>
#include <QTextBrowser>
#include <QTimer>
#include <QVBoxLayout>

namespace fincept::screens {

namespace {

const QStringList kTimeframes{QStringLiteral("H4"), QStringLiteral("H1"),
                              QStringLiteral("M15"), QStringLiteral("M5"),
                              QStringLiteral("M1")};

struct PolicyField {
    const char* key;
    const char* label;
    int default_value;
    int minimum;
    int maximum;
};

const PolicyField kPolicyFields[] = {
    {"monitor.max_research_per_instrument_per_hour", QT_TRANSLATE_NOOP("MonitorScreen", "Research / instrument / hour"), 2, 1, 100},
    {"monitor.max_research_per_instrument_per_day", QT_TRANSLATE_NOOP("MonitorScreen", "Research / instrument / day"), 6, 1, 1000},
    {"monitor.max_concurrent_research_sessions", QT_TRANSLATE_NOOP("MonitorScreen", "Concurrent sessions"), 1, 1, 8},
    {"monitor.cooldown_seconds_per_instrument", QT_TRANSLATE_NOOP("MonitorScreen", "Cooldown / instrument (s)"), 900, 0, 86400},
    {"monitor.cooldown_seconds_per_policy", QT_TRANSLATE_NOOP("MonitorScreen", "Cooldown / profile (s)"), 300, 0, 86400},
    {"monitor.max_tokens_per_research", QT_TRANSLATE_NOOP("MonitorScreen", "Tokens / research"), 60000, 1000, 1000000},
    {"monitor.max_total_tokens_per_day", QT_TRANSLATE_NOOP("MonitorScreen", "Tokens / day"), 200000, 1000, 10000000},
};

QString short_id(const QString& id) {
    return id.left(8);
}

QString today_utc() {
    return QDateTime::currentDateTimeUtc().date().toString(Qt::ISODate);
}

QString array_text(const QJsonValue& value) {
    QStringList parts;
    for (const QJsonValue& item : value.toArray())
        parts << item.toString();
    return parts.join(QStringLiteral(", "));
}

void prepare_table(QTableWidget* table, const QStringList& headers) {
    table->setColumnCount(static_cast<int>(headers.size()));
    table->setHorizontalHeaderLabels(headers);
    table->horizontalHeader()->setStretchLastSection(true);
    table->setEditTriggers(QAbstractItemView::NoEditTriggers);
    table->setSelectionBehavior(QAbstractItemView::SelectRows);
    table->setSelectionMode(QAbstractItemView::SingleSelection);
    table->verticalHeader()->setVisible(false);
    table->setAlternatingRowColors(false);
}

void set_cell(QTableWidget* table, int row, int column, const QString& text,
              bool provisional = false) {
    auto* item = new QTableWidgetItem(text);
    if (provisional) {
        QFont font = item->font();
        font.setItalic(true);
        item->setFont(font);
    }
    table->setItem(row, column, item);
}

QString html_row(const QString& key, const QString& value) {
    return QStringLiteral("<tr><td style='color:gray;padding-right:12px'>%1</td><td>%2</td></tr>")
        .arg(key.toHtmlEscaped(), value.toHtmlEscaped());
}

} // namespace

MonitorScreen::MonitorScreen(QWidget* parent) : QWidget(parent) {
    build_ui();
    connect_services();
    load_settings();

    refresh_timer_ = new QTimer(this);
    refresh_timer_->setInterval(10 * 1000);
    connect(refresh_timer_, &QTimer::timeout, this, &MonitorScreen::refresh_all);
    refresh_timer_->start();

    populate_catalog();
    apply_service_state();
    refresh_all();
}

// ---------------------------------------------------------------------------
// Construction
// ---------------------------------------------------------------------------

void MonitorScreen::build_ui() {
    auto* root = new QVBoxLayout(this);
    root->setContentsMargins(0, 0, 0, 0);
    root->setSpacing(0);

    command_bar_ = new ui::ScreenCommandBar(this);
    command_bar_->set_title(tr("MONITOR"));
    command_bar_->set_command_field(tr("Filter instruments..."));
    command_bar_->add_action("start", tr("START"), "F5", tr("Start monitoring"),
                             ui::ScreenCommandBar::Role::Primary, 100);
    command_bar_->add_action("pause", tr("PAUSE"), "F6", tr("Pause monitoring"), {}, 90);
    command_bar_->add_action("resume", tr("RESUME"), "F7", tr("Resume monitoring"), {}, 80);
    command_bar_->add_action("stop", tr("STOP"), "F8", tr("Stop monitoring"),
                             ui::ScreenCommandBar::Role::Danger, 70);
    command_bar_->add_action("policy", tr("POLICY"), "P", tr("Research policy settings"), {}, 60);
    root->addWidget(command_bar_);

    kpis_ = new ui::KpiStrip(this);
    kpis_->add_tile("service", tr("SERVICE"));
    kpis_->add_tile("instruments", tr("INSTRUMENTS"));
    kpis_->add_tile("connected", tr("CONNECTED"));
    kpis_->add_tile("stale", tr("STALE / MISSING"));
    kpis_->add_tile("events", tr("EVENTS (recent)"));
    kpis_->add_tile("validated", tr("VALIDATED"));
    kpis_->add_tile("research", tr("RESEARCH"));
    kpis_->add_tile("tokens", tr("TOKENS TODAY"));
    root->addWidget(kpis_);

    auto* filters = new QHBoxLayout;
    filters->setContentsMargins(8, 4, 8, 4);
    search_ = new QLineEdit(this);
    search_->setPlaceholderText(tr("Search instrument..."));
    search_->setMaximumWidth(220);
    filters->addWidget(search_);
    category_filter_ = new QComboBox(this);
    category_filter_->addItems({tr("All categories"), "synthetic", "fx", "index", "commodity", "crypto"});
    filters->addWidget(category_filter_);
    state_filter_ = new QComboBox(this);
    state_filter_->addItems({tr("All states"), "Connected", "Disconnected", "Stale", "Error", "Disabled"});
    filters->addWidget(state_filter_);
    add_symbol_ = new QComboBox(this);
    add_symbol_->setMinimumWidth(220);
    add_symbol_->setEditable(true);
    filters->addWidget(add_symbol_);
    add_button_ = new QPushButton(tr("ADD"), this);
    remove_button_ = new QPushButton(tr("REMOVE"), this);
    enable_button_ = new QPushButton(tr("ENABLE"), this);
    disable_button_ = new QPushButton(tr("DISABLE"), this);
    for (QPushButton* button : {add_button_, remove_button_, enable_button_, disable_button_})
        filters->addWidget(button);
    filters->addStretch(1);
    root->addLayout(filters);

    auto* splitter = new QSplitter(Qt::Horizontal, this);
    watch_table_ = new QTableWidget(splitter);
    prepare_table(watch_table_, {tr("Instrument"), tr("Category"), tr("Mon"), tr("Conn"),
                                 tr("Fresh"), "H4", "H1", "M15", "M5", "M1",
                                 tr("Last event"), tr("Qualification"), tr("Research"),
                                 tr("Decision")});
    splitter->addWidget(watch_table_);

    tabs_ = new QTabWidget(splitter);
    detail_view_ = new QTextBrowser(tabs_);
    tabs_->addTab(detail_view_, tr("Detail"));

    auto* events_page = new QWidget(tabs_);
    auto* events_layout = new QVBoxLayout(events_page);
    events_layout->setContentsMargins(4, 4, 4, 4);
    auto* event_filters = new QHBoxLayout;
    event_type_filter_ = new QComboBox(events_page);
    event_type_filter_->addItem(tr("All types"));
    for (const char* type : {"BOS", "CHOCH", "FVG_FORMED", "ORDER_BLOCK_FORMED",
                             "ZONE_INTERACTION", "ZONE_REJECTION", "DISPLACEMENT",
                             "LIQUIDITY_SWEEP", "LEVEL_BREACH", "STRUCTURE_CONTRADICTION",
                             "HTF_INVALIDATION"})
        event_type_filter_->addItem(QString::fromLatin1(type));
    event_confirmation_filter_ = new QComboBox(events_page);
    event_confirmation_filter_->addItems({tr("All confirmations"), "CONFIRMED", "PROVISIONAL",
                                          "UNCONFIRMED", "INVALIDATED"});
    event_filters->addWidget(event_type_filter_);
    event_filters->addWidget(event_confirmation_filter_);
    event_filters->addStretch(1);
    events_layout->addLayout(event_filters);
    event_table_ = new QTableWidget(events_page);
    prepare_table(event_table_, {tr("Event time"), tr("Detected"), tr("Instrument"), tr("TF"),
                                 tr("Type"), tr("Dir"), tr("Level / zone"), tr("Prio"),
                                 tr("Conf"), tr("Quality"), tr("Qualification")});
    events_layout->addWidget(event_table_);
    tabs_->addTab(events_page, tr("Events"));

    auto* qualification_page = new QWidget(tabs_);
    auto* qualification_layout = new QVBoxLayout(qualification_page);
    qualification_layout->setContentsMargins(4, 4, 4, 4);
    auto* qualification_split = new QSplitter(Qt::Vertical, qualification_page);
    qualification_table_ = new QTableWidget(qualification_split);
    prepare_table(qualification_table_, {tr("ID"), tr("Instrument"), tr("Scenario"), tr("Dir"),
                                         tr("State"), tr("MTF"), tr("Validator"), tr("Updated")});
    qualification_detail_ = new QTextBrowser(qualification_split);
    qualification_split->addWidget(qualification_table_);
    qualification_split->addWidget(qualification_detail_);
    qualification_layout->addWidget(qualification_split);
    tabs_->addTab(qualification_page, tr("Qualifications"));

    research_table_ = new QTableWidget(tabs_);
    prepare_table(research_table_, {tr("Job"), tr("Instrument"), tr("Profile"), tr("Agents"),
                                    tr("State"), tr("Started"), tr("Completed"), tr("Duration"),
                                    tr("Session"), tr("Tokens")});
    tabs_->addTab(research_table_, tr("Research"));

    auto* notifications_page = new QWidget(tabs_);
    auto* notifications_layout = new QVBoxLayout(notifications_page);
    notifications_layout->setContentsMargins(4, 4, 4, 4);
    auto* notification_filters = new QHBoxLayout;
    notification_category_filter_ = new QComboBox(notifications_page);
    notification_category_filter_->addItems({tr("All categories"), "market", "health",
                                             "qualification", "research", "operational"});
    notification_status_filter_ = new QComboBox(notifications_page);
    notification_status_filter_->addItems({tr("All statuses"), "recorded", "pending",
                                           "delivered", "failed"});
    notification_filters->addWidget(notification_category_filter_);
    notification_filters->addWidget(notification_status_filter_);
    notification_filters->addStretch(1);
    notifications_layout->addLayout(notification_filters);
    auto* notification_split = new QSplitter(Qt::Vertical, notifications_page);
    notification_table_ = new QTableWidget(notification_split);
    prepare_table(notification_table_, {tr("Date"), tr("Instrument"), tr("Category"),
                                        tr("Priority"), tr("Title"), tr("Status"),
                                        tr("Reference")});
    notification_detail_ = new QTextBrowser(notification_split);
    notification_split->addWidget(notification_table_);
    notification_split->addWidget(notification_detail_);
    notifications_layout->addWidget(notification_split);
    tabs_->addTab(notifications_page, tr("Notifications"));

    auto* budget_page = new QWidget(tabs_);
    auto* budget_layout = new QVBoxLayout(budget_page);
    budget_layout->setContentsMargins(4, 4, 4, 4);
    budget_total_ = new QLabel(tr("No token usage reported yet."), budget_page);
    budget_note_ = new QLabel(budget_page);
    budget_note_->setWordWrap(true);
    budget_instrument_table_ = new QTableWidget(budget_page);
    prepare_table(budget_instrument_table_, {tr("Instrument"), tr("Prompt"), tr("Completion"),
                                             tr("Total")});
    budget_job_table_ = new QTableWidget(budget_page);
    prepare_table(budget_job_table_, {tr("Job"), tr("Instrument"), tr("Prompt"),
                                      tr("Completion"), tr("Total")});
    budget_layout->addWidget(budget_total_);
    budget_layout->addWidget(budget_note_);
    budget_layout->addWidget(new QLabel(tr("By instrument"), budget_page));
    budget_layout->addWidget(budget_instrument_table_);
    budget_layout->addWidget(new QLabel(tr("By research job"), budget_page));
    budget_layout->addWidget(budget_job_table_);
    tabs_->addTab(budget_page, tr("Budget"));

    auto* settings_page = new QWidget(tabs_);
    auto* settings_layout = new QVBoxLayout(settings_page);
    settings_layout->setContentsMargins(8, 8, 8, 8);
    auto_research_ = new QCheckBox(tr("Automatic AI research"), settings_page);
    settings_layout->addWidget(auto_research_);
    auto* warning = new QLabel(
        tr("Automatic research calls the configured LLM provider and may incur charges. "
           "It is off until you enable it here."),
        settings_page);
    warning->setWordWrap(true);
    settings_layout->addWidget(warning);
    auto* form = new QFormLayout;
    for (const PolicyField& field : kPolicyFields) {
        auto* spin = new QSpinBox(settings_page);
        spin->setRange(field.minimum, field.maximum);
        spin->setValue(field.default_value);
        policy_spins_.insert(QString::fromLatin1(field.key), spin);
        form->addRow(tr(field.label), spin);
    }
    settings_layout->addLayout(form);
    auto* save = new QPushButton(tr("SAVE POLICY"), settings_page);
    settings_layout->addWidget(save);
    settings_layout->addStretch(1);
    tabs_->addTab(settings_page, tr("Settings"));

    splitter->addWidget(tabs_);
    splitter->setStretchFactor(0, 3);
    splitter->setStretchFactor(1, 2);
    root->addWidget(splitter, 1);

    status_bar_ = new ui::ScreenStatusBar(this);
    status_bar_->add_item("state", ui::ScreenStatusBar::Segment::Left, tr("STOPPED"),
                          ui::ScreenStatusBar::Tone::Accent, 100);
    status_bar_->add_item("watch", ui::ScreenStatusBar::Segment::Left, tr("0 instruments"),
                          ui::ScreenStatusBar::Tone::Normal, 90);
    status_bar_->add_item("notice", ui::ScreenStatusBar::Segment::Centre, QString(),
                          ui::ScreenStatusBar::Tone::Normal, 80);
    status_bar_->add_item("updated", ui::ScreenStatusBar::Segment::Right, QString(),
                          ui::ScreenStatusBar::Tone::Dim, 70);
    status_bar_->set_clock(true, true);
    root->addWidget(status_bar_);

    connect(search_, &QLineEdit::textChanged, this, [this](const QString&) { refresh_watchlist(); });
    connect(category_filter_, &QComboBox::currentIndexChanged, this,
            [this](int) { refresh_watchlist(); });
    connect(state_filter_, &QComboBox::currentIndexChanged, this,
            [this](int) { refresh_watchlist(); });
    connect(event_type_filter_, &QComboBox::currentIndexChanged, this,
            [this](int) { refresh_events(); });
    connect(event_confirmation_filter_, &QComboBox::currentIndexChanged, this,
            [this](int) { refresh_events(); });
    connect(add_button_, &QPushButton::clicked, this, [this] {
        const QString symbol = add_symbol_->currentText().trimmed();
        if (symbol.isEmpty())
            return;
        const auto saved = monitor::MonitorCoordinator::instance().add_instrument(symbol);
        set_notice(saved.is_ok() ? tr("Added %1").arg(symbol)
                                : QString::fromStdString(saved.error()), saved.is_err());
        refresh_watchlist();
    });
    connect(remove_button_, &QPushButton::clicked, this, [this] {
        const QString symbol = selected_symbol();
        for (const auto& instrument : instruments_) {
            if (instrument.symbol == symbol) {
                const auto removed = monitor::MonitorCoordinator::instance().remove_instrument(instrument.id);
                set_notice(removed.is_ok() ? tr("Removed %1").arg(symbol)
                                          : QString::fromStdString(removed.error()), removed.is_err());
                break;
            }
        }
        refresh_watchlist();
    });
    connect(enable_button_, &QPushButton::clicked, this, [this] {
        const QString symbol = selected_symbol();
        for (const auto& instrument : instruments_) {
            if (instrument.symbol == symbol) {
                monitor::MonitorCoordinator::instance().set_instrument_enabled(instrument.id, true);
                break;
            }
        }
        refresh_watchlist();
    });
    connect(disable_button_, &QPushButton::clicked, this, [this] {
        const QString symbol = selected_symbol();
        for (const auto& instrument : instruments_) {
            if (instrument.symbol == symbol) {
                monitor::MonitorCoordinator::instance().set_instrument_enabled(instrument.id, false);
                break;
            }
        }
        refresh_watchlist();
    });
    connect(watch_table_, &QTableWidget::cellClicked, this, [this](int row, int) {
        if (auto* item = watch_table_->item(row, 0))
            show_instrument(item->text());
    });
    connect(qualification_table_, &QTableWidget::cellClicked, this, [this](int row, int) {
        if (auto* item = qualification_table_->item(row, 0))
            show_qualification(item->text());
    });
    connect(research_table_, &QTableWidget::cellDoubleClicked, this, [this](int row, int) {
        if (auto* item = research_table_->item(row, 8); item && !item->text().isEmpty())
            open_research_session(item->text());
    });
    connect(save, &QPushButton::clicked, this, &MonitorScreen::save_policy);
    connect(auto_research_, &QCheckBox::toggled, this, &MonitorScreen::set_auto_research);
    connect(notification_category_filter_, &QComboBox::currentIndexChanged, this,
            [this](int) { refresh_notifications(); });
    connect(notification_status_filter_, &QComboBox::currentIndexChanged, this,
            [this](int) { refresh_notifications(); });
    connect(notification_table_, &QTableWidget::cellClicked, this, [this](int row, int) {
        auto* item = notification_table_->item(row, 0);
        if (!item)
            return;
        const QString id = item->data(Qt::UserRole).toString();
        const auto deliveries = monitor::MonitorNotificationService::instance().deliveries(id);
        QString text;
        if (deliveries.is_err()) {
            text = QString::fromStdString(deliveries.error());
        } else if (deliveries.value().isEmpty()) {
            text = tr("No external channel configured: this notification is in the local "
                      "history only and was delivered nowhere.");
        } else {
            for (const auto& delivery : deliveries.value())
                text += tr("%1: %2, attempts %3, next %4, error %5\n")
                            .arg(delivery.channel, delivery.status)
                            .arg(delivery.attempts)
                            .arg(delivery.nextAttemptAt.isEmpty() ? QStringLiteral("-")
                                                                 : delivery.nextAttemptAt,
                                 delivery.lastError.isEmpty() ? QStringLiteral("-")
                                                              : delivery.lastError);
        }
        notification_detail_->setPlainText(text);
    });
}

// ---------------------------------------------------------------------------
// Services
// ---------------------------------------------------------------------------

void MonitorScreen::connect_services() {
    auto& coordinator = monitor::MonitorCoordinator::instance();
    // Command bar actions were declared in build_ui() but never connected:
    // START/PAUSE/RESUME/STOP/POLICY were decorative (service stayed PAUSED).
    connect(command_bar_, &ui::ScreenCommandBar::action_triggered, this,
            [this](const QString& id) {
                auto& coord = monitor::MonitorCoordinator::instance();
                if (id == QStringLiteral("start"))
                    coord.start();
                else if (id == QStringLiteral("pause"))
                    coord.pause();
                else if (id == QStringLiteral("resume"))
                    coord.resume();
                else if (id == QStringLiteral("stop"))
                    coord.stop();
                else if (id == QStringLiteral("policy"))
                    tabs_->setCurrentWidget(tabs_->widget(6));
            });
    connect(&coordinator, &monitor::MonitorCoordinator::state_changed, this,
            [this](monitor::ServiceState) {
                apply_service_state();
                refresh_summary();
            });
    connect(&coordinator, &monitor::MonitorCoordinator::instrument_health_changed, this,
            [this](const QString&, const monitor::InstrumentHealth&) { refresh_watchlist(); });
    connect(&coordinator, &monitor::MonitorCoordinator::watchlist_changed, this,
            [this] { refresh_watchlist(); });
    connect(&coordinator, &monitor::MonitorCoordinator::catalog_changed, this,
            [this](int) { populate_catalog(); });
    connect(&coordinator, &monitor::MonitorCoordinator::error_occurred, this,
            [this](const QString& error) { set_notice(error, true); });
    connect(&coordinator, &monitor::MonitorCoordinator::event_detected, this,
            [this](const monitor::MonitorEvent&) { refresh_events(); });
    connect(&coordinator, &monitor::MonitorCoordinator::event_confirmed, this,
            [this](const monitor::MonitorEvent&) { refresh_events(); });
    connect(&coordinator, &monitor::MonitorCoordinator::event_provisional, this,
            [this](const monitor::MonitorEvent&) { refresh_events(); });
    connect(&coordinator, &monitor::MonitorCoordinator::event_invalidated, this,
            [this](const monitor::MonitorEvent&) { refresh_events(); });
    connect(&coordinator, &monitor::MonitorCoordinator::event_error, this,
            [this](const QString& symbol, const QString& error) {
                set_notice(QStringLiteral("%1: %2").arg(symbol, error), true);
            });

    auto& qualification = monitor::MonitorQualificationService::instance();
    connect(&qualification, &monitor::MonitorQualificationService::qualification_updated, this,
            [this](const QString&, const QString&) { refresh_qualifications(); });
    connect(&qualification, &monitor::MonitorQualificationService::research_job_changed, this,
            [this](const QString&, const QString&) { refresh_research(); });
    connect(&qualification, &monitor::MonitorQualificationService::cycle_finished, this,
            [this](int, int) { refresh_all(); });
    connect(&qualification, &monitor::MonitorQualificationService::error_occurred, this,
            [this](const QString& error) { set_notice(error, true); });

    auto& notifications = monitor::MonitorNotificationService::instance();
    connect(&notifications, &monitor::MonitorNotificationService::history_changed, this,
            [this] { refresh_notifications(); });
    connect(&notifications, &monitor::MonitorNotificationService::notification_recorded, this,
            [this](const monitor::NotificationRecord&) { refresh_notifications(); });
    connect(&notifications, &monitor::MonitorNotificationService::delivery_changed, this,
            [this](const QString&, const QString&, const QString&) { refresh_notifications(); });
}

void MonitorScreen::apply_service_state() {
    const auto state = monitor::MonitorCoordinator::instance().state();
    const QString name = monitor::service_state_name(state);
    if (kpis_ && kpis_->tile("service"))
        kpis_->tile("service")->set_value(name);
    if (status_bar_) {
        status_bar_->set_text("state", name);
        using Tone = ui::ScreenStatusBar::Tone;
        const Tone tone = state == monitor::ServiceState::Running     ? Tone::Ok
                          : state == monitor::ServiceState::Degraded  ? Tone::Warn
                          : state == monitor::ServiceState::Paused    ? Tone::Warn
                          : state == monitor::ServiceState::Error     ? Tone::Danger
                                                                     : Tone::Normal;
        status_bar_->set_tone("state", tone);
    }
}

void MonitorScreen::set_notice(const QString& text, bool error) {
    if (!status_bar_)
        return;
    status_bar_->set_text("notice", text);
    status_bar_->set_tone("notice", error ? ui::ScreenStatusBar::Tone::Danger
                                          : ui::ScreenStatusBar::Tone::Normal);
}

// ---------------------------------------------------------------------------
// Settings
// ---------------------------------------------------------------------------

void MonitorScreen::load_settings() {
    const QSignalBlocker blocker(auto_research_);
    auto_research_->setChecked(
        monitor::MonitorQualificationService::instance().automaticResearchEnabled());
    for (const PolicyField& field : kPolicyFields) {
        const QString key = QString::fromLatin1(field.key);
        const auto stored = SettingsRepository::instance().get(key);
        QSpinBox* spin = policy_spins_.value(key);
        if (spin && stored.is_ok() && !stored.value().isEmpty())
            spin->setValue(stored.value().toInt());
    }
}

void MonitorScreen::save_policy() {
    for (auto it = policy_spins_.begin(); it != policy_spins_.end(); ++it)
        (void)SettingsRepository::instance().set(it.key(), QString::number(it.value()->value()),
                                                 QStringLiteral("monitor"));
    set_notice(tr("Research policy saved."));
}

void MonitorScreen::set_auto_research(bool enabled) {
    auto& service = monitor::MonitorQualificationService::instance();
    if (enabled) {
        const auto answer = QMessageBox::warning(
            this, tr("Enable automatic AI research?"),
            tr("This will call the configured LLM provider automatically and may incur "
               "charges. Enable it?"),
            QMessageBox::Yes | QMessageBox::No, QMessageBox::No);
        if (answer != QMessageBox::Yes) {
            const QSignalBlocker blocker(auto_research_);
            auto_research_->setChecked(false);
            return;
        }
    }
    service.setAutomaticResearchEnabled(enabled);
    set_notice(enabled ? tr("Automatic research enabled.")
                       : tr("Automatic research disabled."));
}

// ---------------------------------------------------------------------------
// Refresh
// ---------------------------------------------------------------------------

void MonitorScreen::refresh_all() {
    refresh_qualifications();
    refresh_events();
    refresh_research();
    refresh_notifications();
    refresh_watchlist();
    refresh_budget();
    refresh_summary();
    if (status_bar_)
        status_bar_->set_text("updated",
                              QDateTime::currentDateTimeUtc().toString(QStringLiteral("HH:mm:ss")) + " UTC");
}

void MonitorScreen::populate_catalog() {
    if (!add_symbol_)
        return;
    const QString previous = add_symbol_->currentText();
    const QSignalBlocker blocker(add_symbol_);
    add_symbol_->clear();
    add_symbol_->addItems(monitor::MonitorCoordinator::instance().catalogSymbols());
    if (!previous.isEmpty())
        add_symbol_->setCurrentText(previous);
}

QString MonitorScreen::selected_symbol() const {
    if (!watch_table_ || watch_table_->currentRow() < 0)
        return {};
    if (auto* item = watch_table_->item(watch_table_->currentRow(), 0))
        return item->text();
    return {};
}

void MonitorScreen::refresh_watchlist() {
    const auto rows = MonitorWatchRepository::instance().list_all();
    instruments_ = rows.is_ok() ? rows.value() : QVector<monitor::MonitorInstrument>{};
    health_ = monitor::MonitorCoordinator::instance().health_all();

    QHash<QString, monitor::InstrumentHealth> health_by_symbol;
    for (const auto& health : health_)
        health_by_symbol.insert(health.symbol, health);

    const QString search = search_->text().trimmed().toLower();
    const QString category = category_filter_->currentIndex() == 0
                                 ? QString()
                                 : category_filter_->currentText();
    const QString state = state_filter_->currentIndex() == 0
                              ? QString()
                              : state_filter_->currentText().toUpper();

    QStringList signature{search, category, state};
    for (const auto& instrument : instruments_) {
        const auto h = health_by_symbol.value(instrument.symbol);
        const QVariantMap snapshot =
            monitor::MonitorCoordinator::instance().marketSnapshot(instrument.symbol);
        signature << instrument.symbol << QString::number(instrument.enabled)
                  << monitor::instrument_state_name(h.state)
                  << (qualification_by_symbol_.value(instrument.symbol)
                          .value(QStringLiteral("state")).toString())
                  << snapshot.value(QStringLiteral("verdict")).toString();
        const QVariantMap timeframe_map = snapshot.value(QStringLiteral("timeframes")).toMap();
        for (const QString& timeframe : kTimeframes)
            signature << timeframe_map.value(timeframe).toMap()
                             .value(QStringLiteral("bias")).toString();
    }
    if (last_signature_.value(QStringLiteral("watchlist")) == signature.join(QLatin1Char('|')))
        return;
    last_signature_.insert(QStringLiteral("watchlist"), signature.join(QLatin1Char('|')));

    const QString previous = selected_symbol();
    watch_table_->setRowCount(0);
    for (const auto& instrument : instruments_) {
        if (!search.isEmpty() && !instrument.symbol.toLower().contains(search))
            continue;
        if (!category.isEmpty() && instrument.category != category)
            continue;
        const auto h = health_by_symbol.value(instrument.symbol);
        if (!state.isEmpty() && monitor::instrument_state_name(h.state) != state)
            continue;

        const int row = watch_table_->rowCount();
        watch_table_->insertRow(row);
        set_cell(watch_table_, row, 0, instrument.symbol);
        set_cell(watch_table_, row, 1, instrument.category.isEmpty() ? "-" : instrument.category);
        set_cell(watch_table_, row, 2, instrument.enabled ? tr("ON") : tr("OFF"));
        set_cell(watch_table_, row, 3, monitor::instrument_state_name(h.state));
        const QString freshness = (!h.staleTimeframes.isEmpty() || !h.missingTimeframes.isEmpty())
                                      ? tr("STALE")
                                      : (h.lastDataMs > 0 ? tr("FRESH") : tr("MISSING"));
        set_cell(watch_table_, row, 4, freshness);

        const QVariantMap snapshot = monitor::MonitorCoordinator::instance().marketSnapshot(instrument.symbol);
        const QVariantMap timeframe_map = snapshot.value(QStringLiteral("timeframes")).toMap();
        int column = 5;
        for (const QString& timeframe : kTimeframes) {
            const QVariantMap tf_row = timeframe_map.value(timeframe).toMap();
            const QString bias = tf_row.value(QStringLiteral("bias")).toString();
            QString text = bias.isEmpty() ? tr("MISSING") : bias.toUpper();
            if (!bias.isEmpty() && tf_row.value(QStringLiteral("stale")).toBool())
                text += tr(" / STALE");
            set_cell(watch_table_, row, column++, text, bias.isEmpty());
        }

        QString last_event = QStringLiteral("-");
        for (const QJsonObject& event : events_) {
            if (event.value(QStringLiteral("instrument")).toString() == instrument.symbol) {
                last_event = QStringLiteral("%1 %2").arg(
                    event.value(QStringLiteral("event_type")).toString(),
                    event.value(QStringLiteral("event_time_utc")).toString());
                break;
            }
        }
        set_cell(watch_table_, row, 10, last_event);
        const QJsonObject qualification = qualification_by_symbol_.value(instrument.symbol);
        set_cell(watch_table_, row, 11,
                 qualification.isEmpty() ? QStringLiteral("-")
                                         : qualification.value(QStringLiteral("state")).toString());
        const QJsonObject job = job_by_qualification_.value(
            qualification.value(QStringLiteral("qualification_id")).toString());
        set_cell(watch_table_, row, 12,
                 job.isEmpty() ? QStringLiteral("-")
                               : job.value(QStringLiteral("state")).toString());
        if (qualification.isEmpty()) {
            set_cell(watch_table_, row, 13, QStringLiteral("-"));
        } else {
            set_cell(watch_table_, row, 13,
                     QStringLiteral("%1 / %2").arg(
                         verdict_label(qualification.value(QStringLiteral("validator_verdict")).toString()),
                         verdict_label(qualification.value(QStringLiteral("mtf_verdict")).toString())));
        }
        if (instrument.symbol == previous)
            watch_table_->selectRow(row);
    }
    if (status_bar_)
        status_bar_->set_text("watch", tr("%1 instruments").arg(instruments_.size()));
}

void MonitorScreen::refresh_events() {
    const auto rows = MonitorEventRepository::instance().recent(200);
    if (rows.is_err())
        return;
    events_.clear();
    for (const auto& event : rows.value())
        events_.append(event.toJson());

    const QString type = event_type_filter_->currentIndex() == 0
                             ? QString()
                             : event_type_filter_->currentText();
    const QString confirmation = event_confirmation_filter_->currentIndex() == 0
                                     ? QString()
                                     : event_confirmation_filter_->currentText();
    QStringList visible;
    for (const QJsonObject& event : events_) {
        if (!type.isEmpty() && event.value(QStringLiteral("event_type")).toString() != type)
            continue;
        if (!confirmation.isEmpty() &&
            confirmation_label(event.value(QStringLiteral("confirmation_status")).toString()) != confirmation)
            continue;
        visible << event.value(QStringLiteral("dedup_key")).toString();
    }
    const QString signature = type + "|" + confirmation + "|" + visible.join(QLatin1Char(';'));
    if (last_signature_.value(QStringLiteral("events")) == signature)
        return;
    last_signature_.insert(QStringLiteral("events"), signature);

    event_table_->setRowCount(0);
    for (const QJsonObject& event : events_) {
        if (!visible.contains(event.value(QStringLiteral("dedup_key")).toString()))
            continue;
        const int row = event_table_->rowCount();
        event_table_->insertRow(row);
        const QString confirmation_status = event.value(QStringLiteral("confirmation_status")).toString();
        const bool provisional = confirmation_status == QStringLiteral("provisional");
        set_cell(event_table_, row, 0, event.value(QStringLiteral("event_time_utc")).toString(), provisional);
        set_cell(event_table_, row, 1, event.value(QStringLiteral("detected_at_utc")).toString(), provisional);
        set_cell(event_table_, row, 2, event.value(QStringLiteral("instrument")).toString(), provisional);
        set_cell(event_table_, row, 3, event.value(QStringLiteral("timeframe")).toString(), provisional);
        set_cell(event_table_, row, 4, event.value(QStringLiteral("event_type")).toString(), provisional);
        set_cell(event_table_, row, 5, event.value(QStringLiteral("direction")).toString(), provisional);
        const QJsonObject zone = event.value(QStringLiteral("zone")).toObject();
        const QJsonValue level = event.value(QStringLiteral("level"));
        const QString place = !zone.isEmpty()
                                  ? QStringLiteral("%1-%2").arg(zone.value(QStringLiteral("low")).toDouble())
                                        .arg(zone.value(QStringLiteral("high")).toDouble())
                                  : (level.isDouble() ? QString::number(level.toDouble())
                                                      : QStringLiteral("-"));
        set_cell(event_table_, row, 6, place, provisional);
        set_cell(event_table_, row, 7, QString::number(event.value(QStringLiteral("priority")).toInt()), provisional);
        set_cell(event_table_, row, 8, confirmation_label(confirmation_status), provisional);
        const QJsonObject quality = event.value(QStringLiteral("data_quality")).toObject();
        set_cell(event_table_, row, 9,
                 quality.value(QStringLiteral("stale")).toBool() ? tr("STALE") : tr("OK"), provisional);
        const QJsonObject qualification = qualification_by_symbol_.value(
            event.value(QStringLiteral("instrument")).toString());
        set_cell(event_table_, row, 10,
                 qualification.isEmpty() ? QStringLiteral("-")
                                         : qualification.value(QStringLiteral("state")).toString(),
                 provisional);
    }
}

void MonitorScreen::refresh_qualifications() {
    const auto rows = MonitorQualificationRepository::instance().recent(100);
    if (rows.is_err())
        return;
    qualifications_ = rows.value();
    qualification_by_symbol_.clear();
    QStringList signature;
    for (const QJsonObject& row : qualifications_) {
        const QString symbol = row.value(QStringLiteral("instrument")).toString();
        if (!qualification_by_symbol_.contains(symbol))
            qualification_by_symbol_.insert(symbol, row);
        signature << row.value(QStringLiteral("qualification_id")).toString()
                  << row.value(QStringLiteral("state")).toString();
    }
    if (last_signature_.value(QStringLiteral("qualifications")) == signature.join(QLatin1Char('|')))
        return;
    last_signature_.insert(QStringLiteral("qualifications"), signature.join(QLatin1Char('|')));

    qualification_table_->setRowCount(0);
    for (const QJsonObject& row : qualifications_) {
        const int index = qualification_table_->rowCount();
        qualification_table_->insertRow(index);
        set_cell(qualification_table_, index, 0,
                 short_id(row.value(QStringLiteral("qualification_id")).toString()));
        set_cell(qualification_table_, index, 1, row.value(QStringLiteral("instrument")).toString());
        set_cell(qualification_table_, index, 2, row.value(QStringLiteral("scenario")).toString());
        set_cell(qualification_table_, index, 3, row.value(QStringLiteral("direction")).toString());
        set_cell(qualification_table_, index, 4, row.value(QStringLiteral("state")).toString());
        set_cell(qualification_table_, index, 5,
                 verdict_label(row.value(QStringLiteral("mtf_verdict")).toString()));
        set_cell(qualification_table_, index, 6,
                 verdict_label(row.value(QStringLiteral("validator_verdict")).toString()));
        set_cell(qualification_table_, index, 7, row.value(QStringLiteral("updated_at")).toString());
    }
}

void MonitorScreen::refresh_research() {
    const auto rows = MonitorQualificationRepository::instance().jobs({}, 100);
    if (rows.is_err())
        return;
    jobs_.clear();
    job_by_qualification_.clear();
    QStringList signature;
    for (const auto& job : rows.value()) {
        signature << job.id << job.state;
        QJsonObject job_row;
        job_row.insert(QStringLiteral("state"), job.state);
        job_row.insert(QStringLiteral("session_id"), job.sessionId);
        job_row.insert(QStringLiteral("profile"), job.profile);
        job_by_qualification_.insert(job.qualificationId, job_row);
    }
    if (last_signature_.value(QStringLiteral("jobs")) == signature.join(QLatin1Char('|')))
        return;
    last_signature_.insert(QStringLiteral("jobs"), signature.join(QLatin1Char('|')));

    QHash<QString, QString> instrument_by_qualification;
    for (const QJsonObject& qualification : qualifications_) {
        instrument_by_qualification.insert(
            qualification.value(QStringLiteral("qualification_id")).toString(),
            qualification.value(QStringLiteral("instrument")).toString());
    }
    research_table_->setRowCount(0);
    for (const auto& job : rows.value()) {
        const int row = research_table_->rowCount();
        research_table_->insertRow(row);
        set_cell(research_table_, row, 0, short_id(job.id));
        set_cell(research_table_, row, 1, instrument_by_qualification.value(job.qualificationId));
        set_cell(research_table_, row, 2, job.profile);
        set_cell(research_table_, row, 3, QString::number(job.agents.size()));
        set_cell(research_table_, row, 4, job.state);
        set_cell(research_table_, row, 5, job.startedAt);
        set_cell(research_table_, row, 6, job.completedAt);
        set_cell(research_table_, row, 7, duration_text(job.startedAt, job.completedAt));
        set_cell(research_table_, row, 8, job.sessionId);
        set_cell(research_table_, row, 9,
                 QStringLiteral("%1 / %2").arg(optional_number(job.promptTokens),
                                              optional_number(job.completionTokens)));
    }
}

void MonitorScreen::refresh_notifications() {
    if (!notification_table_)
        return;
    const QString category = notification_category_filter_->currentIndex() == 0
                                 ? QString()
                                 : notification_category_filter_->currentText();
    const QString status = notification_status_filter_->currentIndex() == 0
                               ? QString()
                               : notification_status_filter_->currentText();
    const auto rows =
        monitor::MonitorNotificationService::instance().recent(100, {}, category, status);
    if (rows.is_err())
        return;
    QStringList signature{category, status};
    for (const auto& row : rows.value())
        signature << row.id << row.status;
    if (last_signature_.value(QStringLiteral("notifications")) ==
        signature.join(QLatin1Char('|')))
        return;
    last_signature_.insert(QStringLiteral("notifications"), signature.join(QLatin1Char('|')));

    notification_table_->setRowCount(0);
    for (const auto& row : rows.value()) {
        const int index = notification_table_->rowCount();
        notification_table_->insertRow(index);
        auto* date = new QTableWidgetItem(row.createdAt);
        date->setData(Qt::UserRole, row.id);
        notification_table_->setItem(index, 0, date);
        set_cell(notification_table_, index, 1, row.symbol);
        set_cell(notification_table_, index, 2, row.category);
        set_cell(notification_table_, index, 3, QString::number(row.priority));
        set_cell(notification_table_, index, 4, row.title);
        set_cell(notification_table_, index, 5, row.status);
        set_cell(notification_table_, index, 6,
                 row.referenceType + QStringLiteral(": ") + row.referenceId);
    }
}

void MonitorScreen::refresh_budget() {
    const QString day = today_utc();
    const auto summary = MonitorQualificationRepository::instance().budget_summary(day);
    if (summary.is_err())
        return;
    const QJsonObject data = summary.value();
    const QString signature = day + "|" +
                              QString::number(data.value(QStringLiteral("total_tokens")).toInt())
                              + "|" + QString::number(data.value(QStringLiteral("by_instrument")).toArray().size())
                              + "|" + QString::number(data.value(QStringLiteral("by_job")).toArray().size());
    if (last_signature_.value(QStringLiteral("budget")) == signature)
        return;
    last_signature_.insert(QStringLiteral("budget"), signature);

    const int total = data.value(QStringLiteral("total_tokens")).toInt();
    budget_total_->setText(tr("Reported tokens today (%1): %2").arg(day).arg(total));
    budget_note_->setText(tr("Only tokens actually reported by the provider are counted. "
                            "Reasoning / visible tokens, provider and model are NOT REPORTED "
                            "by the ledger - no value is invented."));
    if (kpis_ && kpis_->tile("tokens"))
        kpis_->tile("tokens")->set_value(QString::number(total));

    const QJsonArray by_instrument = data.value(QStringLiteral("by_instrument")).toArray();
    budget_instrument_table_->setRowCount(0);
    for (const QJsonValue& value : by_instrument) {
        const QJsonObject row_data = value.toObject();
        const int row = budget_instrument_table_->rowCount();
        budget_instrument_table_->insertRow(row);
        const int prompt = row_data.value(QStringLiteral("prompt_tokens")).toInt();
        const int completion = row_data.value(QStringLiteral("completion_tokens")).toInt();
        set_cell(budget_instrument_table_, row, 0, row_data.value(QStringLiteral("symbol")).toString());
        set_cell(budget_instrument_table_, row, 1, QString::number(prompt));
        set_cell(budget_instrument_table_, row, 2, QString::number(completion));
        set_cell(budget_instrument_table_, row, 3, QString::number(prompt + completion));
    }
    const QJsonArray by_job = data.value(QStringLiteral("by_job")).toArray();
    budget_job_table_->setRowCount(0);
    for (const QJsonValue& value : by_job) {
        const QJsonObject row_data = value.toObject();
        const int row = budget_job_table_->rowCount();
        budget_job_table_->insertRow(row);
        const int prompt = row_data.value(QStringLiteral("prompt_tokens")).toInt();
        const int completion = row_data.value(QStringLiteral("completion_tokens")).toInt();
        set_cell(budget_job_table_, row, 0,
                 short_id(row_data.value(QStringLiteral("job_id")).toString()));
        set_cell(budget_job_table_, row, 1, row_data.value(QStringLiteral("symbol")).toString());
        set_cell(budget_job_table_, row, 2, QString::number(prompt));
        set_cell(budget_job_table_, row, 3, QString::number(completion));
        set_cell(budget_job_table_, row, 4, QString::number(prompt + completion));
    }
}

void MonitorScreen::refresh_summary() {
    if (!kpis_)
        return;
    const MonitorSummary summary = summarize(instruments_, health_);
    int confirmed = 0, provisional = 0, invalidated = 0;
    for (const QJsonObject& event : events_) {
        const QString status = event.value(QStringLiteral("confirmation_status")).toString();
        if (status == QStringLiteral("confirmed"))
            ++confirmed;
        else if (status == QStringLiteral("provisional"))
            ++provisional;
        else if (status == QStringLiteral("invalidated"))
            ++invalidated;
    }
    int validated = 0;
    for (const QJsonObject& row : qualifications_) {
        if (row.value(QStringLiteral("state")).toString() == QStringLiteral("VALIDATED"))
            ++validated;
    }
    int running = 0, pending = 0;
    const auto jobs = MonitorQualificationRepository::instance().jobs({}, 100);
    if (jobs.is_ok()) {
        for (const auto& job : jobs.value()) {
            if (job.state == QStringLiteral("running"))
                ++running;
            else if (job.state == QStringLiteral("pending"))
                ++pending;
        }
    }
    auto set_tile = [this](const char* key, const QString& value) {
        if (auto* tile = kpis_->tile(QString::fromLatin1(key)))
            tile->set_value(value);
    };
    set_tile("instruments",
             QStringLiteral("%1 / %2").arg(summary.instruments).arg(summary.enabled));
    set_tile("connected",
             QStringLiteral("%1 (%2 off)").arg(summary.connected).arg(summary.disconnected));
    set_tile("stale", QString::number(summary.stale + summary.errors));
    set_tile("events",
             QStringLiteral("%1 C / %2 P / %3 I").arg(confirmed).arg(provisional).arg(invalidated));
    set_tile("validated", QString::number(validated));
    set_tile("research", QStringLiteral("%1 run / %2 pend").arg(running).arg(pending));
}

// ---------------------------------------------------------------------------
// Details
// ---------------------------------------------------------------------------

void MonitorScreen::show_instrument(const QString& symbol) {
    const QVariantMap snapshot = monitor::MonitorCoordinator::instance().marketSnapshot(symbol);
    const QJsonObject qualification = qualification_by_symbol_.value(symbol);
    const auto h = [&] {
        for (const auto& health : health_)
            if (health.symbol == symbol)
                return health;
        return monitor::InstrumentHealth{};
    }();

    QString html = QStringLiteral("<h3>%1</h3>").arg(symbol.toHtmlEscaped());
    html += QStringLiteral("<table>");
    html += html_row(tr("Connection"), monitor::instrument_state_name(h.state));
    html += html_row(tr("Detail"), h.detail);
    html += html_row(tr("Last error"), h.lastError.isEmpty() ? tr("none") : h.lastError);
    html += html_row(tr("Fresh"), h.freshTimeframes.join(QStringLiteral(", ")));
    html += html_row(tr("Stale"), h.staleTimeframes.join(QStringLiteral(", ")));
    html += html_row(tr("Missing"), h.missingTimeframes.join(QStringLiteral(", ")));
    html += QStringLiteral("</table>");

    html += QStringLiteral("<h4>%1</h4><table>").arg(tr("Market snapshot"));
    if (snapshot.isEmpty()) {
        html += html_row(tr("Snapshot"), tr("MISSING - not computed by the dashboard"));
    } else {
        html += html_row(tr("MTF verdict"), verdict_label(snapshot.value(QStringLiteral("verdict")).toString()));
        html += html_row(tr("Bias"), snapshot.value(QStringLiteral("bias")).toString());
        html += html_row(tr("Alignment"), QString::number(snapshot.value(QStringLiteral("alignment")).toDouble()));
        const QVariant protected_level = snapshot.value(QStringLiteral("protected_level"));
        html += html_row(tr("Protected level"),
                         protected_level.isValid() && !protected_level.isNull()
                             ? QString::number(protected_level.toDouble())
                             : tr("not available"));
        html += html_row(tr("Missing"), array_text(QJsonValue::fromVariant(snapshot.value(QStringLiteral("missing")))));
        const QVariantMap timeframes = snapshot.value(QStringLiteral("timeframes")).toMap();
        for (const QString& timeframe : kTimeframes) {
            const QVariantMap row = timeframes.value(timeframe).toMap();
            html += html_row(timeframe, row.isEmpty()
                                             ? tr("MISSING")
                                             : QStringLiteral("%1 - %2").arg(
                                                   row.value(QStringLiteral("bias")).toString(),
                                                   row.value(QStringLiteral("last_close_time")).toString()));
        }
    }
    html += QStringLiteral("</table>");

    html += QStringLiteral("<h4>%1</h4><table>").arg(tr("Qualification"));
    if (qualification.isEmpty()) {
        html += html_row(tr("State"), tr("none recorded"));
    } else {
        html += html_row(tr("ID"), qualification.value(QStringLiteral("qualification_id")).toString());
        html += html_row(tr("Scenario"), qualification.value(QStringLiteral("scenario")).toString());
        html += html_row(tr("Direction"), qualification.value(QStringLiteral("direction")).toString());
        html += html_row(tr("State"), qualification.value(QStringLiteral("state")).toString());
        html += html_row(tr("MTF"), verdict_label(qualification.value(QStringLiteral("mtf_verdict")).toString()));
        html += html_row(tr("Validator"), verdict_label(qualification.value(QStringLiteral("validator_verdict")).toString()));
        html += html_row(tr("Blockers"), array_text(qualification.value(QStringLiteral("blockers"))));
        html += html_row(tr("Awaiting"), array_text(qualification.value(QStringLiteral("awaiting"))));
        html += html_row(tr("Next expected"), array_text(qualification.value(QStringLiteral("next_expected"))));
        html += html_row(tr("Agent profile"), qualification.value(QStringLiteral("profile")).toString());
    }
    html += QStringLiteral("</table>");
    detail_view_->setHtml(html);
}

void MonitorScreen::show_qualification(const QString& id) {
    QString full_id;
    for (const QJsonObject& row : qualifications_) {
        if (short_id(row.value(QStringLiteral("qualification_id")).toString()) == id) {
            full_id = row.value(QStringLiteral("qualification_id")).toString();
            break;
        }
    }
    if (full_id.isEmpty())
        return;
    const auto row = MonitorQualificationRepository::instance().get(full_id);
    const auto history = MonitorQualificationRepository::instance().history_count(full_id);
    if (row.is_err()) {
        qualification_detail_->setPlainText(QString::fromStdString(row.error()));
        return;
    }
    QString text = QString::fromUtf8(QJsonDocument(row.value()).toJson(QJsonDocument::Indented));
    text += QStringLiteral("\n%1: %2\n").arg(tr("state transitions"),
                                            history.is_ok() ? QString::number(history.value())
                                                           : tr("unknown"));
    text += QStringLiteral("\naucun avantage statistique démontré (validation PRE-FNCPT-001 : NO_EDGE).");
    qualification_detail_->setPlainText(text);
}

void MonitorScreen::open_research_session(const QString& session_id) {
    if (session_id.isEmpty())
        return;
    EventBus::instance().publish(
        QStringLiteral("nav.switch_screen"),
        QVariantMap{{QStringLiteral("screen_id"), QStringLiteral("ai_research")},
                    {QStringLiteral("section"), QStringLiteral("session")},
                    {QStringLiteral("focus"), session_id},
                    {QStringLiteral("exclusive"), true}});
}

} // namespace fincept::screens
