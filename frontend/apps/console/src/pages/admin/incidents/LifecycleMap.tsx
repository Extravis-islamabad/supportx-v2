import { theme } from 'antd';
import { useMemo } from 'react';

import type { LifecycleMove } from '@supportx/api-client';
import {
  Background,
  Controls,
  MarkerType,
  ReactFlow,
  layoutMap,
  mirrored,
  type Edge,
  type Node,
} from '@supportx/flow';
import { useAppearance, useLabel } from '@supportx/ui';

const FIT = { padding: 0.2, maxZoom: 1, minZoom: 0.4 } as const;

export interface MapStatus {
  code: string;
  colour: string;
  /** Turned off: drawn (dimmed) only when a move still uses it (lane C, #829). */
  disabled: boolean;
}

/**
 * REQ-WF-007: the life cycle as a diagram beside its table of moves (WP-048a S4). It draws the
 * moves it is given, the same ones the table shows, so a move added or changed in the table (or
 * in another window, through the live query) shows here at once. Read only: the table is where
 * moves are edited, and the keyboard and screen-reader path (editing on the diagram is post-R1).
 */
export function LifecycleMap({
  moves,
  statuses,
  statusName,
  problemStatuses,
}: {
  moves: readonly LifecycleMove[];
  /** The type's statuses a person can set, in order: the first enabled one is where a record
   *  starts (record creation's rule). */
  statuses: readonly MapStatus[];
  statusName: (code: string) => string;
  /** Statuses a problem names: outlined, so the diagram points at what to fix (REQ-WF-006 AC3). */
  problemStatuses: ReadonlySet<string>;
}) {
  const t = useLabel();
  const { token } = theme.useToken();
  const { direction, mode } = useAppearance();
  const rtl = direction === 'rtl';

  const { nodes, edges } = useMemo(() => {
    const known = new Map(statuses.map((s) => [s.code, s]));
    const drawn = moves.filter(
      (m) => known.has(m.from_status) && typeof m.to_status === 'string' && known.has(m.to_status),
    );
    const base = statuses.find((s) => !s.disabled)?.code;
    if (base === undefined) return { nodes: [], edges: [] };
    const keys = statuses
      .map((s) => s.code)
      .filter(
        (code) =>
          code === base || drawn.some((m) => m.from_status === code || m.to_status === code),
      );
    const positions = mirrored(
      layoutMap({
        base,
        keys,
        links: drawn.map((m) => ({ from: m.from_status, to: m.to_status ?? m.from_status })),
        layout: 'hierarchical',
      }),
      rtl,
    );
    const nodes: Node[] = keys.map((code) => {
      const flagged = problemStatuses.has(code);
      const off = known.get(code)?.disabled === true;
      return {
        id: code,
        position: positions.get(code) ?? { x: 0, y: 0 },
        data: { label: statusName(code) },
        draggable: false,
        connectable: false,
        selectable: false,
        ariaLabel: statusName(code),
        style: {
          borderColor: flagged ? token.colorError : (known.get(code)?.colour ?? token.colorBorder),
          borderWidth: flagged ? 2 : 1,
          borderStyle: off ? 'dashed' : 'solid',
          background: off ? token.colorBgContainerDisabled : token.colorBgContainer,
          color: off ? token.colorTextDisabled : token.colorText,
        },
        // DOM hooks for the tests; never shown.
        className:
          [flagged ? 'lifecycle-map-problem' : '', off ? 'lifecycle-map-off' : '']
            .join(' ')
            .trim() || undefined,
      };
    });
    const edges: Edge[] = drawn.map((m) => ({
      id: `${m.from_status}:${m.action}`,
      source: m.from_status,
      target: m.to_status ?? m.from_status,
      label: t(`work_item_action.${m.action}`),
      markerEnd: { type: MarkerType.ArrowClosed },
      focusable: false,
      selectable: false,
    }));
    return { nodes, edges };
  }, [moves, statuses, statusName, problemStatuses, rtl, t, token]);

  return (
    <div
      style={{
        height: 420,
        border: `1px solid ${token.colorBorderSecondary}`,
        borderRadius: token.borderRadius,
        background: token.colorBgContainer,
      }}
      data-testid="lifecycle-map"
      data-moves={edges.length}
    >
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        edgesFocusable={false}
        disableKeyboardA11y
        deleteKeyCode={null}
        fitView
        fitViewOptions={FIT}
        minZoom={0.2}
        colorMode={mode === 'dark' ? 'dark' : 'light'}
        proOptions={{ hideAttribution: true }}
        aria-label={t('settings.lifecycle.map')}
        ariaLabelConfig={{
          'node.a11yDescription.default': t('settings.lifecycle.map_help'),
          'node.a11yDescription.keyboardDisabled': t('settings.lifecycle.map_help'),
          'edge.a11yDescription.default': t('settings.lifecycle.map_help'),
          'controls.ariaLabel': t('settings.lifecycle.map_controls'),
          'controls.zoomIn.ariaLabel': t('cmdb.map.zoom_in'),
          'controls.zoomOut.ariaLabel': t('cmdb.map.zoom_out'),
          'controls.fitView.ariaLabel': t('cmdb.map.fit'),
          'controls.interactive.ariaLabel': t('cmdb.map.lock'),
          'minimap.ariaLabel': t('settings.lifecycle.map'),
          'handle.ariaLabel': t('settings.lifecycle.map'),
        }}
      >
        <Background gap={20} />
        <Controls position={rtl ? 'bottom-right' : 'bottom-left'} showInteractive={false} />
      </ReactFlow>
      {/* The diagram's content for screen readers is the table beside it (REQ-WF-007 AC2). */}
    </div>
  );
}
