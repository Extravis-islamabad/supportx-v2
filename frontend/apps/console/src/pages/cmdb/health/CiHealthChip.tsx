import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  DisconnectOutlined,
  ExclamationCircleOutlined,
  QuestionCircleOutlined,
} from '@ant-design/icons';
import { Tooltip } from 'antd';
import type { ReactNode } from 'react';

import type { CiHealth } from '@supportx/api-client';
import { ToneTag, useDateTime, useLabel, type Tone } from '@supportx/ui';

import { healthAria, healthShown } from './words';

/** Each health state's tone and icon: the state is said in words too, never by colour alone. */
const LOOKS: Record<string, { tone: Tone; icon: ReactNode }> = {
  up: { tone: 'success', icon: <CheckCircleOutlined /> },
  degraded: { tone: 'warning', icon: <ExclamationCircleOutlined /> },
  down: { tone: 'error', icon: <CloseCircleOutlined /> },
  unknown: { tone: 'default', icon: <QuestionCircleOutlined /> },
};

export interface CiHealthChipProps {
  /** The CI's health as read; absent (not read yet, or a CI the reader may not see) shows nothing. */
  health?: CiHealth;
  /** MonetX couldn't be read for this screen: "Health unavailable" whatever `health` says. */
  unavailable?: boolean;
  /** Reachable by Tab, so the "since" tooltip opens from the keyboard (off inside map nodes). */
  focusable?: boolean;
  testId?: string;
}

/**
 * A CI's live health from MonetX (REQ-CMDB-012): the state's tone, icon and name, the open MonetX
 * problems when there are any, and since when in a tooltip. A CI MonetX doesn't watch
 * (`unmonitored`) shows nothing: most CIs aren't devices, and a chip on each would be noise. A CI
 * whose health couldn't be read (a `reason`) says "Health unavailable" (AC2).
 */
export function CiHealthChip(props: CiHealthChipProps) {
  const t = useLabel();
  const dates = useDateTime();
  const unseen = props.health?.not_seen_since;
  const again = props.health?.seen_again_since;
  const tag = <HealthTag {...props} />;
  if (unseen == null && again == null) return tag;
  const id = props.testId ?? 'ci-health';
  if (again != null) {
    // MonetX reports it again but its CI stays ended: a person decides (the coordinator's E).
    return (
      <>
        {tag}
        <ToneTag tone="info" testId={`${id}-seen-again`}>
          {t('cmdb.health.seen_again_since', { at: dates.format(again) })}
        </ToneTag>
      </>
    );
  }
  if (unseen == null) return tag;
  // Missed by MonetX's last import: said before the CI retires (lane C's MonetX QA, 12-15).
  return (
    <>
      {tag}
      <ToneTag tone="warning" icon={<DisconnectOutlined />} testId={`${id}-not-seen`}>
        {t('cmdb.health.not_seen_since', { at: dates.format(unseen) })}
      </ToneTag>
    </>
  );
}

function HealthTag({ health, unavailable, focusable, testId }: CiHealthChipProps) {
  const t = useLabel();
  const dates = useDateTime();
  const id = testId ?? 'ci-health';
  if (unavailable === true || health?.reason != null) {
    return (
      <span aria-label={t('cmdb.health.unavailable')} role="img" data-testid={id}>
        <ToneTag tone="default" icon={<DisconnectOutlined />} testId={`${id}-unavailable`}>
          {t('cmdb.health.unavailable')}
        </ToneTag>
      </span>
    );
  }
  if (!healthShown(health)) return null;
  const look = LOOKS[health.state] ?? {
    tone: 'default' as const,
    icon: <QuestionCircleOutlined />,
  };
  const stateText = t(`monitoring_health.${health.state}`);
  const count = health.problem_count;
  const label = healthAria(t, health);
  const chip = (
    <span
      role="img"
      aria-label={label}
      tabIndex={focusable === true ? 0 : undefined}
      data-testid={id}
      data-state={health.state}
      style={{ display: 'inline-flex' }}
    >
      <ToneTag tone={look.tone} icon={look.icon}>
        {count > 0 ? (
          <span data-testid={`${id}-problems`}>
            {t('cmdb.health.state_problems', {
              state: stateText,
              problems: t('cmdb.health.problems', { count }),
            })}
          </span>
        ) : (
          stateText
        )}
      </ToneTag>
    </span>
  );
  if (health.since == null) return chip;
  return (
    <Tooltip title={t('cmdb.health.since', { time: dates.format(health.since) })}>{chip}</Tooltip>
  );
}
