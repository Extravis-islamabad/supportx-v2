import { useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Flex,
  Input,
  Modal,
  Steps,
  Result,
  Row,
  Skeleton,
  Tooltip,
  Typography,
} from 'antd';
import { useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';

import {
  useMyApprovals,
  portalRequestKeys,
  serviceRequestKeys,
  useAnswerRequest,
  useApprovals,
  useCatalogItem,
  usePortalRequest,
  usePortalRequestAnswerNames,
  usePortalRequestAgain,
  usePortalRequestSteps,
  useSession,
  useWithdrawRequest,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { refreshQueries, useRecordEvents } from '@supportx/realtime';
import {
  questionLabel,
  reportError,
  RichTextView,
  LookupAnswer,
  LOOKUP_KINDS,
  lookupIds,
  TableAnswer,
  tableRows,
  useAnswerWords,
  useAppearance,
  useDateTime,
  useLabel,
} from '@supportx/ui';

import { PortalStatusTag } from '../requests/PortalStatusTag';
import { StatusPanel } from '../requests/StatusPanel';
import { ApprovalsCard } from './ApprovalsCard';
import { RequestConversation } from './RequestConversation';
import { DecisionDialog } from '../approvals/DecisionDialog';
import { currencyOf, moneyText, periodText } from '../catalog/price';
import { PreviewLocked } from '../../preview/PreviewLocked';

/**
 * One service request as its requester sees it (WP-030 D9; REQ-SR-051, -061, -062): the plain
 * status, the item and the answers given, the approval (only what the tenant shows requesters,
 * REQ-SR-024 AC3), the fulfilment as steps (internal ones without a name), and Withdraw while
 * it waits for approval. Live on the requester channel, like the portal's incidents.
 */
export function ServiceRequestPage() {
  const t = useLabel();
  const answerWords = useAnswerWords();
  const { id = '' } = useParams();
  const [params] = useSearchParams();
  const submitted = params.get('submitted') === '1';
  // Opened from Approvals: the approver decides here and goes back there (QA 12-14 R4-2).
  const fromApprovals = params.get('from') === 'approvals';
  const myApprovals = useMyApprovals();
  const [deciding, setDeciding] = useState<'approve' | 'reject'>();
  const listFormat = useListFormat();
  const { format } = useDateTime();
  const { locale, intlLocale } = useAppearance();
  const queryClient = useQueryClient();
  const me = useSession().data?.user.id;
  const record = usePortalRequest(id);
  // WP-047b S2c: the chosen records by name, for this reader only (null: hidden from them).
  const answerNames = usePortalRequestAnswerNames(id).data?.names;
  const steps = usePortalRequestSteps(id);
  const approvals = useApprovals(id);
  const item = useCatalogItem(record.data?.catalog_item_id ?? undefined);
  // "Request again" (WP-047a S1; REQ-SR-016): one's own requests only (the server's rule too).
  const again = usePortalRequestAgain(record.data?.reach === 'own' ? id : null);
  const navigate = useNavigate();
  const withdraw = useWithdrawRequest();
  const [asking, setAsking] = useState(false);
  const answer = useAnswerRequest(id);
  const [notDone, setNotDone] = useState(false);
  const [why, setWhy] = useState('');
  // The detail keys hold the steps (portal) and the approvals (service request) beneath them.
  useRecordEvents(
    'portal_wi',
    id,
    (event) => {
      if (event.covered === true) return; // the hook refreshed all three (§8.3)
      if (event.type === 'work_items.portal_conversation_changed') {
        refreshQueries(queryClient, portalRequestKeys.conversation(id));
        return;
      }
      refreshQueries(queryClient, portalRequestKeys.detail(id));
      refreshQueries(queryClient, serviceRequestKeys.detail(id));
    },
    {
      covers: [
        portalRequestKeys.detail(id),
        portalRequestKeys.conversation(id),
        serviceRequestKeys.detail(id),
      ],
    },
  );
  if (record.isLoading) return <Skeleton active />;
  if (record.data === undefined) {
    return (
      <Result
        status="404"
        title={t('portal.request.not_found')}
        extra={<Link to="/service-requests">{t('portal.service_requests.title')}</Link>}
      />
    );
  }
  const r = record.data;
  const questions = item.data?.questions ?? [];
  const mine = me !== undefined && [r.requester_id, r.on_behalf_of_id].includes(me);
  // This person's own approval still waiting on the request: they decide it here (R4-2).
  const pending = myApprovals.data?.items.find((a) => a.record_id === r.id);
  const waitingForMe =
    pending === undefined ? undefined : { ...pending, type: 'service-requests' as const };
  const total = steps.data?.total ?? 0;
  const done = steps.data?.done ?? 0;
  const waitingOn = (approvals.data?.items ?? [])
    .filter((a) => a.state === 'pending')
    .map((a) => {
      if (a.approver_id === null) return t('portal.next.approval_admins');
      const name = approvals.data?.people[a.approver_id]?.display_name ?? '';
      // REQ-PRT-006 AC1: the requester's manager is named as such.
      return a.origin === 'manager' && name !== '' ? t('portal.next.your_manager', { name }) : name;
    })
    .filter((name) => name !== '');
  return (
    <Flex vertical gap={16}>
      {submitted && (
        <Alert
          type="success"
          showIcon
          data-testid="portal-next"
          message={t('portal.next.title', { id: r.display_id })}
          description={
            <Flex vertical gap={8}>
              {waitingOn.length > 0 && (
                <Typography.Text data-testid="portal-next-approval">
                  {t('portal.next.waiting_for', { names: listFormat(waitingOn, 'conjunction') })}
                </Typography.Text>
              )}
              {/* AC2: the delivery the item's SLA promises; else the record's due time. */}
              {(r.expected_delivery_at ?? r.resolution_due_at) != null && (
                <Typography.Text data-testid="portal-next-due">
                  {t('portal.next.expected', {
                    date: format(r.expected_delivery_at ?? r.resolution_due_at ?? ''),
                  })}
                </Typography.Text>
              )}
              <Typography.Text>{t('portal.next.follow')}</Typography.Text>
              <Flex gap={8} wrap>
                <Link to={`/service-requests/${r.id}`} data-testid="portal-next-view">
                  {t('portal.next.view')}
                </Link>
                <Link to="/catalog" data-testid="portal-next-another">
                  {t('portal.next.another')}
                </Link>
                <Link to="/" data-testid="portal-next-home">
                  {t('portal.next.home')}
                </Link>
              </Flex>
            </Flex>
          }
        />
      )}
      {fromApprovals ? (
        <Link to="/approvals">{t('portal.approvals.title')}</Link>
      ) : (
        <Link to="/service-requests">{t('portal.service_requests.back')}</Link>
      )}
      <Flex justify="space-between" align="center" gap={12} wrap>
        <Typography.Title level={1} style={{ margin: 0 }}>
          <span dir="ltr" data-testid="portal-service-request-id">
            {r.display_id}
          </span>{' '}
          · <bdi>{r.subject}</bdi>
        </Typography.Title>
        <Flex gap={8} align="center" wrap>
          <PortalStatusTag status={r.portal_status} />
          {waitingForMe !== undefined && (
            <>
              <Button
                type="primary"
                onClick={() => {
                  setDeciding('approve');
                }}
                data-testid="portal-sr-approve"
              >
                {t('requests.approve')}
              </Button>
              <Button
                danger
                onClick={() => {
                  setDeciding('reject');
                }}
                data-testid="portal-sr-reject"
              >
                {t('requests.reject')}
              </Button>
            </>
          )}
          {again.data !== undefined &&
            (again.data.available ? (
              <Button
                onClick={() => {
                  void navigate(`/catalog/items/${again.data.catalog_item_id}?again=${r.id}`);
                }}
                data-testid="portal-request-again"
              >
                {t('portal.request.again')}
              </Button>
            ) : (
              <Tooltip title={t(`errors.${again.data.reason ?? 'catalog_item_unavailable'}`)}>
                {/* A disabled button gets no hover: the span carries the reason (AC3). */}
                <span tabIndex={0} data-testid="portal-request-again-disabled">
                  <Button disabled>{t('portal.request.again')}</Button>
                </span>
              </Tooltip>
            ))}
        </Flex>
      </Flex>
      {/* R-08: the console's two columns: the request, and where it stands beside it (on a
          phone, where it stands comes first). */}
      <Row gutter={[24, 16]}>
        <Col xs={{ span: 24, order: 2 }} lg={{ span: 16, order: 1 }}>
          <Flex vertical gap={16}>
            {r.portal_status === 'resolved' && mine && (
              <Card
                title={t('portal.service_requests.received_title')}
                data-testid="portal-receipt"
              >
                {r.resolution != null && <RichTextView html={r.resolution} />}
                {notDone ? (
                  <Flex vertical gap={8}>
                    <Input.TextArea
                      aria-label={t('portal.fix.why')}
                      value={why}
                      autoSize={{ minRows: 2 }}
                      onChange={(e) => {
                        setWhy(e.target.value);
                      }}
                      data-testid="portal-receipt-why"
                    />
                    <Button
                      danger
                      disabled={why.trim() === ''}
                      loading={answer.isPending}
                      onClick={() => {
                        answer.mutate(
                          { confirmed: false, comment: why.trim() },
                          { onError: reportError },
                        );
                      }}
                    >
                      {t('portal.fix.reject_send')}
                    </Button>
                  </Flex>
                ) : (
                  <Flex gap={8} wrap>
                    <PreviewLocked>
                      <Button
                        type="primary"
                        loading={answer.isPending}
                        onClick={() => {
                          answer.mutate({ confirmed: true }, { onError: reportError });
                        }}
                        data-testid="portal-receipt-confirm"
                      >
                        {t('portal.service_requests.received_yes')}
                      </Button>
                    </PreviewLocked>
                    <PreviewLocked>
                      <Button
                        onClick={() => {
                          setNotDone(true);
                        }}
                        data-testid="portal-receipt-reject"
                      >
                        {t('portal.service_requests.received_no')}
                      </Button>
                    </PreviewLocked>
                  </Flex>
                )}
              </Card>
            )}
            {r.approval_status === 'pending' && mine && (
              <PreviewLocked>
                <Button
                  // Its own width, not the column's (QA6-SR-04).
                  style={{ alignSelf: 'flex-start' }}
                  onClick={() => {
                    setAsking(true);
                  }}
                  data-testid="portal-withdraw"
                >
                  {t('requests.withdraw')}
                </Button>
              </PreviewLocked>
            )}
            <Modal
              open={asking}
              title={t('requests.withdraw')}
              okText={t('requests.withdraw')}
              okButtonProps={{ danger: true, loading: withdraw.isPending }}
              cancelText={t('actions.cancel')}
              onCancel={() => {
                setAsking(false);
              }}
              onOk={() => {
                withdraw.mutate(
                  { recordId: r.id, version: r.version },
                  {
                    onSuccess: () => {
                      setAsking(false);
                      void queryClient.invalidateQueries({ queryKey: portalRequestKeys.all });
                    },
                    onError: reportError,
                  },
                );
              }}
            >
              {t('requests.withdraw_confirm')}
            </Modal>
            {/* On a white card, labels beside their answers, no grey label cells (QA6-SR-04). */}
            <Card title={t('requests.item_details')} data-testid="portal-service-request-details">
              <Descriptions size="small" column={1} data-testid="portal-service-request-answers">
                {/* WP-047b S1 (D-184): the estimate, when the server sends it (approver, or shown). */}
                {r.estimated_cost != null && (
                  <Descriptions.Item label={t('work_item.field.estimated_cost')}>
                    <span data-testid="portal-sr-estimate">
                      {periodText(
                        t,
                        moneyText(
                          r.estimated_cost,
                          currencyOf(item.data?.currency, r.currency),
                          intlLocale,
                        ) ?? '',
                        r.estimate_period,
                      )}
                    </span>
                  </Descriptions.Item>
                )}
                {questions.map((q) => (
                  <Descriptions.Item
                    key={q.key}
                    label={questionLabel(q.label[locale] ?? q.label.en ?? q.key)}
                  >
                    {LOOKUP_KINDS.has(q.kind) && lookupIds(r.answers?.[q.key]).length > 0 ? (
                      <LookupAnswer question={q} value={r.answers?.[q.key]} names={answerNames} />
                    ) : q.kind === 'table' && tableRows(r.answers?.[q.key]).length > 0 ? (
                      <TableAnswer question={q} value={r.answers?.[q.key]} locale={locale} />
                    ) : (
                      (answerWords(q, r.answers?.[q.key]) && (
                        // Typed text keeps its own direction (QA 12-14 R4-12: "Notepad++" in Arabic).
                        <bdi>{answerWords(q, r.answers?.[q.key])}</bdi>
                      )) || (
                        <Typography.Text type="secondary">
                          {t('catalog.answer.not_given')}
                        </Typography.Text>
                      )
                    )}
                  </Descriptions.Item>
                ))}
              </Descriptions>
            </Card>
            {/* R-09: who decided, when and why; and who it still waits for. */}
            {approvals.data !== undefined && <ApprovalsCard approvals={approvals.data} />}
            {total > 0 && (
              // R-10 (Haider 12-17): the steps as a list of done, the one being worked on, and
              // what comes next. While it waits for approval no step is being worked on yet.
              <Card title={t('requests.tasks')} data-testid="portal-service-request-steps">
                <Steps
                  direction="vertical"
                  size="small"
                  current={-1}
                  items={(steps.data?.items ?? []).map((s, n, all) => {
                    const firstOpen = all.findIndex((x) => !x.done);
                    const working = !s.done && n === firstOpen && r.portal_status === 'in_progress';
                    const state = s.done ? 'finish' : working ? 'process' : 'wait';
                    return {
                      status: state,
                      title:
                        s.title === null ? (
                          t('portal.service_requests.step', { n: s.position, total })
                        ) : (
                          <bdi dir="auto">{s.title}</bdi>
                        ),
                      description: (
                        <span data-testid={`portal-step-${String(s.position)}-${state}`}>
                          {t(
                            // QA-1223-1: only the first open step comes next; those after it later.
                            s.done
                              ? 'portal.service_requests.step_done'
                              : working
                                ? 'portal.service_requests.step_now'
                                : n === firstOpen
                                  ? 'portal.service_requests.step_next'
                                  : 'portal.service_requests.step_later',
                          )}
                        </span>
                      ),
                    };
                  })}
                />
                <Typography.Text type="secondary">
                  {t('portal.service_requests.steps_done', { done, total })}
                </Typography.Text>
              </Card>
            )}
            {/* WP-047a S3a (REQ-SR-037): an approver's question arrives here; a reply answers it. */}
            <RequestConversation
              id={id}
              canReply={r.reach === 'own' && !['closed', 'canceled'].includes(r.portal_status)}
            />
            {deciding !== undefined && waitingForMe !== undefined && (
              <DecisionDialog
                item={waitingForMe}
                decision={deciding}
                onClose={() => {
                  setDeciding(undefined);
                }}
                // The page's status and approvals change with the decision; refetch them now rather
                // than wait for the record channel (lane C's #930 review).
                onDecided={() => {
                  void queryClient.invalidateQueries({ queryKey: portalRequestKeys.detail(id) });
                  void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.myApprovals });
                  void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.detail(id) });
                }}
              />
            )}
          </Flex>
        </Col>
        <Col xs={{ span: 24, order: 1 }} lg={{ span: 8, order: 2 }}>
          {r.panel != null && <StatusPanel status={r.portal_status} panel={r.panel} />}
        </Col>
      </Row>
    </Flex>
  );
}
