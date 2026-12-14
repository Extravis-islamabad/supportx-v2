import { useCallback, useMemo, useState, type ReactNode } from 'react';

import { FreshnessContext, type AsOf } from './freshness';

/** The dashboard's side of `freshness`: it collects each widget's time and passes the latest. */
export function DashboardFreshness({ children }: { children: (latest: AsOf | null) => ReactNode }) {
  const [times, setTimes] = useState<Readonly<Record<string, AsOf>>>({});
  const report = useCallback((id: string, asOf: AsOf | null) => {
    setTimes((now) => {
      if (asOf === null) {
        if (!(id in now)) return now;
        return Object.fromEntries(Object.entries(now).filter(([key]) => key !== id));
      }
      const before = now[id];
      return before?.at === asOf.at && before.zone === asOf.zone ? now : { ...now, [id]: asOf };
    });
  }, []);
  const latest = useMemo(() => {
    const all = Object.values(times);
    return all.length === 0
      ? null
      : all.reduce((a, b) => (Date.parse(b.at) > Date.parse(a.at) ? b : a));
  }, [times]);
  const value = useMemo(() => ({ latest, report }), [latest, report]);
  return <FreshnessContext.Provider value={value}>{children(latest)}</FreshnessContext.Provider>;
}
