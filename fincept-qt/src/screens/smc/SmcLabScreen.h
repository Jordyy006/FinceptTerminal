#pragma once
// SmcLabScreen - SMC Intelligence Lab.
//
// Reads the read-only MT5 producer topics:
//   smc:candle:<SYMBOL>:<TF>    raw normalized candles
//   smc:analysis:<SYMBOL>:<TF>  structure / order blocks / FVGs / liquidity
//   smc:mtf:<SYMBOL>            multi-timeframe confluence verdict
//
// Tabs:
//   Chart       native CandleChart + SMC overlay with one toggle per layer
//   Replay      candle-by-candle playback; every SMC/risk computation is done
//               by analyst.py on the VISIBLE candles only (no look-ahead)
//   Performance journal performance from analyst.py (durable SQLite journal)
//   Scanner     multi-symbol SMC scan via mt5_scanner.py, optional ntfy push
//
// The screen never computes SMC, risk or performance itself: it renders JSON
// produced by the Python engines (DataHub for market data, PythonRunner for
// the rest).

#include "ui/charts/CandleChart.h"

#include <QJsonArray>
#include <QVariant>
#include <QWidget>

#include <functional>

class QCheckBox;
class QComboBox;
class QDoubleSpinBox;
class QLabel;
class QLineEdit;
class QPushButton;
class QSlider;
class QTabWidget;
class QTableWidget;
class QTimer;

namespace fincept::screens {

class SmcLabScreen : public QWidget {
    Q_OBJECT
  public:
    explicit SmcLabScreen(QWidget* parent = nullptr);

  private slots:
    void request_data();
    void refresh();

  private:
    // ---- construction ----
    void build_ui();
    QWidget* build_chart_tab();
    QWidget* build_replay_tab();
    QWidget* build_performance_tab();
    QWidget* build_scanner_tab();
    void subscribe_topics();
    void refresh_symbol_catalog();

    // ---- chart ----
    void fill_structure(const QVariantMap& analysis);
    void fill_zones(const QVariantMap& analysis);
    void apply_chart_data();
    void rebuild_overlay();
    void paint_overlay(fincept::ui::CandleChart* chart, const QVariantMap& analysis,
                       const QVector<fincept::ui::CandleChart::Bar>& bars);
    void paint_overlay_items(fincept::ui::CandleChart* chart, const QVariantList& items,
                             const QVector<fincept::ui::CandleChart::Bar>& bars, bool provisional);
    void draw_replay_trades();
    double bar_time(int index) const;

    // ---- replay ----
    void set_replay_cursor(int cursor);
    void update_replay_chart();
    void replay_trade(const QString& side);
    void close_replay_trade();
    void analyze_replay_cursor();
    void render_replay(const QJsonObject& snapshot);

    // ---- performance / scanner ----
    void load_performance();
    void import_mt5_history();
    void run_scanner();

    // ---- helpers ----
    void call_python(const QString& script, const QStringList& args, const QByteArray& stdin_data,
                     std::function<void(const QJsonObject&)> on_json);
    QString journal_path() const;
    void set_status(const QString& text);

    // ---- market data ----
    QVector<QVariantMap> candles_;
    QVector<fincept::ui::CandleChart::Bar> bars_;
    QVector<QVariantMap> closed_candles_;
    QVector<fincept::ui::CandleChart::Bar> closed_bars_;

    // ---- replay state ----
    QJsonArray replay_actions_;
    QJsonArray replay_trade_rows_;
    int replay_cursor_ = 0;
    bool replay_mode_ = false;

    // ---- chart tab ----
    QComboBox* symbol_box_ = nullptr;
    QComboBox* timeframe_box_ = nullptr;
    QLabel* verdict_label_ = nullptr;
    QLabel* bias_label_ = nullptr;
    QLabel* status_label_ = nullptr;
    QTableWidget* structure_table_ = nullptr;
    QTableWidget* zones_table_ = nullptr;
    QTimer* timer_ = nullptr;
    fincept::ui::CandleChart* chart_ = nullptr;
    QCheckBox* cb_structure_ = nullptr;
    QCheckBox* cb_ob_ = nullptr;
    QCheckBox* cb_fvg_ = nullptr;
    QCheckBox* cb_liquidity_ = nullptr;
    QCheckBox* cb_pd_ = nullptr;
    QCheckBox* cb_displacement_ = nullptr;
    QCheckBox* cb_forming_ = nullptr;
    QCheckBox* cb_provisional_ = nullptr;
    QTableWidget* mtf_table_ = nullptr;
    QLabel* context_label_ = nullptr;
    QLabel* intermediate_label_ = nullptr;
    QLabel* setup_label_ = nullptr;
    QLabel* execution_label_ = nullptr;

    // ---- replay tab ----
    QTabWidget* tabs_ = nullptr;
    fincept::ui::CandleChart* replay_chart_ = nullptr;
    QSlider* replay_slider_ = nullptr;
    QComboBox* replay_speed_ = nullptr;
    QPushButton* replay_play_ = nullptr;
    QTimer* replay_timer_ = nullptr;
    QLabel* replay_state_ = nullptr;
    QDoubleSpinBox* replay_stop_ = nullptr;
    QTableWidget* replay_trades_ = nullptr;

    // ---- performance tab ----
    QLabel* perf_summary_ = nullptr;
    QTableWidget* perf_table_ = nullptr;

    // ---- scanner tab ----
    QLineEdit* scan_symbols_ = nullptr;
    QString scan_auto_symbols_; // last auto-filled scan text; user edits win
    QComboBox* scan_timeframes_ = nullptr;
    QCheckBox* scan_sweep_ = nullptr;
    QCheckBox* scan_fvg_ = nullptr;
    QCheckBox* scan_ob_ = nullptr;
    QCheckBox* scan_displacement_ = nullptr;
    QCheckBox* scan_structure_ = nullptr;
    QDoubleSpinBox* scan_min_score_ = nullptr;
    QLineEdit* scan_notify_ = nullptr;
    QLabel* scan_status_ = nullptr;
    QTableWidget* scan_table_ = nullptr;
};

} // namespace fincept::screens
