import { useQueryClient } from '@tanstack/react-query';
import type { ReactNode } from 'react';

import {
  isApiError,
  queryKeys,
  useSavedReport,
  type BuiltinReport,
  type DashboardFilters,
  type DashboardWidget,
  type ReportField,
} from '@supportx/api-client';
import { refreshQueries, usePersonalChannel, useTenantChannel } from '@supportx/realtime';

import type { Drill } from '../reports/DrillDrawer';
import { Widget } from './Widget';
import { widgetDefinition, widgetNotes } from './widgetDefinition';

export interface SavedReportWidgetProps {
  widget: DashboardWidget;
  reportId: string;
  userId: string;
  filters: DashboardFilters;
  builtin: BuiltinReport[] | undefined;
  fields: ReportField[] | undefined;
  onDrill: (drill: Drill) => void;
  toolbar?: ReactNode;
  dragHandle?: boolean;
}

/**
 * A widget showing a saved report (REQ-RPT-040, DSH-010): it reads the report as this viewer may
 * see it, so an edit to the report shows here too. Once the report is deleted it says so; a
 * report that was never theirs to see stays "not available" (the server tells the two apart).
 */
export function SavedReportWidget({
  widget,
  reportId,
  userId,
  filters,
  builtin,
  fields,
  onDrill,
  toolbar,
  dragHandle = false,
}: SavedReportWidgetProps) {
  const queryClient = useQueryClient();
  const saved = useSavedReport(reportId);
  // Saved, changed, shared or deleted: read it again (a private report's change comes to its
  // owner only, a shared one's to everyone).
  const refresh = (message: { type: string }) => {
    if (message.type === 'reports.changed') {
      // Coalesced: every saved-report widget hears every report change (lane C's review).
      refreshQueries(queryClient, queryKeys.reports.detail(reportId));
    }
  };
  const covers = { covers: [queryKeys.reports.detail(reportId)] };
  useTenantChannel(refresh, covers);
  usePersonalChannel(refresh, covers);

  // A refetch that finds it deleted keeps the old data beside the error: the error wins.
  const deleted = isApiError(saved.error) && saved.error.code === 'report_deleted';
  const definition =
    saved.data && !deleted
      ? widgetDefinition(widget, {
          userId,
          filters,
          builtin,
          saved: saved.data.definition,
          fields,
        })
      : null;
  const notes = widgetNotes(definition, filters, fields);
  return (
    <Widget
      widget={widget}
      definition={definition}
      loading={saved.isPending}
      deleted={deleted}
      now={notes.now}
      unfiltered={notes.unfiltered}
      filtered={notes.filtered}
      onDrill={onDrill}
      toolbar={toolbar}
      dragHandle={dragHandle}
    />
  );
}
