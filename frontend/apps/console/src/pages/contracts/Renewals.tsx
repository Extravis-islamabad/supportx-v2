import { App, DatePicker, Flex, Form, InputNumber, Table } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { Link, useNavigate } from 'react-router';

import {
  ApiError,
  useContractRenewals,
  useRenewContract,
  type Contract,
} from '@supportx/api-client';
import {
  Drawer,
  ToneTag,
  WriteButton,
  loadedEmpty,
  reportError,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
} from '@supportx/ui';

import { statusTone } from './look';

const DAY = 'YYYY-MM-DD';

interface RenewDraft {
  starts_on?: Dayjs;
  ends_on?: Dayjs;
  cost?: number | null;
}

/**
 * Renew (REQ-CON-007): the next period, from the day after the end by default and as long as
 * the auto-renewal period or a year. The cost only for someone holding contracts.view_costs
 * (else the current one carries over). Opens the new period when saved.
 */
export function RenewDrawer({ contract, onClose }: { contract: Contract; onClose: () => void }) {
  const t = useLabel();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const { can } = useAccess();
  const costs = can('contracts.view_costs');
  const [form] = Form.useForm<RenewDraft>();
  const renew = useRenewContract(contract.id);
  const end = dayjs(contract.ends_on ?? undefined);
  const initial: RenewDraft = {
    starts_on: end.add(1, 'day'),
    ends_on: end.add(contract.renew_months ?? 12, 'month'),
    cost: contract.cost == null ? null : Number(contract.cost),
  };
  const save = (draft: RenewDraft) => {
    renew
      .mutateAsync({
        version: contract.version,
        body: {
          starts_on: draft.starts_on?.format(DAY) ?? null,
          ends_on: draft.ends_on?.format(DAY) ?? '',
          ...(costs ? { cost: draft.cost == null ? null : String(draft.cost) } : {}),
        },
      })
      .then((made) => {
        void message.success(t('contract.renewed', { id: made.display_id }));
        void navigate(`/assets/contracts/${made.id}`);
      })
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.fieldErrors.length > 0) {
          form.setFields(
            error.fieldErrors.map((f) => ({
              name: f.field.replace(/^body\./, '') as keyof RenewDraft,
              errors: [t(f.message_key, f.params)],
            })),
          );
          return;
        }
        reportError(error);
      });
  };
  return (
    <Drawer
      open
      title={t('contract.renew_title', { id: contract.display_id })}
      width="min(480px, 100vw)"
      destroyOnHidden
      onClose={onClose}
      data-testid="contract-renew-form"
      footer={
        <Flex justify="end">
          <WriteButton
            type="primary"
            loading={renew.isPending}
            onClick={() => {
              form.submit();
            }}
            data-testid="contract-renew-save"
          >
            {t('contract_action.renew')}
          </WriteButton>
        </Flex>
      }
    >
      <Form<RenewDraft> form={form} layout="vertical" initialValues={initial} onFinish={save}>
        <Form.Item name="starts_on" label={t('contract.field.starts_on')}>
          <DatePicker style={{ width: '100%' }} data-testid="contract-renew-starts" />
        </Form.Item>
        <Form.Item name="ends_on" label={t('contract.field.ends_on')} rules={[{ required: true }]}>
          <DatePicker style={{ width: '100%' }} data-testid="contract-renew-ends" />
        </Form.Item>
        {costs && (
          <Form.Item name="cost" label={t('contract.field.cost')}>
            <InputNumber
              min={0}
              step={0.01}
              style={{ width: '100%' }}
              data-testid="contract-renew-cost"
            />
          </Form.Item>
        )}
      </Form>
    </Drawer>
  );
}

/** Every period of the contract, oldest first, with its cost for those who may see it. */
export function RenewalsTab({ contract }: { contract: Contract }) {
  const t = useLabel();
  const dates = useDateTime();
  const { locale } = useAppearance();
  const periods = useContractRenewals(contract.id);
  const money = (amount: string | null | undefined) =>
    amount == null
      ? null
      : new Intl.NumberFormat(locale, { style: 'currency', currency: contract.currency }).format(
          Number(amount),
        );
  return (
    <div role="region" aria-label={t('contract.tab.renewals')} tabIndex={0}>
      <Table<Contract>
        rowKey="id"
        size="small"
        pagination={false}
        data-testid="contract-renewals"
        loading={periods.isPending}
        dataSource={periods.data ?? []}
        locale={{ emptyText: loadedEmpty(periods.isPending, t('contract.nothing_yet')) }}
        columns={[
          {
            key: 'id',
            title: t('contract.field.display_id'),
            render: (_, row) =>
              row.id === contract.id ? (
                <strong dir="ltr">{row.display_id}</strong>
              ) : (
                <Link to={`/assets/contracts/${row.id}`} dir="ltr">
                  {row.display_id}
                </Link>
              ),
          },
          {
            key: 'period',
            title: t('contract.field.period'),
            render: (_, row) =>
              t('contract.period', {
                start: dates.formatDay(row.starts_on),
                end: dates.formatDay(row.ends_on ?? ''),
              }),
          },
          {
            key: 'status',
            title: t('contract.field.status'),
            render: (_, row) => (
              <ToneTag tone={statusTone(row.status)}>{t(`contract_status.${row.status}`)}</ToneTag>
            ),
          },
          ...(contract.cost !== undefined
            ? [
                {
                  key: 'cost',
                  title: t('contract.field.cost'),
                  render: (_: unknown, row: Contract) => <bdi dir="ltr">{money(row.cost)}</bdi>,
                },
              ]
            : []),
        ]}
      />
    </div>
  );
}
