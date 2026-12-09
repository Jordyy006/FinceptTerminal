#pragma once
// MonitorScreen - P4.4 autonomous monitoring dashboard.
//
// Observes and commands the existing services; it owns NO business loop:
//   MonitorCoordinator          service state, watchlist, MT5 catalog, health
//   MonitorQualificationService qualifications, research jobs, budget
//   repositories                events / qualifications / jobs / ledger
//   SettingsRepository          research policy
// Closing the screen never stops the monitoring services.

#include "monitor/MonitorTypes.h"
#include "screens/monitor/MonitorViewData.h"

#include <QHash>
#include <QJsonObject>
#include <QVector>
#include <QWidget>

class QCheckBox;
class QComboBox;
class QLabel;
class QLineEdit;
class QPushButton;
class QSpinBox;
class QTableWidget;
class QTabWidget;
class QTextBrowser;
class QTimer;

namespace fincept::ui {
class KpiStrip;
class ScreenCommandBar;
class ScreenStatusBar;
} // namespace fincept::ui

namespace fincept::screens {

class MonitorScreen : public QWidget {
    Q_OBJECT
  public:
    explicit MonitorScreen(QWidget* parent = nullptr);

  private:
    void build_ui();
    void connect_services();
    void load_settings();
    void apply_service_state();
    void refresh_all();

    void refresh_watchlist();
    void refresh_events();
    void refresh_qualifications();
    void refresh_research();
    void refresh_notifications();
    void refresh_budget();
    void refresh_summary();

    void show_instrument(const QString& symbol);
    void show_qualification(const QString& id);
    void open_research_session(const QString& session_id);
    void save_policy();
    void set_auto_research(bool enabled);
    void populate_catalog();
    QString selected_symbol() const;
    void set_notice(const QString& text, bool error = false);

    QVector<fincept::monitor::MonitorInstrument> instruments_;
    QVector<fincept::monitor::InstrumentHealth> health_;
    QVector<QJsonObject> events_;
    QVector<QJsonObject> qualifications_;
    QVector<QJsonObject> jobs_;
    QHash<QString, QJsonObject> qualification_by_symbol_;
    QHash<QString, QJsonObject> job_by_qualification_;
    QHash<QString, QString> last_signature_;
    QTimer* refresh_timer_ = nullptr;

    ui::ScreenCommandBar* command_bar_ = nullptr;
    ui::ScreenStatusBar* status_bar_ = nullptr;
    ui::KpiStrip* kpis_ = nullptr;
    QLineEdit* search_ = nullptr;
    QComboBox* category_filter_ = nullptr;
    QComboBox* state_filter_ = nullptr;
    QComboBox* add_symbol_ = nullptr;
    QPushButton* add_button_ = nullptr;
    QPushButton* remove_button_ = nullptr;
    QPushButton* enable_button_ = nullptr;
    QPushButton* disable_button_ = nullptr;
    QTableWidget* watch_table_ = nullptr;
    QTabWidget* tabs_ = nullptr;
    QTextBrowser* detail_view_ = nullptr;
    QComboBox* event_type_filter_ = nullptr;
    QComboBox* event_confirmation_filter_ = nullptr;
    QTableWidget* event_table_ = nullptr;
    QTableWidget* qualification_table_ = nullptr;
    QTextBrowser* qualification_detail_ = nullptr;
    QTableWidget* research_table_ = nullptr;
    QComboBox* notification_category_filter_ = nullptr;
    QComboBox* notification_status_filter_ = nullptr;
    QTableWidget* notification_table_ = nullptr;
    QTextBrowser* notification_detail_ = nullptr;
    QLabel* budget_total_ = nullptr;
    QLabel* budget_note_ = nullptr;
    QTableWidget* budget_instrument_table_ = nullptr;
    QTableWidget* budget_job_table_ = nullptr;
    QCheckBox* auto_research_ = nullptr;
    QHash<QString, QSpinBox*> policy_spins_;
};

} // namespace fincept::screens
