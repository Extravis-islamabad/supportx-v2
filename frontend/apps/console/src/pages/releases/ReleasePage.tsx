import { useQueryClient } from '@tanstack/react-query';
import { DownOutlined, RocketOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { Button, Card, Dropdown, Flex, Result, Skeleton, Space, Typography } from 'antd';
import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router';

import {
  queryKeys,
  releaseKeys,
  useRelease,
  useReleaseApprovals,
  useReleaseDetails,
  useStagePanel,
  type StageMove,
} from '@supportx/api-client';
import { refreshQueries, useRecordChannel } from '@supportx/realtime';
import {
  StageRail,
  RecordHeader,
  RecordPage,
  ToneTag,
  WriteButton,
  reportError,
  useDateTime,
  useLabel,
  useAccess,
  usePageCrumbs,
  SPACE,
  Tabs,
} from '@supportx/ui';

import { RecordWorkflows, WorkflowFailureBanner } from '../workflows/RecordWorkflows';
import { personName } from '../incidents/labels';

import { EMERGENCY_PATH, stageName, statusName } from './labels';
import { MoveDialog } from './MoveDialog';
import { ReleaseCanceled } from './ReleaseCanceled';
import { ReleaseFailed } from './ReleaseFailed';
import {
  ApprovalsPart,
  DetailsPart,
  DowntimePart,
  PlanPart,
  RolesPart,
  SchedulePart,
  SubReleasesPart,
} from './ReleaseParts';
import { ReleaseChangesPart } from './ReleaseChanges';
import { ReleaseStagesPart } from './ReleaseStages';
import { IncidentTasks, IncidentWorklogs } from '../incidents/IncidentParts';
import { ReleaseProperties } from './ReleaseProperties';
import { useHiddenPersonLabel } from '../../maskedPeople';
import { useAccessCheck } from '../access/AccessCheck';

// Beside "More": the page's 4-action rule (UI pass 2; QA6-REL-01).
const CANCELED = 'closure_canceled';

/**
 * One release (WP-058a s6): its stage rail and the moves offered from where it is (ADR-041 §7),
 * and its parts as tabs. Everything refreshes live on the record channel: a move, a decision, a
 * role or a sub-release's progress (REQ-REL-037 AC3). Disabled moves say why (REQ-WI-010).
 */
export function ReleasePage() {
  const hidden = useHiddenPersonLabel();
  const t = useLabel();
  const { can } = useAccess();
  const { id = '' } = useParams();
  // ADM-024 (C): "Check someone's access" (roles.manage only; lane A's mount, rule 8).
  const accessCheck = useAccessCheck('releases', id);
  const queryClient = useQueryClient();
  const record = useRelease(id);
  // The path in the top bar and the tab's title: Releases › REL-12 (QA6-REL-04).
  usePageCrumbs([
    { label: t('nav.releases'), path: '/releases' },
    ...(record.data ? [{ label: record.data.display_id }] : []),
  ]);
  const panel = useStagePanel(id);
  const approvals = useReleaseApprovals(id);
  const details = useReleaseDetails(id).data;
  const dates = useDateTime();
  const pendingApprovals = (approvals.data?.items ?? []).filter(
    (a) => a.state === 'pending',
  ).length;
  // Only the move's key: the dialog reads the move from the live panel on every render, so a
  // refetch or realtime refresh (a plan written, a field filled) reaches it while it is open.
  const [movingTo, setMovingTo] = useState<string>();
  const [tab, setTab] = useState('details');
  // Its tasks and worklogs live under the shared parts' keys (WP-058b S3).
  const liveKeys = [
    releaseKeys.detail(id),
    queryKeys.incidents.tasks(id),
    queryKeys.incidents.worklogs(id),
  ];
  useRecordChannel(
    'wi',
    id === '' ? undefined : id,
    (m) => {
      if (m.covered === true) return;
      for (const key of liveKeys) refreshQueries(queryClient, key);
    },
    { covers: liveKeys },
  );
  // Once per error, not on every render (lane A's review of #219).
  useEffect(() => {
    if (record.error) reportError(record.error);
  }, [record.error]);
  if (record.isLoading) return <Skeleton active />;
  if (record.data === undefined) {
    return (
      <Result
        status="404"
        title={t('releases.not_found')}
        extra={<Link to="/releases">{t('nav.releases')}</Link>}
      />
    );
  }
  const r = record.data;
  // The record's own operations say whether this person may edit it (as a change's page).
  const mayEdit = r.operations.find((o) => o.action === 'edit')?.allowed === true;
  const moves = panel.data?.moves ?? [];
  const allowed = moves.filter((m) => m.allowed);
  // Canceling ends the release: never beside the positive moves, always in "More" (QA6-REL-01).
  const ending = (m: StageMove) => m.to_status === CANCELED;
  const positive = allowed.filter((m) => !ending(m));
  // D-155: one clear primary action, the next stage ("Move to Planning"); every other move is
  // under "More", so the header keeps one row.
  const next = positive.find((m) => m.to_stage !== r.stage) ?? positive[0];
  const shown = next === undefined ? [] : [next];
  const primary = next?.to_status;
  const overflow = [...positive.filter((m) => m !== next), ...allowed.filter(ending)];
  const unavailable = moves.filter((m) => !m.allowed);
  // Gone from the list (another move landed first): nothing to render, so the dialog closes.
  const moving = moves.find((m) => m.to_status === movingTo && m.allowed);
  // Gone from the loaded panel: clear the key (adjusting state while rendering, as React
  // advises over an effect), so the dialog never reopens by itself if the move comes back.
  if (movingTo !== undefined && panel.data !== undefined && moving === undefined) {
    setMovingTo(undefined);
  }
  // A move reads as an action ("Move to: …"), never as the status it leads to (QA6-REL-02).
  const moveLabel = (m: StageMove) =>
    m.to_stage !== r.stage
      ? t('releases.move.to_stage', { stage: stageName(t, m.to_stage) })
      : t('releases.move.to', { status: statusName(t, m.to_status) });
  const actions = (
    // The same vertical place as the other records' action bars (ActionBar's margin; QA fix-round).
    <Flex
      gap={8}
      wrap
      justify="flex-end"
      data-testid="release-moves"
      style={{ marginBlock: SPACE.xs }}
    >
      {shown.map((m) => {
        const Write = m.to_status === primary ? WriteButton : Button;
        return (
          <Write
            key={m.to_status}
            type={m.to_status === primary ? 'primary' : 'default'}
            data-testid={`move-${m.to_status}`}
            onClick={() => {
              setMovingTo(m.to_status);
            }}
          >
            {moveLabel(m)}
          </Write>
        );
      })}
      {(overflow.length > 0 || unavailable.length > 0) && (
        <Dropdown
          trigger={['click']}
          menu={{
            items: [
              ...overflow.map((m) => ({
                key: m.to_status,
                danger: ending(m),
                label: <span data-testid={`move-${m.to_status}`}>{moveLabel(m)}</span>,
                onClick: () => {
                  setMovingTo(m.to_status);
                },
              })),
              // Moves not possible now, each saying why (REQ-WI-010), out of the way.
              ...(unavailable.length > 0
                ? [
                    {
                      type: 'group' as const,
                      key: 'unavailable',
                      label: t('releases.move.unavailable'),
                      children: unavailable.map((m) => ({
                        key: m.to_status,
                        disabled: true,
                        label: (
                          <span data-testid={`move-${m.to_status}`} aria-disabled="true">
                            {moveLabel(m)}
                            <Typography.Text type="secondary" style={{ display: 'block' }}>
                              {t(`action_reason.${m.reason ?? 'no_permission'}`)}
                            </Typography.Text>
                          </span>
                        ),
                      })),
                    },
                  ]
                : []),
            ],
          }}
        >
          {/* Worded and drawn as every record's menu (QA10V-10: "⋮ More"). */}
          <Button data-testid="release-more">
            {t('layout.more_actions')} <DownOutlined aria-hidden />
          </Button>
        </Dropdown>
      )}
      {accessCheck.button}
      {accessCheck.drawer}
    </Flex>
  );
  return (
    <RecordPage
      testId="release-page"
      header={
        <RecordHeader
          icon={<RocketOutlined />}
          kind="release"
          typeLabel={t('releases.record_type')}
          displayId={r.display_id}
          title={r.subject}
          meta={[
            <span key="people" data-testid="release-people">
              {t('incidents.requested_by', { name: personName(r.people, r.requester_id, hidden) })}
            </span>,
            <span key="created">
              {t('incidents.created_on', { date: dates.format(r.created_at) })}
            </span>,
          ]}
          tags={
            // D-155 A1, as on every record: where it is, its risk and its planned window, then
            // what needs attention (waiting for approval, the emergency path).
            <Space wrap>
              {/* No stage chip: the stage bar below always shows it (QA fix-round D2); the status
                  stays in Properties only, never twice (A1). */}
              {details?.risk && (
                <ToneTag
                  tone={
                    details.risk === 'high'
                      ? 'error'
                      : details.risk === 'medium'
                        ? 'warning'
                        : 'default'
                  }
                  testId="release-risk"
                >
                  {t('releases.risk_chip', { risk: t(`release_risk.${details.risk}`) })}
                </ToneTag>
              )}
              {(Boolean(details?.scheduled_start) || Boolean(details?.scheduled_end)) && (
                <ToneTag tone="default" testId="release-window">
                  {t('releases.window_chip', {
                    start: details?.scheduled_start ? dates.format(details.scheduled_start) : '…',
                    end: details?.scheduled_end ? dates.format(details.scheduled_end) : '…',
                  })}
                </ToneTag>
              )}
              {pendingApprovals > 0 && (
                <ToneTag tone="warning" testId="release-awaiting-approval">
                  {t('releases.awaiting_approval', { count: pendingApprovals })}
                </ToneTag>
              )}
              {r.stage_path === EMERGENCY_PATH && (
                <ToneTag tone="error" icon={<ThunderboltOutlined />} testId="release-emergency">
                  {t('releases.emergency')}
                </ToneTag>
              )}
            </Space>
          }
        />
      }
      actions={actions}
      alerts={
        // The rail has the page's full width, so all nine stages stay readable (QA6-REL-01).
        <Card size="small" data-testid="release-stages">
          {panel.data && <StageRail rail={panel.data.rail} testId="release-rail" />}
        </Card>
      }
      panel={<ReleaseProperties id={r.id} release={r} />}
    >
      {moving && (
        <MoveDialog
          releaseId={r.id}
          version={r.version}
          move={moving}
          onClose={() => {
            setMovingTo(undefined);
          }}
        />
      )}
      {/* A failed deployment: its backout plan and "Mark rolled back" (REQ-REL-053 AC1). */}
      {/* A canceled release offers to unlink the changes still in it (REQ-REL-054). */}
      <ReleaseCanceled id={r.id} status={r.status} />
      <ReleaseFailed
        id={r.id}
        displayId={r.display_id}
        subject={r.subject}
        status={r.status}
        moves={moves}
        onMove={(m) => {
          setMovingTo(m.to_status);
        }}
      />
      {/* A failed workflow step, named on the header with Retry (REQ-REL-021 AC1). */}
      <WorkflowFailureBanner
        recordType="release"
        recordId={r.id}
        onOpen={() => {
          setTab('workflows');
        }}
      />
      <Tabs
        data-testid="release-tabs"
        destroyOnHidden
        activeKey={tab}
        onChange={setTab}
        items={[
          { key: 'details', label: t('releases.tab.details'), children: <DetailsPart id={r.id} /> },
          { key: 'roles', label: t('releases.tab.roles'), children: <RolesPart id={r.id} /> },
          {
            key: 'plan',
            label: t('releases.tab.plan'),
            children: <PlanPart id={r.id} stage={r.stage ?? ''} />,
          },
          {
            key: 'schedule',
            label: t('releases.tab.schedule'),
            children: <SchedulePart id={r.id} />,
          },
          {
            key: 'downtime',
            label: t('releases.tab.downtime'),
            children: <DowntimePart id={r.id} />,
          },
          {
            key: 'approvals',
            label: t('releases.tab.approvals'),
            children: <ApprovalsPart id={r.id} />,
          },
          {
            key: 'stages',
            label: t('releases.tab.stages'),
            children: <ReleaseStagesPart id={r.id} />,
          },
          {
            key: 'tasks',
            label: t('releases.tab.tasks'),
            children: <IncidentTasks item={r} canEdit={mayEdit} base="releases" />,
          },
          {
            key: 'worklogs',
            label: t('releases.tab.worklogs'),
            children: <IncidentWorklogs item={r} canEdit={mayEdit} base="releases" />,
          },
          {
            key: 'sub-releases',
            label: t('releases.tab.sub_releases'),
            children: <SubReleasesPart id={r.id} />,
          },
          {
            key: 'changes',
            label: t('releases.tab.changes'),
            children: <ReleaseChangesPart id={r.id} />,
          },
          // WP-048b S4d: the workflows running on it (REQ-WF-023), for those who run them.
          ...(can('workflows.run') || can('workflows.manage')
            ? [
                {
                  key: 'workflows',
                  label: t('workflows.record.tab'),
                  children: <RecordWorkflows recordType="release" recordId={r.id} />,
                },
              ]
            : []),
        ]}
      />
    </RecordPage>
  );
}
