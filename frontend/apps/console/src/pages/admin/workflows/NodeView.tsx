import { Flex, Typography, theme } from 'antd';
import { memo, useEffect, useRef } from 'react';

import {
  Handle,
  INPUT,
  Position,
  useUpdateNodeInternals,
  type NodeProps,
  type WorkflowNode,
} from '@supportx/flow';
import { useAppearance, useLabel } from '@supportx/ui';

import { CATEGORY_OF, portName } from './nodes';

/**
 * One node on the canvas (REQ-WF-028): its name in words (never its id), and its handles always
 * visible. Each output is its own labelled handle at the bottom, so a link always says which
 * way it leaves ("Approved", "Timed out"); the input sits at the top. A node with a problem
 * has a red border and says so in words for screen readers.
 */
export const NodeView = memo(function NodeView({ id, data, selected }: NodeProps<WorkflowNode>) {
  const t = useLabel();
  const { token } = theme.useToken();
  const rtl = useAppearance().direction === 'rtl';
  const flagged = data.problems !== undefined && data.problems > 0;
  const current = data.state === 'current';
  const passed = data.state === 'passed';
  // A step's outputs can arrive after it is drawn (Start, before the step types load): React
  // Flow then measures its handles again, or its links have nothing to leave from and dragging
  // from the new handle does nothing (QA P4-09).
  // Only on a change: React Flow measures a node itself when it is first drawn.
  const remeasure = useUpdateNodeInternals();
  const ports = data.ports.join('|');
  const drawnWith = useRef(ports);
  useEffect(() => {
    if (drawnWith.current === ports) return;
    drawnWith.current = ports;
    remeasure(id);
  }, [id, ports, remeasure]);
  const border = flagged
    ? token.colorError
    : current
      ? token.colorPrimary
      : selected
        ? token.colorPrimaryBorder
        : token.colorBorder;
  const category = CATEGORY_OF[data.nodeType];
  return (
    <div
      data-testid={`node-${id}`}
      data-state={data.state}
      style={{
        // Wide enough for each output's name side by side (three on a wait: the 390 shot).
        minWidth: Math.max(180, data.ports.length * 100),
        maxWidth: Math.max(240, data.ports.length * 110),
        background: passed ? token.colorSuccessBg : token.colorBgContainer,
        border: `${String(current || selected || flagged ? 2 : 1)}px solid ${border}`,
        borderRadius: token.borderRadiusLG,
        // Room at the foot for the outputs' names above their handles (QA V-02).
        padding: data.ports.length > 1 ? '8px 12px 28px' : '8px 12px 20px',
        boxShadow: selected ? token.boxShadowSecondary : undefined,
      }}
    >
      {/* Handles are for the pointer; keyboard and screen readers link through the outline
          (REQ-WF-028), so they carry no label of their own (axe: aria-prohibited-attr). */}
      {data.nodeType !== 'start' && (
        <Handle
          type="target"
          id={INPUT}
          position={Position.Top}
          // Always visible, large enough to hit (REQ-WF-028: no hover-only dots).
          style={{ width: 12, height: 12, background: token.colorTextSecondary }}
        />
      )}
      <Flex vertical gap={2}>
        {category !== undefined && (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {t(`workflow_node_category.${category}`)}
          </Typography.Text>
        )}
        {/* Its name in words, numbered when its type repeats; never its internal id (QA F-07). */}
        <Typography.Text strong>
          {data.n === undefined
            ? t(`workflow_node_type.${data.nodeType}`)
            : t('workflows.step_numbered', {
                type: t(`workflow_node_type.${data.nodeType}`),
                n: data.n,
              })}
        </Typography.Text>
        {flagged && (
          <Typography.Text type="danger" style={{ fontSize: 12 }}>
            {t('workflows.designer.node_problems', { count: data.problems ?? 0 })}
          </Typography.Text>
        )}
      </Flex>
      {data.ports.map((port, i) => (
        <Handle
          key={port}
          type="source"
          id={port}
          position={Position.Bottom}
          style={{
            // In RTL the outputs read right to left too, as the mirrored diagram does.
            left: `${String(((rtl ? data.ports.length - i : i + 1) / (data.ports.length + 1)) * 100)}%`,
            width: 12,
            height: 12,
            background: token.colorPrimary,
          }}
        >
          <span
            style={{
              // Inside the step, just above its output: below it, the name sat on the links
              // leaving it and ran into the next step's (QA V-02). Centred physically, as the
              // handle is placed by left in both directions.
              position: 'absolute',
              bottom: 14,
              left: '50%',
              transform: 'translateX(-50%)',
              maxWidth: 96,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              fontSize: 11,
              whiteSpace: 'nowrap',
              color: token.colorTextSecondary,
              pointerEvents: 'none',
            }}
          >
            {data.ports.length > 1 ? portName(t, data.nodeType, port) : ''}
          </span>
        </Handle>
      ))}
    </div>
  );
});
