import { EnvironmentOutlined, ShoppingCartOutlined, TeamOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { Alert, Descriptions, Flex, Result, Skeleton, Typography } from 'antd';
import { useRef, useState } from 'react';
import { Link, useParams } from 'react-router';

import {
  queryKeys,
  serviceRequestKeys,
  useCatalogItem,
  useApprovals,
  useServiceRequestAction,
  useServiceRequestCatalogue,
  useTakeServiceRequest,
  useRequestTasks,
  useServiceRequest,
  useServiceRequestAnswerNames,
  useSession,
  useStructure,
  useUnits,
  useWithdrawRequest,
  type ServiceRequest,
  type ReplyMode,
  ApiError,
  useAssignServiceRequest,
  useUpdateServiceRequest,
} from '@supportx/api-client';
import { refreshQueries, useRecordChannel } from '@supportx/realtime';
import {
  questionLabel,
  EmptyText,
  ActionBar,
  ChipValue,
  PersonValue,
  PropertiesPanel,
  PropertyRow,
  EditableValue,
  HandedOff,
  InlineField,
  markHandled,
  RecordHeader,
  RecordPage,
  reportError,
  useAccess,
  LookupAnswer,
  LOOKUP_KINDS,
  lookupIds,
  TableAnswer,
  tableRows,
  useAnswerWords,
  useAppearance,
  useDateTime,
  useLabel,
  useLicence,
  useMinWidth,
  usePageCrumbs,
  type RecordAction,
  Tabs,
} from '@supportx/ui';

import { useEsm } from '../../useEsm';
import { RecordWorkflows, WorkflowWaitingBanner } from '../workflows/RecordWorkflows';
import { IncidentConversation, type Typing } from '../incidents/IncidentConversation';
import { labelled, personName } from '../incidents/labels';
import { StatusSlaCard, TechnicianValue } from '../incidents/RecordGlance';
import { PriorityTag, SlaTag, StatusTag } from '../incidents/tags';
import { ApprovalsPanel, WithdrawButton } from './Approvals';
import { RequestTasks } from './RequestTasks';
import { DepartmentName } from '../assets/AssetRelations';
import { useMoney } from '../assets/money';
import { useActionReason } from '../incidents/actionReason';
import { AssignDialog } from '../incidents/assign';
import { SitePicker, TechnicianPicker } from '../incidents/pickers';
import { useStatusActions } from '../incidents/StatusActions';
import { useTakeAction } from '../incidents/take';
import { IncidentHistory } from '../incidents/IncidentHistory';
import { IncidentSla } from '../incidents/IncidentSla';
import { itemName } from './items';
import { RecordAssets } from '../incidents/RecordAssets';
import { RecordVendors } from '../incidents/RecordVendors';
import { ConvertDialog, MovedBanner } from '../incidents/MergeConvert';
import { useHiddenPersonLabel } from '../../maskedPeople';
import { useAccessCheck } from '../access/AccessCheck';

const NO_TYPING: Typing = {};

/**
 * One service request on the record template (D-147 template A; WP-030's content): the header
 * with its ID, subject and ONE status chip (the approval's state lives in the panel and the
 * Approvals tab, never a second "Awaiting approval" chip, Haider's point), the requester and
 * the request's properties in the panel, and the conversation, item details, approvals and
 * fulfilment tasks in tabs. Live on the record channel.
 */
export function RequestPage() {
  const t = useLabel();
  const { id = '' } = useParams();
  const queryClient = useQueryClient();
  const record = useServiceRequest(id);
  useRecordChannel(
    'wi',
    id === '' ? undefined : id,
    (m) => {
      if (m.covered === true) return;
      refreshQueries(queryClient, serviceRequestKeys.detail(id));
      // Every change is in its history too (QA P4-07); the count comes with the record.
      refreshQueries(queryClient, [...queryKeys.incidents.all, 'history', id]);
      // WP-047a S5 (REQ-SR-052 AC3): the worklog totals and the actual cost follow a task or
      // a worklog change; that panel keeps the shared parts key.
      if (m.type === 'work_items.part_changed') {
        refreshQueries(queryClient, queryKeys.incidents.worklogs(id));
      }
    },
    {
      // Its SLA, approvals and tasks sit under the detail key; the shared conversation and
      // worklog panels keep their own (no id: nothing joined or shown).
      covers:
        id === ''
          ? []
          : [
              serviceRequestKeys.detail(id),
              queryKeys.incidents.conversation(id),
              queryKeys.incidents.worklogs(id),
              // Its files, kept live like a change's (a note's attachments, QA P1-01).
              queryKeys.files.record('service_request', id),
            ],
    },
  );
  if (record.isLoading) return <Skeleton active />;
  if (record.data === undefined) {
    return (
      <Result
        status="404"
        title={t('requests.not_found')}
        extra={<Link to="/requests">{t('nav.requests')}</Link>}
      />
    );
  }
  return <RequestRecord r={record.data} />;
}

/** Who decided each approval, and when (Haider E3); the tab keeps the full list and buttons. */
function ApprovalsSummary({ recordId }: { recordId: string }) {
  const t = useLabel();
  const { format } = useDateTime();
  const approvals = useApprovals(recordId);
  const people = approvals.data?.people ?? {};
  const decided = (approvals.data?.items ?? []).filter((a) => a.decided_at != null);
  if (approvals.isPending) return null; // never "none decided" before they load (lane C, #346)
  if (decided.length === 0) {
    return <EmptyText>{t('requests.approvals_none_decided')}</EmptyText>;
  }
  return (
    <Flex vertical gap={4} data-testid="sr-approvals-summary">
      {decided.map((a) => (
        <Typography.Text key={a.id} data-testid={`sr-approval-summary-${a.id}`}>
          {t(`approval_state.${a.state}`)} ·{' '}
          {t('requests.decided_summary', {
            name:
              a.decided_by == null
                ? t('requests.approval_admins')
                : (people[a.decided_by]?.display_name ?? ''),
            when: format(a.decided_at ?? ''),
          })}
        </Typography.Text>
      ))}
    </Flex>
  );
}

function RequestRecord({ r }: { r: ServiceRequest }) {
  // ADM-024 (C): "Check someone's access" (roles.manage only; lane A's mount, rule 8).
  const accessCheck = useAccessCheck('service-requests', r.id);
  const hidden = useHiddenPersonLabel();
  const t = useLabel();
  const answerWords = useAnswerWords();
  // WP-047b S2c: the chosen records by name, for this reader only (null: hidden from them).
  const answerNames = useServiceRequestAnswerNames(r.id).data?.names;
  const { locale } = useAppearance();
  const dates = useDateTime();
  const item = useCatalogItem(r.catalog_item_id ?? undefined);
  const me = useSession().data?.user.id;
  const withdraw = useWithdrawRequest();
  const { can } = useAccess();
  const hasAssets = useLicence().has('assets');
  const hasProcurement = useLicence().has('procurement');
  const [replyRequest, setReplyRequest] = useState(0);
  const [replyMode, setReplyMode] = useState<ReplyMode>('reply');
  const questions = item.data?.questions ?? [];
  const money = useMoney(item.data?.currency); // base currency (D-164), named by the item
  const sites = useUnits('sites');
  const siteName = sites.data?.find((u) => u.id === r.site_id)?.name;
  const groups = useUnits('groups');
  const groupName = groups.data?.find((g) => g.id === r.group_id)?.name;
  const mayWithdraw =
    r.approval_status === 'pending' &&
    me !== undefined &&
    [r.requester_id, r.on_behalf_of_id].includes(me);
  const reply = r.conversation_actions.find((a) => a.action === 'reply');
  const hasApprovals = r.approval_status != null && r.approval_status !== 'not_needed';
  // Haider E2: the incident's actions here too (Reply, Assign, Take, the moves, Fulfil in
  // them, the rest under More), through the requests' own routes.
  const queryClient = useQueryClient();
  const wide = useMinWidth(576);
  const reload = () => queryClient.invalidateQueries({ queryKey: serviceRequestKeys.detail(r.id) });
  const catalogue = useServiceRequestCatalogue();
  const act = useServiceRequestAction(r.id);
  const status = useStatusActions(r, catalogue.data, act, 'service-requests');
  const takeRequest = useTakeServiceRequest(r.id);
  const op = (name: string) => r.operations.find((o) => o.action === name);
  const take = useTakeAction(r, op('take'), takeRequest);
  const reasonText = useActionReason();
  const [assigning, setAssigning] = useState(false);
  // R5-UX-13 P3: the panel's values edit in place where the server allows (ADR-047).
  const [assignPreset, setAssignPreset] = useState<
    { groupId?: string | null; technicianId?: string | null } | undefined
  >(undefined);
  // The value that opened the assign dialog gets focus back when it closes (lane C, #959): the
  // dialog's body unmounts, so Ant Design's own return of focus has nothing to go back to.
  const focusAfterAssign = useRef<string | null>(null);
  const updateInline = useUpdateServiceRequest(r.id);
  const assignInline = useAssignServiceRequest(r.id);
  const mayEdit = (field: string) =>
    op('edit')?.allowed === true &&
    !(r.read_only_fields ?? []).includes(field) &&
    !(r.hidden_fields ?? []).includes(field) &&
    !(r.masked_fields ?? []).includes(field);
  const mayAssign = op('assign')?.allowed === true;
  const needsWhy = op('edit')?.reason_mode === 'required';
  // The version after a refetch (a conflict's "keep mine" saves on top of it).
  const reloadVersion = () =>
    reload().then(
      () =>
        queryClient.getQueryData<{ version: number }>(serviceRequestKeys.detail(r.id))?.version ??
        null,
    );
  const [converting, setConverting] = useState(false); // WP-046b S2 (REQ-INC-089)
  // Convert to an incident: open requests, edit here and create there (the server checks).
  const convertAction: RecordAction | null =
    op('edit')?.allowed === true && r.status_category === 'open' && can('incidents.create')
      ? {
          key: 'convert',
          label: t('incidents.convert.action_to_incident'),
          allowed: true,
          testId: 'sr-op-convert',
          onClick: () => {
            setConverting(true);
          },
        }
      : null;
  const assignState = op('assign');
  const assignAction: RecordAction | null =
    assignState === undefined
      ? null
      : {
          key: 'assign',
          label: t('work_item_operation.assign'),
          allowed: assignState.allowed,
          whyNot:
            !assignState.allowed && assignState.reason != null
              ? reasonText(assignState)
              : undefined,
          testId: 'sr-op-assign',
          onClick: () => {
            setAssigning(true);
          },
        };
  // D-154 "E1 follows d": every required task done but nobody on it, so it is not fulfilled
  // by itself; the record says so until someone takes it.
  const tasks = useRequestTasks(r.id);
  const required = (tasks.data?.items ?? []).filter((task) => task.from_plan && task.required);
  const readyToFulfil =
    r.status_category === 'open' &&
    r.technician_id === null &&
    required.length > 0 &&
    required.every((task) => task.status === 'done');
  return (
    <>
      {accessCheck.drawer}
      <RequestCrumbs item={r} />
      <RecordPage
        testId="sr-record"
        alerts={
          <>
            {readyToFulfil && (
              <Alert
                type="warning"
                showIcon
                role="status"
                message={t('requests.ready_to_fulfil')}
                data-testid="sr-ready-to-fulfil"
              />
            )}
            <MovedBanner item={r} kind="service-requests" />
          </>
        }
        header={
          <RecordHeader
            icon={<ShoppingCartOutlined />}
            kind="service_request"
            typeLabel={t('requests.record_type')}
            displayId={r.display_id}
            title={r.subject}
            testIds={{ id: 'sr-display-id', title: 'sr-heading' }}
            tags={
              <>
                {/* The dot chip of the incident and problem headers (QA10V-13). */}
                <StatusTag status={r.status} catalogue={catalogue.data} testId="sr-status" />
                <PriorityTag priority={r.priority} source={r.priority_source} />
                <SlaTag
                  policyId={r.sla_policy_id}
                  dueAt={r.resolution_due_at}
                  state={r.resolution_sla_state}
                  resolvedAt={r.resolved_at}
                  format={dates.format}
                />
              </>
            }
            meta={[
              <span key="by">
                {t('requests.requested_by', { name: personName(r.people, r.requester_id, hidden) })}
              </span>,
              <span key="created">
                {t('incidents.created_on', { date: dates.format(r.created_at) })}
              </span>,
            ]}
          />
        }
        actions={
          <ActionBar
            testId="sr-actions"
            // Two buttons on a phone: the third wrapped "More actions" onto a second line
            // (the visual matrix at 390 px).
            max={wide ? 3 : 2}
            lead={
              mayWithdraw ? (
                <WithdrawButton
                  pending={withdraw.isPending}
                  onWithdraw={() => {
                    withdraw.mutate(
                      { recordId: r.id, version: r.version },
                      { onError: reportError },
                    );
                  }}
                />
              ) : undefined
            }
            actions={([] as RecordAction[]).concat(
              reply === undefined
                ? []
                : [
                    {
                      key: 'reply',
                      label: t('reply_mode.reply'),
                      allowed: reply.allowed,
                      primary: true,
                      rank: 0,
                      onClick: () => {
                        setReplyMode('reply');
                        setReplyRequest((n) => n + 1);
                      },
                      testId: 'sr-reply',
                      // D-155: the record's one Reply, as on incidents.
                      variants: (['reply_all', 'forward'] as const).map((mode) => ({
                        key: mode,
                        label: t(`reply_mode.${mode}`),
                        testId: `sr-${mode}`,
                        onClick: () => {
                          setReplyMode(mode);
                          setReplyRequest((n) => n + 1);
                        },
                      })),
                    },
                  ],
              [assignAction, take.action].filter((a): a is RecordAction => a !== null),
              status.actions,
              convertAction === null ? [] : [convertAction],
              accessCheck.action === null ? [] : [accessCheck.action],
            )}
          />
        }
        panel={
          <PropertiesPanel
            testId="sr-panel"
            sections={[
              // Status and service level at a glance, as on incidents and changes (QA 12-12).
              // A decided approval shows here; pending is the status chip's own words.
              {
                key: 'status',
                title: t('incidents.panel.status'),
                testId: 'sr-panel-status',
                children: (
                  <StatusSlaCard
                    testId="sr"
                    item={r}
                    statusTag={
                      <StatusTag
                        status={r.status}
                        catalogue={catalogue.data}
                        testId="sr-glance-status"
                      />
                    }
                    priorityTag={<PriorityTag priority={r.priority} source={r.priority_source} />}
                    approval={
                      hasApprovals && r.approval_status !== 'pending' ? r.approval_status : null
                    }
                    format={dates.format}
                  />
                ),
              },
              {
                key: 'sla',
                title: t('incidents.panel.sla_details'),
                // Folded under the status card, which shows the countdowns (QA 12-12).
                open: false,
                testId: 'sr-panel-sla',
                children: (
                  <div data-testid="sr-sla-card">
                    <IncidentSla item={r} base="service-requests" />
                  </div>
                ),
              },
              {
                key: 'properties',
                title: t('requests.properties'),
                children: (
                  // One Properties card as on incidents (QA10V-13): the requester first, their
                  // address on hover; no separate person card.
                  <div data-testid="sr-details">
                    <PropertyRow label={t('requests.requester')}>
                      <PersonValue
                        name={personName(r.people, r.requester_id, hidden)}
                        email={r.people[r.requester_id]?.email}
                        testId="sr-requester"
                      />
                    </PropertyRow>
                    {r.on_behalf_of_id !== null && (
                      <PropertyRow label={t('work_item.field.on_behalf_of_id')}>
                        <PersonValue
                          name={personName(r.people, r.on_behalf_of_id, hidden)}
                          email={r.people[r.on_behalf_of_id]?.email}
                        />
                      </PropertyRow>
                    )}
                    {(siteName !== undefined || mayEdit('site_id')) && (
                      <PropertyRow label={t('work_item.field.site_id')}>
                        <InlineField<string | null>
                          field="site_id"
                          label={t('work_item.field.site_id')}
                          value={r.site_id}
                          version={r.version}
                          testIdPrefix="sr-panel"
                          empty={r.site_id === null}
                          needsWhy={needsWhy}
                          save={
                            mayEdit('site_id')
                              ? (changes, version) => updateInline.mutateAsync({ changes, version })
                              : undefined
                          }
                          reload={reloadVersion}
                          conflictLabel={(name) => t(`work_item.field.${name}`)}
                          control={({ value, set, id }) => (
                            <SitePicker
                              id={id}
                              value={value}
                              onChange={set}
                              testId="sr-panel-site-picker"
                              ariaLabel={t('work_item.field.site_id')}
                            />
                          )}
                        >
                          <ChipValue icon={<EnvironmentOutlined />}>{siteName ?? ''}</ChipValue>
                        </InlineField>
                      </PropertyRow>
                    )}
                    <PropertyRow label={t('requests.item')}>
                      {/* While the item loads, a placeholder: never the cart icon with no name
                          beside it (QA 12-14 R4-5). `isLoading`, not `isPending`: a request with
                          no item never fetches, and must not wait forever. */}
                      {item.isLoading ? (
                        <Skeleton.Input active size="small" data-testid="sr-panel-item-loading" />
                      ) : itemName(item.data, locale) === '' ? null : (
                        <ChipValue icon={<ShoppingCartOutlined />} testId="sr-panel-item">
                          {itemName(item.data, locale)}
                        </ChipValue>
                      )}
                    </PropertyRow>
                    {/* A hidden group (ADR-047) stays hidden, assign rights or not (lane B, #959). */}
                    {!(r.hidden_fields ?? []).includes('group_id') &&
                      (groupName !== undefined || mayAssign) && (
                        <PropertyRow label={t('work_item.field.group_id')}>
                          {/* A group move needs a reason and may hand it over (D-053): the value
                            opens the assign dialog, preset. */}
                          {mayAssign ? (
                            <EditableValue
                              label={t('work_item.field.group_id')}
                              testId="sr-panel-edit-group_id"
                              empty={groupName === undefined}
                              onEdit={() => {
                                focusAfterAssign.current = 'sr-panel-edit-group_id';
                                setAssignPreset({ groupId: r.group_id });
                                setAssigning(true);
                              }}
                            >
                              <ChipValue icon={<TeamOutlined />}>{groupName ?? ''}</ChipValue>
                            </EditableValue>
                          ) : (
                            <ChipValue icon={<TeamOutlined />}>{groupName ?? ''}</ChipValue>
                          )}
                        </PropertyRow>
                      )}
                    <PropertyRow label={t('work_item.field.technician_id')}>
                      <InlineField<string | null>
                        field="technician_id"
                        label={t('work_item.field.technician_id')}
                        value={r.technician_id}
                        version={r.version}
                        testIdPrefix="sr-panel"
                        // Within the group, through the assign action (D-154, history and notices
                        // as from the dialog); a hand-over out of reach asks in the dialog.
                        save={
                          mayAssign
                            ? (changes, version) => {
                                const technicianId =
                                  (changes.technician_id as string | null) ?? null;
                                return assignInline
                                  .mutateAsync({ version, groupId: r.group_id, technicianId })
                                  .catch((failure: unknown) => {
                                    if (
                                      failure instanceof ApiError &&
                                      failure.code === 'would_lose_access'
                                    ) {
                                      markHandled(failure);
                                      setAssignPreset({ groupId: r.group_id, technicianId });
                                      setAssigning(true);
                                      throw new HandedOff();
                                    }
                                    throw failure;
                                  });
                              }
                            : undefined
                        }
                        reload={reloadVersion}
                        conflictLabel={(name) => t(`work_item.field.${name}`)}
                        control={({ value, set, id }) => (
                          <TechnicianPicker
                            id={id}
                            base="service-requests"
                            groupId={r.group_id}
                            value={value}
                            onChange={set}
                            current={
                              r.technician_id === null
                                ? null
                                : {
                                    id: r.technician_id,
                                    name: personName(r.people, r.technician_id, hidden),
                                    email: r.people[r.technician_id]?.email ?? null,
                                  }
                            }
                            testId="sr-panel-technician-picker"
                            ariaLabel={t('work_item.field.technician_id')}
                          />
                        )}
                      >
                        <TechnicianValue
                          name={
                            r.technician_id === null
                              ? null
                              : personName(r.people, r.technician_id, hidden)
                          }
                          email={r.technician_id === null ? null : r.people[r.technician_id]?.email}
                          take={take.action}
                          testId="sr-panel-technician"
                        />
                      </InlineField>
                    </PropertyRow>
                    <PropertyRow label={t('incidents.col.updated')}>
                      {dates.format(r.updated_at)}
                    </PropertyRow>
                  </div>
                ),
              },
              // REQ-AST-025: the assets this request is about (the assets feature).
              ...(hasAssets
                ? [
                    {
                      key: 'assets',
                      title: t('assets.link.title'),
                      testId: 'sr-panel-assets',
                      children: (
                        <RecordAssets
                          base="service-requests"
                          recordId={r.id}
                          canEdit={op('edit')?.allowed === true}
                          requesterId={r.on_behalf_of_id ?? r.requester_id}
                        />
                      ),
                    },
                  ]
                : []),
              // BID-035: the vendors and contracts this request concerns (procurement).
              ...(hasProcurement
                ? [
                    {
                      key: 'vendors',
                      title: t('vendor_links.title'),
                      testId: 'sr-panel-vendors',
                      children: (
                        <RecordVendors
                          base="service-requests"
                          recordId={r.id}
                          canEdit={op('edit')?.allowed === true}
                        />
                      ),
                    },
                  ]
                : []),
              ...(hasApprovals
                ? [
                    {
                      key: 'approvals',
                      title: t('requests.approvals'),
                      testId: 'sr-panel-approvals',
                      children: <ApprovalsSummary recordId={r.id} />,
                    },
                  ]
                : []),
            ]}
          />
        }
      >
        {/* WP-047a S5 (REQ-SR-053 AC1): what the request's workflow waits for. */}
        <WorkflowWaitingBanner recordType="service_request" recordId={r.id} />
        <Tabs
          data-testid="sr-tabs"
          destroyOnHidden
          // While it waits for approval it opens on the approvals: the approver's buttons first.
          defaultActiveKey={r.approval_status === 'pending' ? 'approvals' : 'conversation'}
          items={[
            {
              key: 'conversation',
              label: (
                // The incident's rule (Haider E4, C4): the count of what the tab lists, the
                // description with the replies and notes.
                <span data-testid="sr-tab-conversation">
                  {t('incidents.tab.conversation', { count: r.conversation_count + 1 })}
                </span>
              ),
              children: (
                <IncidentConversation
                  item={r}
                  typing={NO_TYPING}
                  replyRequest={replyRequest}
                  replyMode={replyMode}
                  base="service-requests"
                />
              ),
            },
            {
              key: 'details',
              label: <span data-testid="sr-tab-details">{t('requests.item_details')}</span>,
              children: (
                <Descriptions size="small" column={1} data-testid="sr-answers">
                  {/* WP-047a S1: how many, when needed, when expected (REQ-SR-014, -015). */}
                  {r.quantity != null && (
                    <Descriptions.Item label={t('work_item.field.quantity')}>
                      <span data-testid="sr-quantity">{r.quantity}</span>
                    </Descriptions.Item>
                  )}
                  {r.expected_delivery_at != null && (
                    <Descriptions.Item label={t('work_item.field.expected_delivery_at')}>
                      <span data-testid="sr-expected">{dates.format(r.expected_delivery_at)}</span>
                    </Descriptions.Item>
                  )}
                  {/* WP-047b S1 (D-184): the estimate, for whom the server sends it. */}
                  {r.estimated_cost != null && (
                    <Descriptions.Item label={t('work_item.field.estimated_cost')}>
                      <span data-testid="sr-estimate">
                        {r.estimate_period != null && r.estimate_period !== 'once'
                          ? t(`requests.price_per.${r.estimate_period}`, {
                              amount: money(r.estimated_cost) ?? '',
                            })
                          : money(r.estimated_cost)}
                      </span>
                    </Descriptions.Item>
                  )}
                  {/* REQ-CAT-021: what fulfilment charged, frozen then (view_costs only). */}
                  {r.charged_amount != null && (
                    <Descriptions.Item label={t('work_item.field.charged_amount')}>
                      <span data-testid="sr-charged">{money(r.charged_amount)}</span>
                    </Descriptions.Item>
                  )}
                  {r.charge_department_id != null && (
                    <Descriptions.Item label={t('work_item.field.charge_department_id')}>
                      <DepartmentName id={r.charge_department_id} />
                    </Descriptions.Item>
                  )}
                  {r.charge_cost_centre != null && (
                    <Descriptions.Item label={t('work_item.field.charge_cost_centre')}>
                      <bdi>{r.charge_cost_centre}</bdi>
                    </Descriptions.Item>
                  )}
                  {r.needed_by != null && (
                    <Descriptions.Item label={t('work_item.field.needed_by')}>
                      <span data-testid="sr-needed-by">{dates.format(r.needed_by)}</span>
                      {r.needed_earlier && (
                        <Typography.Text type="warning" data-testid="sr-needed-earlier">
                          {' '}
                          · {t('requests.needed_earlier')}
                        </Typography.Text>
                      )}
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
              ),
            },
            ...(hasApprovals
              ? [
                  {
                    key: 'approvals',
                    label: <span data-testid="sr-tab-approvals">{t('requests.approvals')}</span>,
                    children: (
                      <ApprovalsPanel
                        recordId={r.id}
                        questions={questions}
                        hasTechnician={r.technician_id != null}
                      />
                    ),
                  },
                ]
              : []),
            {
              key: 'tasks',
              label: <span data-testid="sr-tab-tasks">{t('requests.tasks')}</span>,
              children: <RequestTasks recordId={r.id} canEdit={can('requests.edit')} />,
            },
            // WP-048b S4d: the workflows running on it (REQ-WF-023); lane A placed it, 2026-11-11.
            ...(can('workflows.run') || can('workflows.manage')
              ? [
                  {
                    key: 'workflows',
                    label: t('workflows.record.tab'),
                    children: <RecordWorkflows recordType="service_request" recordId={r.id} />,
                  },
                ]
              : []),
            // Who approved, assigned, started and closed it (QA P4-07), as on an incident.
            {
              key: 'history',
              label: (
                <span data-testid="sr-tab-history">
                  {t('incidents.tab.history', { count: r.history_count })}
                </span>
              ),
              children: <IncidentHistory id={r.id} base="service-requests" />,
            },
          ]}
        />
      </RecordPage>
      {status.dialogs}
      {take.dialogs}
      <AssignDialog
        item={r}
        open={assigning}
        base="service-requests"
        preset={assignPreset}
        onClose={() => {
          setAssigning(false);
          setAssignPreset(undefined);
          const back = focusAfterAssign.current;
          focusAfterAssign.current = null;
          if (back !== null) {
            window.setTimeout(() => {
              document.querySelector<HTMLElement>(`[data-testid="${back}"]`)?.focus();
            });
          }
        }}
        refresh={reload}
      />
      <ConvertDialog
        kind="service-requests"
        record={r}
        open={converting}
        onClose={() => {
          setConverting(false);
        }}
      />
    </>
  );
}

/** desk / Service requests / SR-3, as on the incident record. */
function RequestCrumbs({ item }: { item: ServiceRequest }) {
  const t = useLabel();
  const { locale } = useAppearance();
  const esm = useEsm();
  const desks = useStructure('desks', esm, true);
  const desk = esm ? desks.data?.find((d) => d.id === item.desk_id) : undefined;
  usePageCrumbs([
    ...(desk ? [{ label: labelled(desk.labels, locale, () => t(`desk.${desk.code}`)) }] : []),
    { label: t('nav.requests'), path: '/requests' },
    { label: item.display_id },
  ]);
  return null;
}
