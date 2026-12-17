import { useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  Collapse,
  Empty,
  Flex,
  Form,
  Input,
  List,
  Modal,
  Row,
  Segmented,
  Skeleton,
  Typography,
} from 'antd';
import { useEffect, useState } from 'react';

import {
  portalKeys,
  serviceRequestKeys,
  typeApprovalsKey,
  useApproveMany,
  useMyDecidedApprovals,
  usePortalInbox,
  usePortalSummary,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { usePersonalChannel, useTenantChannel } from '@supportx/realtime';
import {
  CatalogIcon,
  FilterBar,
  KpiTile,
  ListPage,
  PageHeader,
  ToneTag,
  lengthLimit,
  reportError,
  useDateTime,
  useLabel,
  type Tone,
} from '@supportx/ui';
import { PreviewLocked } from '../../preview/PreviewLocked';
import { usePreviewMode } from '../../preview/previewMode';
import { ApprovalCard } from './ApprovalCard';
import { DecisionDialog, type Waiting } from './DecisionDialog';
import { OtherApprovals } from './OtherApprovals';
import { isOld, waitedMs } from './waiting';

// The one inbox list and its count (under portalKeys.all), and what I decided (§8.3).
const COVERS = [portalKeys.all, serviceRequestKeys.myApprovals] as const;

const COMMENT_MAX = 4000;
const BULK_MAX = 20; // D-143: approve at most this many at once
const MY_APPROVALS_CHANGED = 'work_items.my_approvals_changed';
const DECIDED_TONES: Partial<Record<string, Tone>> = {
  approved: 'success',
  rejected: 'error',
};

/**
 * Approvals waiting for you, in the portal (WP-030 s2, REQ-PRT-008, REQ-SR-025): a
 * requester-only approver decides here (REQ-SR-022 AC2), a change's too (REQ-CHG-109 AC3). Live
 * from your personal channel; a rejection needs a reason, an approval a comment when the item
 * says so (REQ-SR-028). Bulk approval stays with service requests (D-143).
 */
export function ApprovalsPage() {
  const t = useLabel();
  // PRT-032: a preview shows the decisions but never makes one (lane C).
  const preview = usePreviewMode();
  const { format, isToday } = useDateTime();
  const queryClient = useQueryClient();
  const listFormat = useListFormat();
  // Haider 12-16: ONE list (service requests, changes, other records) from the same service
  // call as the summary's count, which the header, the home tile and the menu badge all show.
  const inbox = usePortalInbox();
  const summary = usePortalSummary();
  // Every page loaded so far, merged (each page is oldest first across all kinds).
  const pages = inbox.data?.pages ?? [];
  const merged = <T extends { items: unknown[]; people: object }>(parts: T[]) => ({
    items: parts.flatMap((part) => part.items) as T['items'],
    people: Object.assign({}, ...parts.map((part) => part.people)) as T['people'],
  });
  const mine = { data: merged(pages.map((p) => p.service_requests)), isLoading: inbox.isLoading };
  const changes = { data: merged(pages.map((p) => p.changes)) };
  const others = pages.flatMap((p) => p.subjects.items);
  const decided = useMyDecidedApprovals();
  const approveMany = useApproveMany();
  // Bulk approve (WP-032 D6, REQ-PRT-008 AC1): the ones ticked, confirmed by name, one comment.
  const [picked, setPicked] = useState<string[]>([]);
  const [confirming, setConfirming] = useState(false);
  const [bulkComment, setBulkComment] = useState('');
  const [skipped, setSkipped] = useState<string[]>([]);
  const [open, setOpen] = useState<{ item: Waiting; decision: 'approve' | 'reject' }>();
  // Haider's portal pass (12-15): filter by type, text and age, all in this browser (the inbox
  // holds only what waits for me, a short list).
  const [kind, setKind] = useState<'all' | Waiting['type']>('all');
  const [query, setQuery] = useState('');
  const [onlyOld, setOnlyOld] = useState(false);
  // Waiting times stay current while the page is open (as the console's SLA tags).
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => {
      setNow(Date.now());
    }, 60_000);
    return () => {
      window.clearInterval(timer);
    };
  }, []);
  const refresh = (type: string) => {
    if (type === MY_APPROVALS_CHANGED) {
      // A request withdrawn meanwhile leaves the inbox live (AC3).
      void queryClient.invalidateQueries({ queryKey: portalKeys.all });
      void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.myApprovals });
      void queryClient.invalidateQueries({ queryKey: typeApprovalsKey('changes') });
    }
  };
  usePersonalChannel(
    (event) => {
      if (event.covered !== true) refresh(event.type);
    },
    { covers: COVERS },
  );
  useTenantChannel(
    (event) => {
      if (event.covered !== true) refresh(event.type);
    },
    { covers: COVERS },
  );
  const items: Waiting[] = [
    ...mine.data.items.map((a) => ({ ...a, type: 'service-requests' as const })),
    ...changes.data.items.map((a) => ({ ...a, type: 'changes' as const })),
    // Oldest waiting first across both kinds (Haider, 12-15): what waited longest is decided first.
  ].sort((x, y) => x.created_at.localeCompare(y.created_at));
  const people = {
    ...(decided.data?.people ?? {}),
    ...changes.data.people,
    ...mine.data.people,
  };
  const chosen = items.filter((a) => picked.includes(a.approval_id));
  // Bulk approval never asks a comment an item requires of its own: those are decided one by one.
  const bulkable = items.filter((a) => a.type === 'service-requests' && !a.comments_required);
  const pastItems = decided.data?.items ?? [];
  const close = () => {
    setOpen(undefined);
  };
  const nameOf = (a: Waiting) => people[a.on_behalf_of_id ?? a.requester_id]?.display_name ?? '';
  const wanted = query.trim().toLowerCase();
  const shown = items.filter(
    (a) =>
      (kind === 'all' || a.type === kind) &&
      (!onlyOld || isOld(waitedMs(a.created_at, now))) &&
      (wanted === '' ||
        a.display_id.toLowerCase().includes(wanted) ||
        a.subject.toLowerCase().includes(wanted)),
  );
  const old = items.filter((a) => isOld(waitedMs(a.created_at, now))).length;
  const decidedToday = pastItems.filter(
    (a) => a.decided_at != null && isToday(a.decided_at),
  ).length;
  const loading = mine.isLoading;
  // The same number as the tile and the badge: the summary's exact total, from the one list.
  const waitingCount = summary.data?.approvals ?? items.length + others.length;
  // More wait than the pages loaded so far: say how many are shown, and load the next page.
  const shownCount = items.length + others.length;
  return (
    <ListPage
      testId="portal-approvals-page"
      header={<PageHeader title={t('portal.approvals.title')} count={waitingCount} />}
      kpis={
        <Row gutter={[12, 12]}>
          <Col xs={12} md={8}>
            <KpiTile
              label={t('portal.approvals.kpi_waiting')}
              value={waitingCount}
              testId="portal-approvals-kpi-waiting"
            />
          </Col>
          <Col xs={12} md={8}>
            <KpiTile
              label={t('portal.approvals.kpi_old')}
              value={old}
              tone={old > 0 ? 'warning' : 'default'}
              onClick={() => {
                setOnlyOld(true);
              }}
              testId="portal-approvals-kpi-old"
            />
          </Col>
          <Col xs={24} md={8}>
            <KpiTile
              label={t('portal.approvals.kpi_decided_today')}
              value={decidedToday}
              tone={decidedToday > 0 ? 'success' : 'default'}
              testId="portal-approvals-kpi-decided"
            />
          </Col>
        </Row>
      }
      filters={
        <FilterBar
          view={
            changes.data.items.length > 0 ? (
              <Segmented<'all' | Waiting['type']>
                value={kind}
                onChange={(value) => {
                  setKind(value);
                }}
                options={[
                  { value: 'all', label: t('portal.approvals.type_all') },
                  { value: 'service-requests', label: t('portal.approvals.type_requests') },
                  { value: 'changes', label: t('portal.approvals.type_changes') },
                ]}
                data-testid="portal-approvals-kind"
              />
            ) : undefined
          }
          search={
            <Input.Search
              allowClear
              value={query}
              placeholder={t('portal.approvals.search')}
              aria-label={t('portal.approvals.search')}
              onChange={(e) => {
                setQuery(e.target.value);
              }}
              style={{ maxWidth: 320 }}
              data-testid="portal-approvals-search"
            />
          }
          quick={
            <Checkbox
              checked={onlyOld}
              onChange={(e) => {
                setOnlyOld(e.target.checked);
              }}
              data-testid="portal-approvals-only-old"
            >
              {t('portal.approvals.only_old')}
            </Checkbox>
          }
          selection={
            bulkable.length > 1 ? (
              <Checkbox
                checked={picked.length > 0 && picked.length === Math.min(bulkable.length, BULK_MAX)}
                indeterminate={
                  picked.length > 0 && picked.length < Math.min(bulkable.length, BULK_MAX)
                }
                onChange={(e) => {
                  setPicked(
                    e.target.checked ? bulkable.slice(0, BULK_MAX).map((a) => a.approval_id) : [],
                  );
                }}
                data-testid="portal-approvals-pick-all"
              >
                {t('portal.approvals.pick_all', { max: BULK_MAX })}
              </Checkbox>
            ) : undefined
          }
        />
      }
      alerts={
        <>
          {skipped.length > 0 && (
            <Alert
              type="warning"
              showIcon
              closable
              onClose={() => {
                setSkipped([]);
              }}
              data-testid="portal-approvals-skipped"
              message={t('portal.approvals.skipped', {
                ids: listFormat(skipped, 'conjunction'),
              })}
            />
          )}
          {bulkable.length > 1 && bulkable.length < items.length && (
            <Typography.Text type="secondary" data-testid="portal-approvals-one-at-a-time">
              {t('portal.approvals.one_at_a_time')}
            </Typography.Text>
          )}
        </>
      }
    >
      {loading ? (
        <Row gutter={[16, 16]} data-testid="portal-approvals-loading">
          {[0, 1, 2].map((n) => (
            <Col key={n} xs={24} md={12} xl={8}>
              <Card size="small">
                <Skeleton active avatar paragraph={{ rows: 3 }} />
              </Card>
            </Col>
          ))}
        </Row>
      ) : items.length === 0 && others.length === 0 ? (
        <Card data-testid="portal-approvals">
          <Empty
            description={
              <Flex vertical gap={4}>
                <Typography.Text strong>{t('requests.no_approvals_waiting')}</Typography.Text>
                <Typography.Text type="secondary">
                  {t('portal.approvals.empty_hint')}
                </Typography.Text>
              </Flex>
            }
          />
        </Card>
      ) : shown.length === 0 && items.length > 0 ? (
        <Card data-testid="portal-approvals">
          <Empty description={t('portal.approvals.no_match')} />
        </Card>
      ) : (
        <Row gutter={[16, 16]} data-testid="portal-approvals">
          {shown.map((a) => (
            <Col key={a.approval_id} xs={24} md={12} xl={8}>
              <ApprovalCard
                approval={a}
                personName={nameOf(a)}
                now={now}
                pick={
                  bulkable.length > 1 && bulkable.includes(a)
                    ? {
                        checked: picked.includes(a.approval_id),
                        disabled: !picked.includes(a.approval_id) && picked.length >= BULK_MAX,
                        onChange: (checked) => {
                          setPicked(
                            checked
                              ? [...picked, a.approval_id]
                              : picked.filter((id) => id !== a.approval_id),
                          );
                        },
                      }
                    : undefined
                }
                onDecide={(decision) => {
                  setOpen({ item: a, decision });
                }}
              />
            </Col>
          ))}
        </Row>
      )}
      {others.length > 0 && <OtherApprovals items={others} />}
      {inbox.hasNextPage && (
        <Flex align="center" justify="center" gap={12} data-testid="portal-approvals-more">
          <Typography.Text type="secondary">
            {t('portal.approvals.showing', {
              shown: String(shownCount),
              total: String(waitingCount),
            })}
          </Typography.Text>
          <Button
            loading={inbox.isFetchingNextPage}
            onClick={() => {
              void inbox.fetchNextPage();
            }}
            data-testid="portal-approvals-load-more"
          >
            {t('portal.approvals.load_more')}
          </Button>
        </Flex>
      )}
      {picked.length > 0 && (
        // The selection stays in reach while scrolling, as the console's list selection bar.
        <Card
          size="small"
          style={{ position: 'sticky', bottom: 16, zIndex: 2 }}
          data-testid="portal-approvals-selection"
        >
          <Flex gap={12} wrap align="center" justify="space-between">
            <Typography.Text strong>
              {t('portal.approvals.selected', { count: picked.length })}
            </Typography.Text>
            <Flex gap={8} wrap>
              <Button
                onClick={() => {
                  setPicked([]);
                }}
                data-testid="portal-approvals-clear"
              >
                {t('portal.approvals.clear')}
              </Button>
              <PreviewLocked>
                <Button
                  type="primary"
                  onClick={() => {
                    setConfirming(true);
                  }}
                  data-testid="portal-approvals-approve-picked"
                >
                  {t('portal.approvals.approve_picked', { count: picked.length })}
                </Button>
              </PreviewLocked>
            </Flex>
          </Flex>
        </Card>
      )}
      {pastItems.length > 0 && (
        <Collapse
          ghost
          items={[
            {
              key: 'decided',
              label: (
                <Typography.Text strong>
                  {t('portal.approvals.decided_title')} ({pastItems.length})
                </Typography.Text>
              ),
              children: (
                <List
                  dataSource={pastItems}
                  data-testid="portal-approvals-decided"
                  renderItem={(a) => (
                    <List.Item key={a.approval_id}>
                      <Flex gap={12} align="center" wrap style={{ width: '100%' }}>
                        <CatalogIcon code={a.item?.icon} size={28} />
                        <Flex vertical gap={0} style={{ minWidth: 0, flex: 1 }}>
                          <Typography.Text>
                            <span dir="ltr">{a.display_id}</span> · <bdi>{a.subject}</bdi>
                          </Typography.Text>
                          <Typography.Text type="secondary">
                            {t('requests.for_person', {
                              name: people[a.on_behalf_of_id ?? a.requester_id]?.display_name ?? '',
                            })}
                            {a.decided_at != null && <> · {format(a.decided_at)}</>}
                          </Typography.Text>
                        </Flex>
                        <ToneTag tone={DECIDED_TONES[a.state] ?? 'default'}>
                          {t(`approval_state.${a.state}`)}
                        </ToneTag>
                      </Flex>
                    </List.Item>
                  )}
                />
              ),
            },
          ]}
        />
      )}
      {confirming && (
        <Modal
          open
          title={t('portal.approvals.confirm_title', { count: chosen.length })}
          okText={t('portal.approvals.approve_picked', { count: chosen.length })}
          okButtonProps={{ loading: approveMany.isPending, disabled: preview !== null }}
          cancelText={t('actions.cancel')}
          onCancel={() => {
            setConfirming(false);
          }}
          onOk={() => {
            approveMany.mutate(
              {
                items: chosen.map((a) => ({
                  record_id: a.record_id,
                  approval_id: a.approval_id,
                  version: a.approval_version,
                })),
                comment: bulkComment.trim() || null,
              },
              {
                onSuccess: (done) => {
                  const byId = new Map(chosen.map((a) => [a.approval_id, a.display_id]));
                  setSkipped(
                    done.items.filter((o) => !o.decided).map((o) => byId.get(o.approval_id) ?? ''),
                  );
                  setConfirming(false);
                  setPicked([]);
                  setBulkComment('');
                },
                onError: (error) => {
                  setConfirming(false);
                  reportError(error);
                },
              },
            );
          }}
        >
          {/* The confirmation names every request (AC1). */}
          <List
            size="small"
            dataSource={chosen}
            data-testid="portal-approvals-confirm-list"
            renderItem={(a) => (
              <List.Item key={a.approval_id}>
                <span dir="ltr">{a.display_id}</span> · <bdi>{a.subject}</bdi>
              </List.Item>
            )}
          />
          <Form layout="vertical" style={{ marginTop: 12 }}>
            <Form.Item label={t('requests.decision_comment')} htmlFor="portal-bulk-comment">
              <Input.TextArea
                id="portal-bulk-comment"
                data-testid="portal-bulk-comment"
                value={bulkComment}
                count={lengthLimit(COMMENT_MAX)}
                autoSize={{ minRows: 2 }}
                onChange={(e) => {
                  setBulkComment(e.target.value);
                }}
              />
            </Form.Item>
          </Form>
        </Modal>
      )}
      {open !== undefined && (
        <DecisionDialog item={open.item} decision={open.decision} onClose={close} />
      )}
    </ListPage>
  );
}
