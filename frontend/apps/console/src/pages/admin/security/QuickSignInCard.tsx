import { Card, Flex, Switch, Typography } from 'antd';

import { useQuickSignInSwitch, useSetQuickSignIn } from '@supportx/api-client';
import { FormProblem, useFormProblem, useLabel } from '@supportx/ui';

/**
 * Admin › Sign-in and security › Quick sign-in (D-245): a QA tenant's own dev-only quick
 * sign-in switch. Only on the local dev stack (elsewhere the API answers 404 and nothing shows).
 * Off by default; only a tenant on the installation's QA list may turn it on (the server refuses
 * the others), and every switch is audited. Off, the dev sign-in page shows no persona button.
 */
export function QuickSignInCard() {
  const t = useLabel();
  const state = useQuickSignInSwitch();
  const save = useSetQuickSignIn();
  const problem = useFormProblem();
  if (state.data === undefined) return null;
  const { enabled, qa_tenant: qaTenant, version } = state.data;
  return (
    <Card title={t('quick_sign_in.title')} data-testid="quick-sign-in-card">
      <Flex vertical gap={8}>
        <FormProblem problem={problem} />
        <Flex gap={12} align="center" wrap>
          <Switch
            checked={enabled}
            disabled={!enabled && !qaTenant}
            loading={save.isPending}
            aria-label={t('quick_sign_in.label')}
            data-testid="quick-sign-in-switch"
            onChange={(next) => {
              problem.clear();
              save.mutate(
                { enabled: next, version },
                {
                  onError: (error) => {
                    problem.show(error);
                  },
                },
              );
            }}
          />
          <Typography.Text>{t('quick_sign_in.label')}</Typography.Text>
        </Flex>
        <Typography.Text type="secondary" data-testid="quick-sign-in-explain">
          {t(qaTenant ? 'quick_sign_in.explain' : 'quick_sign_in.not_qa_tenant')}
        </Typography.Text>
      </Flex>
    </Card>
  );
}
