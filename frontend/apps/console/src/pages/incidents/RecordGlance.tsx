import {
  CheckCircleOutlined,
  ClockCircleOutlined,
  CloseCircleOutlined,
  StopOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import { Button, Flex, Tooltip } from 'antd';
import { useEffect, useState, type ReactNode } from 'react';

import {
  PersonValue,
  PropertyRow,
  ToneTag,
  useLabel,
  type RecordAction,
  type Tone,
} from '@supportx/ui';

import { slaLook } from './slaLook';

/** Now, ticking every `everyMs` (the countdown moves on its own, REQ-SLA-038). */
function useNow(everyMs: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => {
      setNow(Date.now());
    }, everyMs);
    return () => {
      window.clearInterval(timer);
    };
  }, [everyMs]);
  return now;
}

// For screen readers only: the state is shown by the colour, the icon and the words.
const HIDDEN = {
  position: 'absolute',
  width: 1,
  height: 1,
  overflow: 'hidden',
  clip: 'rect(0 0 0 0)',
  whiteSpace: 'nowrap',
} as const;

/**
 * One SLA target as a countdown badge (QA 12-12 panel pattern): blue while running, amber past its
 * warning point, red once overdue, grey while paused, green when met on time. It ticks on its own;
 * the due moment is on hover. For screen readers it is a timer not read every minute; a change of
 * state is said politely.
 */
export function SlaBadge({
  dueAt,
  state,
  metAt,
  breached,
  format,
  testId,
}: {
  dueAt: string | null;
  state: string | null | undefined;
  metAt: string | null;
  breached: boolean;
  format: (iso: string | null) => string;
  testId?: string;
}) {
  const t = useLabel();
  const now = useNow(30_000);
  const look = slaLook(t, { dueAt, state, metAt, breached }, now);
  const stateWords = state ? t(`sla_target_state.${state}`) : null;
  return (
    <Tooltip title={dueAt === null ? undefined : format(dueAt)}>
      <span data-testid={testId} data-state={look.key} style={{ display: 'inline-flex' }}>
        <ToneTag tone={look.tone} icon={look.icon}>
          {look.counting ? (
            <span role="timer" aria-live="off">
              {look.text}
            </span>
          ) : (
            look.text
          )}
          {stateWords !== null && (
            <span style={HIDDEN} aria-live="polite">
              {stateWords}
            </span>
          )}
        </ToneTag>
      </span>
    </Tooltip>
  );
}

const APPROVAL_LOOKS: Record<string, { tone: Tone; icon: ReactNode }> = {
  pending: { tone: 'warning', icon: <ClockCircleOutlined /> },
  awaiting_answers: { tone: 'warning', icon: <ClockCircleOutlined /> },
  approved: { tone: 'success', icon: <CheckCircleOutlined /> },
  rejected: { tone: 'error', icon: <CloseCircleOutlined /> },
  withdrawn: { tone: 'default', icon: <StopOutlined /> },
};

/** An approval's state as a tag with its icon (QA 12-12 panel pattern). */
export function ApprovalTag({ status, testId }: { status: string; testId?: string }) {
  const t = useLabel();
  const look = APPROVAL_LOOKS[status] ?? { tone: 'default' as const, icon: <WarningOutlined /> };
  return (
    <span data-testid={testId} data-approval={status} style={{ display: 'inline-flex' }}>
      <ToneTag tone={look.tone} icon={look.icon}>
        {t(`approval_status.${status}`)}
      </ToneTag>
    </span>
  );
}

/** The SLA fields every work item carries (WorkItemOut). */
export interface SlaFields {
  sla_policy_id: string | null;
  first_response_due_at: string | null;
  first_response_sla_state?: string | null;
  first_responded_at: string | null;
  first_response_breached?: boolean;
  resolution_due_at: string | null;
  resolution_sla_state?: string | null;
  resolved_at: string | null;
  resolution_breached?: boolean;
}

/**
 * The panel's first card (QA 12-12, Haider): the record's status, priority and service level at
 * a glance, the same on incidents, service requests and changes. Each record type passes its own
 * status and priority tags (their catalogues differ); the SLA rows read the shared fields.
 */
export function StatusSlaCard({
  item,
  statusTag,
  priorityTag,
  approval,
  closure,
  format,
  testId,
}: {
  item: SlaFields;
  statusTag: ReactNode;
  priorityTag?: ReactNode;
  /** An approval's state, when the record has one to show. */
  approval?: string | null;
  /** The closure code's words, once closed. */
  closure?: string;
  format: (iso: string | null) => string;
  testId: string;
}) {
  const t = useLabel();
  return (
    <div data-testid={testId}>
      <PropertyRow label={t('work_item.field.status')}>{statusTag}</PropertyRow>
      {priorityTag !== undefined && (
        <PropertyRow label={t('work_item.field.priority')}>{priorityTag}</PropertyRow>
      )}
      {approval != null && approval !== 'not_needed' && (
        <PropertyRow label={t('requests.approval')}>
          <ApprovalTag status={approval} testId={`${testId}-approval`} />
        </PropertyRow>
      )}
      {item.sla_policy_id === null ? (
        <PropertyRow label={t('incidents.panel.sla')}>
          {/* No SLA is a valid state, not a problem: neutral, no warning icon (coordinator #914). */}
          <ToneTag tone="default">{t('incidents.no_sla')}</ToneTag>
        </PropertyRow>
      ) : (
        <>
          <PropertyRow label={t('sla_target_kind.first_response')}>
            <SlaBadge
              dueAt={item.first_response_due_at}
              state={item.first_response_sla_state}
              metAt={item.first_responded_at}
              breached={item.first_response_breached ?? false}
              format={format}
              testId={`${testId}-response`}
            />
          </PropertyRow>
          <PropertyRow label={t('sla_target_kind.resolution')}>
            <SlaBadge
              dueAt={item.resolution_due_at}
              state={item.resolution_sla_state}
              metAt={item.resolved_at}
              breached={item.resolution_breached ?? false}
              format={format}
              testId={`${testId}-resolution`}
            />
          </PropertyRow>
        </>
      )}
      {closure !== undefined && closure !== '' && (
        <PropertyRow label={t('work_item.field.closure_code')}>
          <span data-testid={`${testId}-closure`}>{closure}</span>
        </PropertyRow>
      )}
    </div>
  );
}

/**
 * The technician on a record's panel, the same on incidents and requests (QA 12-12): avatar and
 * name, or "Not taken yet" with a Take link when the reader may take it (the header's own Take,
 * so the same checks and group choice apply).
 */
export function TechnicianValue({
  name,
  email,
  take,
  testId,
}: {
  name: string | null;
  email?: string | null;
  take?: RecordAction | null;
  testId?: string;
}) {
  const t = useLabel();
  return (
    <Flex align="center" gap={8} wrap>
      <PersonValue name={name} email={email} nobody={t('incidents.unassigned')} testId={testId} />
      {name === null && take?.allowed === true && (
        <Button
          type="link"
          size="small"
          style={{ paddingInline: 0, height: 'auto' }}
          onClick={take.onClick}
          data-testid={testId === undefined ? undefined : `${testId}-take`}
        >
          {take.label}
        </Button>
      )}
    </Flex>
  );
}
