import { Flex, Typography } from 'antd';

import { useContractServiceTargets, type Contract } from '@supportx/api-client';
import { PropertyList, useAppearance, useLabel } from '@supportx/ui';

const MEASURES = [
  ['response', 'response_target_hours'],
  ['resolution', 'resolution_target_hours'],
] as const;

/**
 * B8 (9014; D-229): the contract's two targets in calendar hours ("No target" when unset) and,
 * for each, its last 90 days: met, missed and open, measured by the contract's target or, where it
 * sets none, the ticket's SLA policy. Counts only, never a ticket. Live: the contract channel
 * (an edit, or a ticket linked or unlinked) refetches it.
 */
export function ServiceTargets({ contract }: { contract: Contract }) {
  const t = useLabel();
  const { intlLocale } = useAppearance();
  const found = useContractServiceTargets(contract.id);
  const n = (value: number) => new Intl.NumberFormat(intlLocale).format(value);
  return (
    <PropertyList
      testId="contract-service-targets-card"
      items={MEASURES.map(([measure, field]) => {
        const hours = contract[field];
        const counts = found.data?.[measure];
        const decided =
          counts === undefined
            ? null
            : {
                contract: counts.met.contract + counts.missed.contract,
                policy: counts.met.policy + counts.missed.policy,
              };
        return {
          key: field,
          label: t(`contract.field.${field}`),
          filled: true,
          content: (
            <Flex vertical gap={2} data-testid={`contract-service-${measure}`}>
              <span>
                {hours == null
                  ? t('contract.no_target')
                  : t('contract.target_hours', { count: hours })}
              </span>
              {counts !== undefined && decided !== null && (
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {t('contract.service_90_days', {
                    met: n(counts.met.contract + counts.met.policy),
                    missed: n(counts.missed.contract + counts.missed.policy),
                    open: n(counts.open.contract + counts.open.policy),
                  })}
                  {' · '}
                  {t('vendor_scorecard.targets_detail', {
                    contract: n(decided.contract),
                    policy: n(decided.policy),
                  })}
                </Typography.Text>
              )}
            </Flex>
          ),
        };
      })}
    />
  );
}
