import { createContext, useContext, useEffect } from 'react';

/**
 * How fresh a dashboard's figures are, said once for the dashboard (QA 12-14 R5-UX-1: "Data as
 * of 19:14" repeated on every tile). Each widget reports the time its figures are from; the
 * dashboard shows the latest, and a widget still shows its own when it is behind by more than
 * `BEHIND_MS` (REQ-RPT-008 AC1: the time is always visible for the figures it belongs to).
 */
const BEHIND_MS = 2 * 60 * 1000;

/** When a widget's figures are from, and in which time zone the server counted them. */
export interface AsOf {
  at: string;
  zone: string;
}

export interface Freshness {
  latest: AsOf | null;
  report: (id: string, asOf: AsOf | null) => void;
}

export const FreshnessContext = createContext<Freshness | null>(null);

/**
 * A widget's part: it reports its time, and is told whether to show it itself. Outside a
 * dashboard (a report page, the widget library) it always shows its own.
 */
export function useWidgetFreshness(
  id: string,
  at: string | null,
  zone: string | null,
): { onDashboard: boolean; showOwn: boolean } {
  const context = useContext(FreshnessContext);
  const report = context?.report;
  useEffect(() => {
    if (report === undefined) return undefined;
    report(id, at === null || zone === null ? null : { at, zone });
    return () => {
      report(id, null);
    };
  }, [report, id, at, zone]);
  if (context === null) return { onDashboard: false, showOwn: true };
  const latest = context.latest;
  const behind =
    at !== null && latest !== null && Date.parse(latest.at) - Date.parse(at) > BEHIND_MS;
  return { onDashboard: true, showOwn: behind };
}
