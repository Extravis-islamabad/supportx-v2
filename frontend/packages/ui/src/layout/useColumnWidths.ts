import { useState, type HTMLAttributes } from 'react';

import { useListSetting, useSaveListSetting, type ListKind } from '@supportx/api-client';

import { fitColumns } from './fitColumns';

/** What `fit` leaves free of the pane: the table's own borders and the rounding of widths. */
const FIT_SLACK = 8;
import { ResizableHeader, type ResizableHeaderProps } from './ResizableHeader';

/**
 * Resizable columns for a list that has no column chooser (D-147 template C; Haider,
 * 2026-11-10): each person's widths are kept per view, and the same save chain as the incidents
 * list's column moves keeps quick changes from meeting a false conflict.
 *
 * `kind` picks the store: a work-item type's own `/list-settings` (`incidents`, `problems` ...),
 * or the shared list-settings store (`assets`, `asset_consumables`; WP-049b s4a), whose saves
 * keep the view's favourite star as it is.
 *
 * `keys` are the list's columns in order. A column nobody resized keeps its automatic width.
 */
export function useColumnWidths({
  kind,
  viewKey,
  keys,
  minWidths = {},
  defaults = {},
  label,
  enabled = true,
  fit,
}: {
  kind: ListKind;
  viewKey: string;
  keys: readonly string[];
  /** Columns that must never get narrower, e.g. `{ subject: 180 }`. */
  minWidths?: Readonly<Record<string, number>>;
  /** Columns with a width of their own (others size automatically). */
  defaults?: Readonly<Record<string, number>>;
  /** Off until the view is known: plain headers, nothing read or saved (lane A's #336 review). */
  enabled?: boolean;
  /** The separator's name for one column, e.g. "Width of Subject: use the arrow keys". */
  label: (key: string) => string;
  /**
   * Fit the pane (QA 12-14 R5-UX-18): each column's minimum (its common values whole) and its
   * share of the room left over; `pane` is the box's width (null until measured) and `extra`
   * what other columns take (the selection boxes). A width someone dragged is kept.
   */
  fit?: {
    pane: number | null;
    mins: Readonly<Record<string, number>>;
    grow?: Readonly<Record<string, number>>;
    extra?: number;
  };
}) {
  const setting = useListSetting(viewKey, enabled, kind);
  const save = useSaveListSetting(kind);
  const [dragged, setDragged] = useState<{ key: string; width: number } | null>(null);
  const saved = new Map((setting.data?.columns ?? []).map((c) => [c.key, c.width ?? null]));
  const fitted =
    fit === undefined
      ? null
      : fitColumns(
          keys.map((key) => ({
            key,
            min: fit.mins[key] ?? defaults[key] ?? 120,
            grow: fit.grow?.[key] ?? 0,
            fixed: saved.get(key) ?? undefined,
          })),
          // A little slack for the table's borders and rounding (lane C's #956 review: the
          // columns summed to the pane, yet it scrolled 4 px).
          fit.pane === null ? null : fit.pane - FIT_SLACK,
          fit.extra ?? 0,
        );
  const savedWidth = (key: string) => saved.get(key) ?? fitted?.widths[key] ?? defaults[key];
  const store = (widths: Map<string, number | null>) => {
    save.mutate({
      viewKey,
      setting: {
        columns: keys.map((key) => ({ key, width: widths.get(key) ?? null })),
        sort: setting.data?.sort ?? null,
        page_size: setting.data?.page_size ?? 50,
      },
    });
  };
  return {
    /** The width to draw the column at: a drag, else the saved one, else its own or automatic. */
    width: (key: string): number | undefined =>
      dragged?.key === key ? dragged.width : savedWidth(key),
    /** For the column's `onHeaderCell`. */
    header: (key: string): HTMLAttributes<HTMLElement> =>
      !enabled
        ? {}
        : ({
            width: savedWidth(key),
            defaultWidth: defaults[key],
            minWidth: minWidths[key],
            resizeLabel: label(key),
            onPreview: (next: number | null) => {
              setDragged(next === null ? null : { key, width: next });
            },
            onResize: (next: number) => {
              store(new Map([...saved, [key, next]]));
            },
            onReset: () => {
              store(new Map([...saved, [key, null]]));
            },
            // Ant Design types onHeaderCell's result as plain cell attributes; these reach the
            // ResizableHeader cell given in `components`.
          } satisfies ResizableHeaderProps as HTMLAttributes<HTMLElement>),
    /** Any width someone set: "Reset widths" is offered only then. */
    changed: [...saved.values()].some((w) => w !== null),
    /** With `fit`: the table's width (for `scroll.x`) and whether it must scroll at all. */
    fitted,
    /** Every column back to its automatic width. */
    reset: () => {
      store(new Map());
    },
    /** For the table's `components`. */
    components: { header: { cell: ResizableHeader } },
  };
}
