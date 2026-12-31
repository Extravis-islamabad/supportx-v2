import {
  CheckCircleFilled,
  DeleteOutlined,
  EditOutlined,
  ShopOutlined,
  EnvironmentOutlined,
} from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { App, Flex, Result, Typography } from 'antd';
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';

import {
  queryKeys,
  useContract,
  useContractAction,
  useContractTypes,
  useDeleteContract,
  type Contract,
  type ContractAction,
} from '@supportx/api-client';
import { useRecordChannel } from '@supportx/realtime';
import {
  ChipValue,
  HeaderActions,
  NoAccess,
  NotInPlan,
  PersonValue,
  PropertiesPanel,
  PropertyList,
  RecordHeader,
  RecordPage,
  Tabs,
  ToneTag,
  WriteButton,
  reportError,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
  useLicence,
  usePageCrumbs,
  RichTextView,
} from '@supportx/ui';

import { ServiceTargets } from './ServiceTargets';
import { ContractLines } from './ContractLines';
import { ContractFormDrawer } from './ContractForm';
import { ContractDocuments } from './ContractDocuments';
import { CoveredItems } from './CoveredItems';
import { RenewDrawer, RenewalsTab } from './Renewals';
import { daysLeft, statusTone, typeName, typeTone } from './look';

const UUID_LIKE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** One contract (WP-054 S1; REQ-CON-001..005, 012, 015): live, on the record pattern (#914). */
export function ContractPage() {
  const { id = '' } = useParams();
  const t = useLabel();
  const { can } = useAccess();
  const { has, isAdmin } = useLicence();
  const valid = UUID_LIKE.test(id);
  const found = useContract(valid ? id : undefined);
  const queryClient = useQueryClient();
  useRecordChannel(
    'contract',
    valid ? id : undefined,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched it
      void queryClient.invalidateQueries({ queryKey: queryKeys.contracts.detail(id, false) });
      // B8 (9014): an edit or a ticket linked or unlinked changes the Service targets counts.
      void queryClient.invalidateQueries({
        queryKey: [...queryKeys.contracts.all, 'service-targets', id],
      });
      if ((message.fields ?? []).some((f) => f.startsWith('covered_'))) {
        void queryClient.invalidateQueries({ queryKey: [...queryKeys.contracts.all, 'items', id] });
      }
    },
    { covers: [queryKeys.contracts.detail(id, false), [...queryKeys.contracts.all, 'items', id]] },
  );
  if (!has('procurement')) return <NotInPlan titleKey="nav.contracts" isAdmin={isAdmin} />;
  if (!can('contracts.view')) return <NoAccess titleKey="nav.contracts" />;
  if (!valid || found.isError) {
    return (
      <div data-testid="contract-not-found">
        <Result status="404" title={t('errors.contract_not_found')} />
      </div>
    );
  }
  if (found.isPending) return null;
  return <ContractRecord contract={found.data} />;
}

function ContractRecord({ contract }: { contract: Contract }) {
  const t = useLabel();
  const navigate = useNavigate();
  const { locale } = useAppearance();
  const dates = useDateTime();
  const { message, modal } = App.useApp();
  const { can } = useAccess();
  const types = useContractTypes();
  const act = useContractAction(contract.id);
  const remove = useDeleteContract(contract.id);
  const [editing, setEditing] = useState(false);
  const [renewing, setRenewing] = useState(false);
  const left = daysLeft(contract);
  // REQ-CON-007: an active or expired fixed-term contract, by someone who may edit contracts.
  const renewable =
    can('contracts.edit') &&
    contract.term === 'fixed' &&
    (contract.status === 'active' || contract.status === 'expired');
  usePageCrumbs([
    { label: t('nav.contracts'), path: '/assets/contracts' },
    { label: contract.display_id },
  ]);
  const name = (id: string | null | undefined) => {
    if (id == null) return null;
    const ref = contract.names?.[id];
    if (ref === undefined) return t('contract.ref_set');
    if (ref.restricted) return t('layout.restricted_hidden');
    if (ref.gone || ref.label == null) return t('contract.ref_gone');
    return ref.label;
  };
  const type = types.data?.find((x) => x.id === contract.type_id);
  const money = (amount: string | null | undefined) =>
    amount == null
      ? null
      : new Intl.NumberFormat(locale, { style: 'currency', currency: contract.currency }).format(
          Number(amount),
        );
  // The server's action states (REQ-CON-015): an action it refuses shows why, never a raw code.
  const action = (key: ContractAction) => (contract.actions ?? []).find((a) => a.action === key);
  const run = (key: ContractAction) => {
    const go = () =>
      act
        .mutateAsync({ action: key, version: contract.version })
        .then(() => {
          void message.success(t(`contract.done.${key}`, { id: contract.display_id }));
        })
        .catch(reportError);
    if (key === 'cancel') {
      modal.confirm({
        title: t('contract.cancel_confirm', { id: contract.display_id }),
        okText: t('contract_action.cancel'),
        okButtonProps: { danger: true, 'data-testid': 'contract-cancel-confirm' },
        cancelText: t('actions.cancel'),
        onOk: go,
      });
      return;
    }
    void go();
  };
  const activate = action('activate');
  const cancel = action('cancel');
  const owner = name(contract.owner_id);
  return (
    <RecordPage
      testId="contract-record"
      header={
        <RecordHeader
          typeLabel={typeName(t, locale, type)}
          displayId={contract.display_id}
          title={contract.name}
          tags={
            <Flex gap={4} wrap>
              <ToneTag tone={statusTone(contract.status)} testId="contract-header-status">
                {t(`contract_status.${contract.status}`)}
              </ToneTag>
              {type !== undefined && (
                <ToneTag tone={typeTone(type)} testId="contract-header-type">
                  {typeName(t, locale, type)}
                </ToneTag>
              )}
              <ToneTag tone="default" testId="contract-header-term">
                {t(`contract_term.${contract.term}`)}
              </ToneTag>
              {left !== null && left >= 0 && (
                // Mock 11: when it ends, amber once inside its reminder window (D-230).
                <ToneTag
                  tone={left <= Math.max(...contract.reminder_days) ? 'warning' : 'default'}
                  testId="contract-header-renews"
                >
                  {t('contract.renews_in', { count: left })}
                </ToneTag>
              )}
            </Flex>
          }
        />
      }
      actions={
        <HeaderActions
          testId="contract-actions"
          primary={
            renewable ? (
              <WriteButton
                type="primary"
                onClick={() => {
                  setRenewing(true);
                }}
                data-testid="contract-renew"
              >
                {t('contract_action.renew')}
              </WriteButton>
            ) : activate?.allowed ? (
              <WriteButton
                type="primary"
                loading={act.isPending}
                onClick={() => {
                  run('activate');
                }}
                data-testid="contract-activate"
              >
                {t('contract_action.activate')}
              </WriteButton>
            ) : undefined
          }
          buttons={
            can('contracts.edit') && contract.status !== 'canceled' && contract.status !== 'renewed'
              ? [
                  {
                    key: 'edit',
                    node: (
                      <WriteButton
                        icon={<EditOutlined />}
                        onClick={() => {
                          setEditing(true);
                        }}
                        data-testid="contract-edit"
                      >
                        {t('actions.edit')}
                      </WriteButton>
                    ),
                  },
                ]
              : []
          }
          more={[
            ...(cancel?.allowed
              ? [
                  {
                    key: 'cancel',
                    label: t('contract_action.cancel'),
                    danger: true,
                    onClick: () => {
                      run('cancel');
                    },
                    testId: 'contract-cancel',
                  },
                ]
              : []),
            ...(can('contracts.delete')
              ? [
                  {
                    key: 'delete',
                    label: t('contract.action.delete'),
                    icon: <DeleteOutlined />,
                    danger: true,
                    testId: 'contract-delete',
                    onClick: () => {
                      modal.confirm({
                        title: t('contract.delete_confirm', { id: contract.display_id }),
                        okText: t('contract.action.delete'),
                        okButtonProps: { danger: true },
                        cancelText: t('actions.cancel'),
                        onOk: () =>
                          remove
                            .mutateAsync(contract.version)
                            .then(() => {
                              void message.success(
                                t('contract.deleted', { id: contract.display_id }),
                              );
                              void navigate('/assets/contracts');
                            })
                            .catch(reportError),
                      });
                    },
                  },
                ]
              : []),
          ]}
        />
      }
      panel={
        <PropertiesPanel
          testId="contract-panel"
          sections={[
            {
              key: 'properties',
              title: t('contract.section.properties'),
              children: (
                <PropertyList
                  items={[
                    {
                      key: 'status',
                      label: t('contract.field.status'),
                      content: (
                        <ToneTag tone={statusTone(contract.status)} testId="contract-panel-status">
                          {t(`contract_status.${contract.status}`)}
                        </ToneTag>
                      ),
                      filled: true,
                    },
                    {
                      key: 'period',
                      label: t('contract.field.period'),
                      content:
                        contract.ends_on === null
                          ? t('contract.period_open', {
                              start: dates.formatDay(contract.starts_on),
                            })
                          : t('contract.period', {
                              start: dates.formatDay(contract.starts_on),
                              end: dates.formatDay(contract.ends_on),
                            }),
                      filled: true,
                    },
                    {
                      key: 'vendor',
                      label: t('contract.field.vendor_id'),
                      content: (
                        <ChipValue icon={<ShopOutlined />} testId="contract-panel-vendor">
                          {name(contract.vendor_id)}
                        </ChipValue>
                      ),
                      filled: true,
                    },
                    {
                      key: 'owner',
                      label: t('contract.field.owner_id'),
                      content: <PersonValue name={owner} testId="contract-panel-owner" />,
                      filled: true,
                    },
                    {
                      key: 'cost',
                      label: t('contract.field.cost'),
                      content: <bdi dir="ltr">{money(contract.cost)}</bdi>,
                      filled: contract.cost != null,
                    },
                    {
                      key: 'sites',
                      label: t('contract.field.site_ids'),
                      content: (
                        <Flex vertical gap={2}>
                          {contract.site_ids.map((s) => (
                            <ChipValue key={s} icon={<EnvironmentOutlined />}>
                              {name(s)}
                            </ChipValue>
                          ))}
                        </Flex>
                      ),
                      filled: contract.site_ids.length > 0,
                    },
                    {
                      key: 'parent',
                      label: t('contract.field.parent_id'),
                      content:
                        contract.parent_id === null ? null : (
                          <Link to={`/assets/contracts/${contract.parent_id}`}>
                            <bdi>{name(contract.parent_id)}</bdi>
                          </Link>
                        ),
                      filled: contract.parent_id !== null,
                    },
                  ]}
                />
              ),
            },
            {
              key: 'reminders',
              title: t('contract.section.reminders'),
              children: (
                <Flex vertical gap={8} data-testid="contract-reminders-card">
                  <Flex gap={6} wrap>
                    {contract.reminder_days.map((d) => {
                      const sent = contract.reminders?.[String(d)];
                      return (
                        <ToneTag
                          key={d}
                          tone={sent === true ? 'success' : 'default'}
                          testId={`contract-reminder-${String(d)}`}
                        >
                          {sent === true && <CheckCircleFilled aria-hidden />}{' '}
                          {t('contract.days_before', { count: d })}
                          {sent === true && (
                            <span className="sx-visually-hidden">
                              {t('contract.reminder_sent')}
                            </span>
                          )}
                        </ToneTag>
                      );
                    })}
                  </Flex>
                  {contract.auto_renew && contract.renew_months !== null && (
                    <Typography.Text type="secondary" data-testid="contract-auto-renew-note">
                      {t('contract.auto_renews', { count: contract.renew_months })}
                    </Typography.Text>
                  )}
                </Flex>
              ),
            },
            {
              // B8 (9014): the vendor's targets in calendar hours; "No target" when unset.
              key: 'service_targets',
              title: t('contract.section.service_targets'),
              children: <ServiceTargets contract={contract} />,
            },
          ]}
        />
      }
    >
      <Tabs
        items={[
          {
            key: 'details',
            label: t('contract.tab.details'),
            children: (
              <Flex vertical gap={16}>
                <Section
                  title={t('contract.field.support_details')}
                  text={contract.support_details}
                />
                <Section title={t('contract.field.comments')} text={contract.comments} />
                <RichSection
                  title={t('contract.field.terms')}
                  html={contract.terms}
                  testId="contract-terms"
                />
                <RichSection
                  title={t('contract.field.clauses')}
                  html={contract.clauses}
                  testId="contract-clauses"
                />
                <ContractLines contract={contract} />
                <ContractDocuments contractId={contract.id} />
              </Flex>
            ),
          },
          {
            key: 'assets',
            label: t('contract.field.covered_assets'),
            children: <CoveredItems contract={contract} kind="asset" />,
          },
          {
            key: 'cis',
            label: t('contract.field.covered_cis'),
            children: <CoveredItems contract={contract} kind="ci" />,
          },
          {
            key: 'renewals',
            label: t('contract.tab.renewals'),
            children: <RenewalsTab contract={contract} />,
          },
        ]}
        data-testid="contract-tabs"
      />
      {renewing && (
        <RenewDrawer
          contract={contract}
          onClose={() => {
            setRenewing(false);
          }}
        />
      )}
      {editing && (
        <ContractFormDrawer
          contract={contract}
          onClose={() => {
            setEditing(false);
          }}
        />
      )}
    </RecordPage>
  );
}

/** Item 44: sanitised rich text (the server cleaned it), shown through the shared viewer. */
function RichSection({
  title,
  html,
  testId,
}: {
  title: string;
  html: string | null;
  testId: string;
}) {
  const t = useLabel();
  return (
    <Flex vertical gap={4}>
      <Typography.Text strong>{title}</Typography.Text>
      {/* Older answers (and test fixtures) may lack the field: treat as blank. */}
      {!html ? (
        <Typography.Text type="secondary">{t('contract.nothing_yet')}</Typography.Text>
      ) : (
        <RichTextView html={html} testId={testId} />
      )}
    </Flex>
  );
}

function Section({ title, text }: { title: string; text: string | null }) {
  const t = useLabel();
  return (
    <Flex vertical gap={4}>
      <Typography.Text strong>{title}</Typography.Text>
      {text === null || text === '' ? (
        <Typography.Text type="secondary">{t('contract.nothing_yet')}</Typography.Text>
      ) : (
        <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', margin: 0 }}>
          <bdi>{text}</bdi>
        </Typography.Paragraph>
      )}
    </Flex>
  );
}
