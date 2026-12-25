import { CloseOutlined } from '@ant-design/icons';
import { Alert, App, Button, Flex, List, Modal, Select, Skeleton, Typography } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router';

import {
  ApiError,
  useLinkIncident,
  useMergeProblem,
  useProblemLinks,
  useRelatedProblem,
  useSimilarProblems,
  useUnlinkIncident,
  type Problem,
  type ProblemLink,
} from '@supportx/api-client';
import { EmptyText, markHandled, reportError, useLabel, WriteButton } from '@supportx/ui';

import { IncidentPicker } from '../incidents/IncidentPicker';

import { useDebounced } from '../../useDebounced';
import { RELEASE_RELATIONS } from './releaseLinks';

function Other({ link, hidden }: { link: ProblemLink; hidden: string }) {
  if (link.other_id === null) return <>{hidden}</>;
  const path =
    link.other_type === 'incident'
      ? 'incidents'
      : link.other_type === 'release'
        ? 'releases'
        : link.other_type === 'change'
          ? 'changes' // VMQA-50: a change raised from the problem
          : 'problems';
  return (
    <Link to={`/${path}/${link.other_id}`}>
      <strong dir="ltr">{link.other_display_id}</strong> <bdi dir="auto">{link.other_subject}</bdi>
    </Link>
  );
}

/**
 * The incidents this problem causes (REQ-PRB-043): each can be unlinked, and an existing one
 * linked (QA P5-01: only a new problem from an incident could gain one). The server checks the
 * incident's edit right, so both are offered with the problem's edit right and a refusal
 * explains itself.
 */
export function CausedIncidents({ id, canEdit }: { id: string; canEdit: boolean }) {
  const t = useLabel();
  const { modal } = App.useApp();
  const links = useProblemLinks(id);
  const unlink = useUnlinkIncident(id);
  const rows = (links.data ?? []).filter((l) => l.relation === 'causes');
  if (links.isLoading) return <Skeleton active paragraph={{ rows: 2 }} />;
  return (
    <Flex vertical gap={8}>
      {rows.length === 0 ? (
        <EmptyText>{t('problems.no_incidents')}</EmptyText>
      ) : (
        <List
          size="small"
          dataSource={rows}
          data-testid="prb-incidents"
          renderItem={(link) => (
            <List.Item
              actions={
                canEdit && link.other_id !== null
                  ? [
                      <Button
                        key="unlink"
                        size="small"
                        type="text"
                        icon={<CloseOutlined />}
                        aria-label={t('problems.unlink', { id: link.other_display_id ?? '' })}
                        data-testid={`prb-unlink-${link.other_display_id ?? ''}`}
                        onClick={() => {
                          const other = link.other_id;
                          if (other === null) return;
                          // Asked first (QA P5-03): one click removed it with no word.
                          void modal.confirm({
                            title: t('problems.unlink_confirm', {
                              id: link.other_display_id ?? '',
                            }),
                            content: t('problems.unlink_confirm_body'),
                            okText: t('problems.unlink_ok'),
                            okButtonProps: { danger: true },
                            cancelText: t('actions.cancel'),
                            onOk: () => {
                              unlink.mutate(other, { onError: reportError });
                            },
                          });
                        }}
                      />,
                    ]
                  : []
              }
            >
              <Other link={link} hidden={t('problems.hidden_incident')} />
            </List.Item>
          )}
        />
      )}
      {canEdit && <LinkIncident id={id} />}
    </Flex>
  );
}

/** Link an incident that already exists; one caused by another problem moves only if asked. */
function LinkIncident({ id }: { id: string }) {
  const t = useLabel();
  const { modal } = App.useApp();
  const link = useLinkIncident(id);
  const [picked, setPicked] = useState<string | null>(null);
  const send = (incidentId: string, move: boolean) => {
    link.mutate(
      { incidentId, move },
      {
        onSuccess: () => {
          setPicked(null);
        },
        onError: (error) => {
          if (error instanceof ApiError && error.code === 'incident_has_problem' && !move) {
            markHandled(error);
            void modal.confirm({
              title: t('problems.link_incident.move_title'),
              content: t('errors.incident_has_problem', error.params),
              okText: t('problems.link_incident.move'),
              cancelText: t('actions.cancel'),
              onOk: () => {
                send(incidentId, true);
              },
              onCancel: () => {
                setPicked(null);
              },
            });
            return;
          }
          setPicked(null);
          reportError(error);
        },
      },
    );
  };
  return (
    <IncidentPicker
      value={picked}
      onChange={(next) => {
        setPicked(next);
        if (next !== null) send(next, false);
      }}
      testId="prb-link-incident"
      ariaLabel={t('problems.link_incident.label')}
    />
  );
}

/**
 * The releases this problem came from (a failed release's "Create problem") or started; the
 * release page lists the other side. Read-only here: the release's flow owns these links.
 */
export function ProblemReleases({ id }: { id: string }) {
  const t = useLabel();
  const links = useProblemLinks(id);
  const rows = (links.data ?? []).filter((l) => RELEASE_RELATIONS.has(l.relation));
  return (
    <List
      size="small"
      dataSource={rows}
      data-testid="prb-releases"
      renderItem={(link) => (
        <List.Item>
          <Flex gap={8} wrap align="center">
            <Typography.Text type="secondary">
              {t(`link_relation.${link.relation}`)}
            </Typography.Text>
            <Other link={link} hidden={t('problems.releases.hidden')} />
          </Flex>
        </List.Item>
      )}
    />
  );
}

/** Changes raised from this problem (VMQA-50; REQ-CHG-002 AC1): its fix, linked both ways. */
export function ProblemChanges({ id }: { id: string }) {
  const t = useLabel();
  const links = useProblemLinks(id);
  const rows = (links.data ?? []).filter((l) => l.relation === 'change_raised');
  return (
    <List
      size="small"
      dataSource={rows}
      data-testid="prb-changes"
      renderItem={(link) => (
        <List.Item>
          <Other link={link} hidden={t('problems.changes.hidden')} />
        </List.Item>
      )}
    />
  );
}

/** Pick an open problem by its words (the similar-problems search: visible, open ones only). */
export function ProblemPicker({
  exclude,
  onPick,
  label,
  testId,
  value = null,
}: {
  exclude: string[];
  onPick: (id: string) => void;
  label: string;
  testId: string;
  /** The pick to show; null (the default) clears the box after each pick. */
  value?: string | null;
}) {
  const [search, setSearch] = useState('');
  const found = useSimilarProblems(useDebounced(search, 300));
  return (
    <Select
      showSearch
      filterOption={false}
      value={value}
      placeholder={label}
      aria-label={label}
      onSearch={setSearch}
      onChange={onPick}
      loading={found.isFetching}
      style={{ width: '100%' }}
      options={(found.data ?? [])
        .filter((p) => !exclude.includes(p.id))
        .map((p) => ({ value: p.id, label: `${p.display_id} ${p.subject}` }))}
      data-testid={testId}
    />
  );
}

/** Related problems (REQ-PRB-045): shown on both, added and removed here. */
export function RelatedProblems({ id, canEdit }: { id: string; canEdit: boolean }) {
  const t = useLabel();
  const { modal } = App.useApp();
  const links = useProblemLinks(id);
  const change = useRelatedProblem(id);
  const rows = (links.data ?? []).filter(
    (l) => l.relation === 'related' && (l.other_type === 'problem' || l.other_id === null),
  );
  if (links.isLoading) return <Skeleton active paragraph={{ rows: 1 }} />;
  return (
    <Flex vertical gap={8} data-testid="prb-related">
      {rows.length === 0 && (
        <Typography.Text type="secondary">{t('problems.related.none')}</Typography.Text>
      )}
      {rows.map((link) => (
        <Flex key={link.id} justify="space-between" align="center" gap={8}>
          <Other link={link} hidden={t('problems.related.hidden')} />
          {canEdit && (
            <Button
              size="small"
              type="text"
              icon={<CloseOutlined />}
              aria-label={t('problems.related.remove', { id: link.other_display_id ?? '' })}
              data-testid={`prb-related-remove-${link.other_display_id ?? ''}`}
              onClick={() => {
                // Asked first (QA P5-03).
                void modal.confirm({
                  title: t('problems.related.remove_confirm', { id: link.other_display_id ?? '' }),
                  content: t('problems.related.remove_confirm_body'),
                  okText: t('problems.unlink_ok'),
                  okButtonProps: { danger: true },
                  cancelText: t('actions.cancel'),
                  onOk: () => {
                    change.mutate(
                      { remove: link.id, version: link.version },
                      { onError: reportError },
                    );
                  },
                });
              }}
            />
          )}
        </Flex>
      ))}
      {canEdit && (
        <ProblemPicker
          exclude={[id, ...rows.flatMap((l) => (l.other_id === null ? [] : [l.other_id]))]}
          label={t('problems.related.add')}
          testId="prb-related-add"
          onPick={(other) => {
            change.mutate({ add: other }, { onError: reportError });
          }}
        />
      )}
    </Flex>
  );
}

/** Choose the problem to merge into, then confirm (REQ-PRB-046). */
export function MergeDialog({
  item,
  open,
  onClose,
}: {
  item: Problem;
  open: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const merge = useMergeProblem(item.id);
  const [into, setInto] = useState<string | null>(null);
  return (
    <Modal
      open={open}
      title={t('problems.merge.title', { id: item.display_id })}
      onCancel={onClose}
      destroyOnHidden
      okText={t('problems.merge.confirm')}
      okButtonProps={{ disabled: into === null, loading: merge.isPending }}
      onOk={() => {
        if (into === null) return;
        merge.mutate(
          { into, version: item.version },
          {
            onSuccess: onClose,
            onError: reportError,
          },
        );
      }}
    >
      <Flex vertical gap={12} data-testid="prb-merge-dialog">
        <Typography.Paragraph style={{ margin: 0 }}>
          {t('problems.merge.explain')}
        </Typography.Paragraph>
        <ProblemPicker
          exclude={[item.id]}
          label={t('problems.merge.into')}
          testId="prb-merge-into"
          onPick={setInto}
        />
      </Flex>
    </Modal>
  );
}

/** A merged problem says where it went, with an undo while it is still merged. */
export function MergedBanner({ item }: { item: Problem }) {
  const t = useLabel();
  const links = useProblemLinks(item.id);
  const merge = useMergeProblem(item.id);
  if (item.status !== 'merged') return null;
  const into = (links.data ?? []).find((l) => l.relation === 'merged_into');
  const canEdit = item.operations.find((o) => o.action === 'edit')?.allowed === true;
  return (
    <Alert
      type="info"
      showIcon
      data-testid="prb-merged"
      message={
        into === undefined ? (
          t('problems.merge.merged')
        ) : (
          <span>
            {t('problems.merge.merged_into')}{' '}
            <Other link={into} hidden={t('problems.related.hidden')} />
          </span>
        )
      }
      action={
        canEdit ? (
          <WriteButton
            size="small"
            loading={merge.isPending}
            data-testid="prb-undo-merge"
            onClick={() => {
              merge.mutate({ undo: true, version: item.version }, { onError: reportError });
            }}
          >
            {t('problems.merge.undo')}
          </WriteButton>
        ) : undefined
      }
    />
  );
}
