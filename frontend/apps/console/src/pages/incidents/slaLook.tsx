import {
  CheckCircleOutlined,
  ClockCircleOutlined,
  CloseCircleOutlined,
  ExclamationCircleOutlined,
  PauseCircleOutlined,
  StopOutlined,
} from '@ant-design/icons';
import type { ReactNode } from 'react';

import type { Tone, useLabel } from '@supportx/ui';

import { span } from './slaWords';

/** What an SLA target shows: its tone, icon and words (exported for the unit tests). */
export function slaLook(
  t: ReturnType<typeof useLabel>,
  target: {
    dueAt: string | null;
    state: string | null | undefined;
    /** When the target was met: the first response, or the resolution. */
    metAt: string | null;
    breached: boolean;
  },
  now: number,
): { tone: Tone; icon: ReactNode; text: string; counting: boolean; key: string } {
  const { dueAt, state, metAt, breached } = target;
  if (metAt !== null && state !== 'stopped') {
    const late =
      breached || state === 'breached' || (dueAt !== null && Date.parse(metAt) > Date.parse(dueAt));
    return late
      ? {
          tone: 'error',
          icon: <CloseCircleOutlined />,
          text: t('sla_met_how.late'),
          counting: false,
          key: 'met_late',
        }
      : {
          tone: 'success',
          icon: <CheckCircleOutlined />,
          text: t('sla_met_how.on_time'),
          counting: false,
          key: 'met_on_time',
        };
  }
  if (state === 'paused') {
    return {
      tone: 'default',
      icon: <PauseCircleOutlined />,
      text: t('sla_target_state.paused'),
      counting: false,
      key: 'paused',
    };
  }
  if (state === 'stopped' || dueAt === null) {
    return {
      tone: 'default',
      icon: <StopOutlined />,
      text: state ? t(`sla_target_state.${state}`) : t('sla_target_state.stopped'),
      counting: false,
      key: state ?? 'none',
    };
  }
  const left = Date.parse(dueAt) - now;
  if (left < 0 || state === 'breached') {
    return {
      tone: 'error',
      icon: <ExclamationCircleOutlined />,
      text: t('incidents.sla.overdue_by', { time: span(t, Math.max(-left, 0)) }),
      counting: true,
      key: 'breached',
    };
  }
  return {
    tone: state === 'warning' ? 'warning' : 'info',
    icon: <ClockCircleOutlined />,
    text: t('incidents.sla.due_in', { time: span(t, left) }),
    counting: true,
    key: state === 'warning' ? 'warning' : 'running',
  };
}
