#pragma once
// MonitorViewData - pure presentation helpers for the P4.4 dashboard.
// No service, no database, no SMC: testable in --selftest-monitor-view.

#include "monitor/MonitorTypes.h"

#include <QString>
#include <QVector>

namespace fincept::screens {

struct MonitorSummary {
    int instruments = 0;
    int enabled = 0;
    int connected = 0;
    int disconnected = 0;
    int stale = 0;
    int errors = 0;
};

MonitorSummary summarize(const QVector<fincept::monitor::MonitorInstrument>& instruments,
                         const QVector<fincept::monitor::InstrumentHealth>& health);

/// Explicit label for a verdict - never maps an unknown value to neutral.
QString verdict_label(const QString& verdict);
QString confirmation_label(const QString& status);
QString state_label(const QString& state);
/// "NOT REPORTED" for a value the provider never sent (negative sentinel).
QString optional_number(int value);
/// "Xm Ys", or empty when the dates are invalid / missing (never a guess).
QString duration_text(const QString& start_iso, const QString& end_iso);

int run_monitor_view_selftest();

} // namespace fincept::screens
