import { Alert, Card, Descriptions, Flex, Modal, Popconfirm, Tag, Typography } from 'antd';
import { useState } from 'react';

import {
  ApiError,
  queryKeys,
  useAssetDisposalRequestActions,
  type AssetDisposalRequest,
  type AssetDisposalRequestCard,
  type AssetDisposalRequestStatus,
  type AssetRecord,
} from '@supportx/api-client';
import {
  reportError,
  ToneTag,
  useAppearance,
  useDateTime,
  useLabel,
  WriteButton,
  type Tone,
} from '@supportx/ui';

import { ApprovalRound } from '../purchasing/ApprovalRound';
import { formatMoney } from '../purchasing/look';

// A request's status as a tag: waiting amber, approved green, rejected red, closed grey.
const STATUS_TONE: Record<AssetDisposalRequestStatus, Tone> = {
  pending: 'warning',
  approved: 'success',
  rejected: 'error',
  withdrawn: 'default',
  voided: 'default',
  completed: 'default',
};

/** The requested values, as the card and the "Dispose as approved" summary show them. */
function RequestFacts({
  request,
  names,
  withRequester,
}: {
  request: AssetDisposalRequest;
  names: Record<string, string>;
  withRequester: boolean;
}) {
  const t = useLabel();
  const dates = useDateTime();
  const { intlLocale } = useAppearance();
  // D-157/D-164: no cost without assets.view_financials, said as such (never a blank).
  const cost = request.cost_hidden
    ? t('assets.disposal_request.cost_hidden')
    : request.cost === null
      ? '—'
      : request.currency === null
        ? new Intl.NumberFormat(intlLocale, { minimumFractionDigits: 2 }).format(
            Number(request.cost),
          )
        : (formatMoney(intlLocale, request.currency, request.cost) ?? '—');
  // The reason a person typed (free text), not a code.
  const statedWhy = request.reason;
  return (
    <Descriptions
      column={{ xs: 1, md: 2 }}
      size="small"
      items={[
        ...(withRequester
          ? [
              {
                key: 'by',
                label: t('assets.disposal_request.requested_by'),
                children: (
                  <bdi data-testid="asset-disposal-request-requester">
                    {names[request.requester_id] ?? t('purchase_order.approval.unnamed')}
                  </bdi>
                ),
              },
              {
                key: 'at',
                label: t('assets.disposal_request.requested_at'),
                children: dates.format(request.created_at),
              },
            ]
          : []),
        {
          key: 'on',
          label: t('assets.dispose.on'),
          children: dates.formatDay(request.disposed_on),
        },
        {
          key: 'method',
          label: t('assets.dispose.method'),
          children: t(`asset_disposal_method.${request.method}`),
        },
        {
          key: 'cost',
          label: t('assets.dispose.cost'),
          children: (
            <bdi
              dir={request.cost_hidden ? undefined : 'ltr'}
              data-testid="asset-disposal-request-cost"
            >
              {cost}
            </bdi>
          ),
        },
        ...(request.components === 'detach' || request.components === 'dispose'
          ? [
              {
                key: 'components',
                label: t('assets.dispose.components'),
                children: t(`assets.dispose.components_${request.components}`),
              },
            ]
          : []),
        {
          key: 'reason',
          label: t('assets.move.reason'),
          children: <bdi dir="auto">{statedWhy}</bdi>,
        },
      ]}
    />
  );
}

/**
 * An asset's latest disposal request (WP-065 B9; D-232): its status, the requested values, the
 * approval stages (the purchase order's round, shared), and its next step for `canManage`:
 * Withdraw while pending or approved (confirmed first), Dispose once approved (a read-only
 * summary of the locked values, then confirmed). Approve and Reject only for `mine`.
 *
 * Live: the asset page refetches `card` on the asset's channel (`fields: disposal_request`).
 */
export function DisposalRequestCard({
  asset,
  card,
  request,
  canManage,
  wipeWaits = false,
}: {
  asset: AssetRecord;
  card: AssetDisposalRequestCard;
  /** The card's request, non-null: the page shows no card for an asset with none. */
  request: NonNullable<AssetDisposalRequestCard['request']>;
  canManage: boolean;
  /** D-257: the device stores data and has no data-wipe record yet: Dispose waits, said why. */
  wipeWaits?: boolean;
}) {
  const t = useLabel();
  const { withdraw, complete } = useAssetDisposalRequestActions();
  const [confirming, setConfirming] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const open = request.status === 'pending' || request.status === 'approved';
  const step = { assetId: asset.id, requestId: request.id, version: request.version };
  const failed = (error: unknown) => {
    if (error instanceof ApiError && error.problem !== null) {
      setProblem(t(error.messageKey, error.params));
      return;
    }
    reportError(error);
  };
  return (
    <Card
      title={t('assets.disposal_request.title')}
      extra={
        <Flex gap={8} wrap>
          {request.round > 1 && (
            <Tag data-testid="asset-disposal-request-round">
              {t('purchase_order.approval.round', { n: request.round })}
            </Tag>
          )}
          <ToneTag tone={STATUS_TONE[request.status]} testId="asset-disposal-request-status">
            {t(`asset_disposal_request_status.${request.status}`)}
          </ToneTag>
        </Flex>
      }
      data-testid="asset-disposal-request"
      data-status={request.status}
    >
      <Flex vertical gap={12}>
        <RequestFacts request={request} names={card.names} withRequester />
        {problem !== null && (
          <Alert
            type="warning"
            showIcon
            role="alert"
            closable
            onClose={() => {
              setProblem(null);
            }}
            message={problem}
            data-testid="asset-disposal-request-problem"
          />
        )}
        {card.stages.length > 0 && (
          <Flex vertical gap={8}>
            <Typography.Text strong>{t('assets.disposal_request.approval')}</Typography.Text>
            <ApprovalRound
              stages={card.stages}
              names={card.names}
              mine={card.mine}
              refetch={queryKeys.assets.disposalRequest(asset.id)}
              testIdPrefix="asset-disposal"
            />
          </Flex>
        )}
        {canManage && request.status === 'approved' && wipeWaits && (
          <Typography.Text
            type="secondary"
            id="asset-disposal-request-wipe-waits"
            data-testid="asset-disposal-request-wipe-waits"
          >
            {t('errors.asset_disposal_wipe_required')}
          </Typography.Text>
        )}
        {canManage && open && (
          <Flex gap={8} wrap data-testid="asset-disposal-request-actions">
            {request.status === 'approved' && (
              <WriteButton
                type="primary"
                danger
                disabled={wipeWaits}
                aria-describedby={wipeWaits ? 'asset-disposal-request-wipe-waits' : undefined}
                onClick={() => {
                  setProblem(null);
                  setConfirming(true);
                }}
                data-testid="asset-disposal-request-dispose"
              >
                {t('assets.disposal_request.dispose')}
              </WriteButton>
            )}
            <Popconfirm
              title={t('assets.disposal_request.withdraw_confirm')}
              okText={t('assets.disposal_request.withdraw')}
              cancelText={t('actions.cancel')}
              onConfirm={() => {
                setProblem(null);
                withdraw.mutate(step, { onError: failed });
              }}
            >
              <WriteButton
                loading={withdraw.isPending}
                data-testid="asset-disposal-request-withdraw"
              >
                {t('assets.disposal_request.withdraw')}
              </WriteButton>
            </Popconfirm>
          </Flex>
        )}
      </Flex>
      <Modal
        open={confirming}
        title={t('assets.disposal_request.dispose_title', { name: asset.name })}
        okText={t('assets.dispose.ok')}
        okButtonProps={{ danger: true, 'data-testid': 'asset-disposal-request-confirm' }}
        cancelText={t('actions.cancel')}
        confirmLoading={complete.isPending}
        onCancel={() => {
          setConfirming(false);
        }}
        onOk={() => {
          complete.mutate(step, {
            onSuccess: () => {
              setConfirming(false);
            },
            onError: (error) => {
              setConfirming(false);
              failed(error);
            },
          });
        }}
        destroyOnHidden
        data-testid="asset-disposal-request-summary"
      >
        <Typography.Paragraph type="secondary">
          {t('assets.disposal_request.dispose_help')}
        </Typography.Paragraph>
        <RequestFacts request={request} names={card.names} withRequester={false} />
      </Modal>
    </Card>
  );
}
