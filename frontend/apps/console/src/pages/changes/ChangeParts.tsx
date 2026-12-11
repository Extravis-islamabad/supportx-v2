import { PlusOutlined } from '@ant-design/icons';
import {
  Button,
  Col,
  Flex,
  Form,
  Input,
  List,
  Modal,
  Radio,
  Row,
  Select,
  Space,
  Table,
  Typography,
} from 'antd';
import { useState } from 'react';

import {
  useAssessChangeRisk,
  useReapprovalPreview,
  useChangeDetails,
  useChangeRiskQuestionnaire,
  useSetStagedRole,
  useStagedPlan,
  useStagedRoleCandidates,
  useStagedRoles,
  useStagedSchedule,
  useStagedSettings,
  useUpdateChangeDetails,
  useUpdateStagedSchedule,
  useWriteStagedPlan,
  type ChangeDetailsInput,
  type StageChanges,
  type StageSchedule,
} from '@supportx/api-client';
import {
  DateTimeField,
  EmptyText,
  FormFooter,
  FormProblem,
  RichTextField,
  RichTextView,
  ToneTag,
  WriteButton,
  lengthLimit,
  useAppearance,
  useDateTime,
  useFormProblem,
  useLabel,
} from '@supportx/ui';

import { labelled } from '../incidents/labels';
import { listValueName, stageName } from '../staged/labels';
import { RISKS, riskTone } from './labels';

/**
 * The change's own fields (REQ-CHG-005, -011) and its risk (REQ-CHG-056..060): the type and the
 * reason for change from the type's own lists; the risk as the questionnaire scored it, and a
 * person's override, which always says why. Saved with the details' own version (If-Match).
 */
export function DetailsPart({ id }: { id: string }) {
  const t = useLabel();
  const { locale } = useAppearance();
  const details = useChangeDetails(id);
  const settings = useStagedSettings('changes');
  const save = useUpdateChangeDetails();
  const preview = useReapprovalPreview();
  const problem = useFormProblem();
  const [draft, setDraft] = useState<ChangeDetailsInput>({});
  // REQ-CHG-053: a new risk may send approved stages back; say which before saving.
  const [restarts, setRestarts] = useState<StageChanges[]>();
  const d = details.data;
  if (d === undefined) return null;
  const own = (list: string) => (settings.data?.own_lists?.[list] ?? []).filter((v) => !v.disabled);
  const value = <K extends keyof ChangeDetailsInput>(k: K) =>
    (k in draft ? draft[k] : (d as unknown as ChangeDetailsInput)[k]) ?? null;
  const set = (k: keyof ChangeDetailsInput, v: unknown) => {
    setDraft((now) => ({ ...now, [k]: v }));
  };
  const overriding = 'risk_chosen' in draft && draft.risk_chosen !== d.risk_chosen;
  const reason = typeof draft.risk_reason === 'string' ? draft.risk_reason : '';
  const dirty = Object.entries(draft).some(
    ([k, v]) => v !== (d as unknown as Record<string, unknown>)[k],
  );
  const write = () => {
    setRestarts(undefined);
    save.mutate(
      { id, version: d.version, body: draft },
      {
        onSuccess: () => {
          setDraft({});
        },
        onError: (error) => {
          problem.show(error);
        },
      },
    );
  };
  const submit = () => {
    if (!overriding) {
      write();
      return;
    }
    const risk = (draft.risk_chosen ?? d.risk ?? null) as ChangeDetailsInput['risk_chosen'];
    preview.mutate(
      { id, body: { risk } },
      {
        onSuccess: (found) => {
          const back = found.filter((s) => s.changes.some((c) => c.effect === 'restart'));
          if (back.length === 0) write();
          else setRestarts(back);
        },
        onError: (error) => {
          problem.show(error);
        },
      },
    );
  };
  return (
    <Form layout="vertical" data-testid="change-details">
      {restarts && (
        <Modal
          open
          title={t('changes.reapproval.title')}
          okText={t('changes.reapproval.confirm')}
          okButtonProps={{ loading: save.isPending, 'data-testid': 'reapproval-ok' }}
          onOk={write}
          onCancel={() => {
            setRestarts(undefined);
          }}
          destroyOnHidden
        >
          <Flex vertical gap={8} data-testid="reapproval-warning">
            <Typography.Text>{t('changes.reapproval.warning')}</Typography.Text>
            {restarts.map((s) => (
              <Typography.Text key={s.stage} strong>
                {stageName(t, s.stage)}
              </Typography.Text>
            ))}
          </Flex>
        </Modal>
      )}
      <Row gutter={16}>
        {(['change_type', 'change_reason'] as const).map((list) => (
          <Col key={list} xs={24} md={12}>
            <Form.Item label={t(`work_item.field.${list}`)} htmlFor={`change-${list}`}>
              <Select
                id={`change-${list}`}
                allowClear
                value={value(list) ?? undefined}
                onChange={(v: string | undefined) => {
                  set(list, v ?? null);
                }}
                placeholder={t('form.choose')}
                data-testid={`change-${list}`}
                options={own(list).map((v) => ({
                  value: v.code,
                  label: listValueName(t, locale, list, v, v.code),
                }))}
              />
            </Form.Item>
          </Col>
        ))}
      </Row>
      <Row gutter={16}>
        <Col xs={24} md={12}>
          <Form.Item
            label={t('changes.risk.override')}
            htmlFor="change-risk-chosen"
            extra={
              d.risk_score === null || d.risk_score === undefined
                ? t('changes.risk.not_assessed')
                : t('changes.risk.scored', {
                    score: d.risk_score,
                    risk: d.risk ? t(`risk_level.${d.risk}`) : '',
                  })
            }
          >
            <Select
              id="change-risk-chosen"
              allowClear
              value={value('risk_chosen') ?? undefined}
              onChange={(v: string | undefined) => {
                set('risk_chosen', v ?? null);
              }}
              placeholder={t('changes.risk.as_assessed')}
              data-testid="change-risk-chosen"
              options={RISKS.map((r) => ({ value: r, label: t(`risk_level.${r}`) }))}
            />
          </Form.Item>
        </Col>
        {overriding && (
          <Col xs={24} md={12}>
            <Form.Item label={t('staged.risk_reason')} required htmlFor="change-risk-reason">
              <Input
                id="change-risk-reason"
                value={reason}
                onChange={(e) => {
                  set('risk_reason', e.target.value);
                }}
                data-testid="change-risk-reason"
              />
            </Form.Item>
          </Col>
        )}
      </Row>
      <Row gutter={16}>
        <Col xs={24} md={12}>
          {/* REQ-CHG-091: when the post-implementation review is due; its reminder goes once. */}
          <Form.Item label={t('work_item.field.review_due_at')} htmlFor="change-review-due">
            <DateTimeField
              id="change-review-due"
              value={value('review_due_at')}
              onChange={(v) => {
                set('review_due_at', v);
              }}
              testId="change-review-due"
            />
          </Form.Item>
        </Col>
      </Row>
      {Boolean(d.risk_chosen) && Boolean(d.risk_reason) && (
        <Typography.Paragraph type="secondary" data-testid="change-risk-why">
          {t('changes.risk.overridden_because', { reason: d.risk_reason })}
        </Typography.Paragraph>
      )}
      <FormProblem problem={problem} />
      {dirty && (
        <FormFooter
          testId="change-details-footer"
          cancel={
            <Button
              onClick={() => {
                setDraft({});
                problem.clear();
              }}
              data-testid="change-details-cancel"
            >
              {t('actions.cancel')}
            </Button>
          }
          primary={
            <WriteButton
              type="primary"
              disabled={overriding && reason.trim() === ''}
              whyDisabled={t('staged.risk_reason_needed')}
              loading={save.isPending}
              onClick={submit}
              data-testid="change-details-save"
            >
              {t('actions.save')}
            </WriteButton>
          }
        />
      )}
    </Form>
  );
}

/**
 * The risk questionnaire (REQ-CHG-057): one answer per question, the score and its level shown
 * as you answer; the server scores it again and keeps the questionnaire's version. Questions and
 * answers by code (labels `change_risk_question.*`, `change_risk_answer.<question>.<answer>`).
 */
export function RiskPart({ id }: { id: string }) {
  const t = useLabel();
  const questionnaire = useChangeRiskQuestionnaire(id);
  const details = useChangeDetails(id);
  const assess = useAssessChangeRisk();
  const problem = useFormProblem();
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const q = questionnaire.data;
  const d = details.data;
  if (q === undefined || d === undefined) return null;
  const given = { ...((d.risk_answers ?? {}) as Record<string, string>), ...answers };
  const score = q.questions.reduce(
    (sum, question) =>
      sum + (question.answers.find((a) => a.code === given[question.code])?.score ?? 0),
    0,
  );
  const complete = q.questions.every((question) => given[question.code] !== undefined);
  const band = [...q.bands].sort((a, b) => b.low - a.low).find((b) => score >= b.low);
  const changed = Object.keys(answers).length > 0;
  return (
    <Flex vertical gap={16} data-testid="change-risk">
      <Flex gap={8} align="center" wrap>
        <Typography.Text>{t('changes.risk.score', { score })}</Typography.Text>
        {complete && band && (
          <ToneTag tone={riskTone(band.level)} testId="change-risk-level">
            {t('staged.risk_chip', { risk: t(`risk_level.${band.level}`) })}
          </ToneTag>
        )}
      </Flex>
      {q.questions.map((question) => (
        <Form.Item
          key={question.code}
          label={t(`change_risk_question.${question.code}`)}
          colon={false} // the question ends with its own "?" (QA P5-04: it read "?:")
          style={{ marginBottom: 0 }}
        >
          <Radio.Group
            value={given[question.code]}
            onChange={(e) => {
              setAnswers((now) => ({ ...now, [question.code]: String(e.target.value) }));
            }}
            data-testid={`risk-${question.code}`}
            options={question.answers.map((a) => ({
              value: a.code,
              label: t(`change_risk_answer.${question.code}.${a.code}`),
            }))}
          />
        </Form.Item>
      ))}
      <FormProblem problem={problem} />
      <div>
        <WriteButton
          type="primary"
          disabled={!complete || !changed}
          whyDisabled={t(complete ? 'changes.risk.why_unchanged' : 'changes.risk.why_incomplete')}
          loading={assess.isPending}
          onClick={() => {
            assess.mutate(
              { id, version: d.version, answers: given },
              {
                onSuccess: () => {
                  setAnswers({});
                },
                onError: (error) => {
                  problem.show(error);
                },
              },
            );
          }}
          data-testid="change-risk-save"
        >
          {t('changes.risk.save')}
        </WriteButton>
      </div>
    </Flex>
  );
}

function RolePicker({
  id,
  role,
  label,
  version,
  current,
}: {
  id: string;
  role: string;
  label: string;
  version: number;
  current: string | undefined;
}) {
  const t = useLabel();
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState(false);
  const candidates = useStagedRoleCandidates('changes', role, search, open);
  const setRole = useSetStagedRole('changes');
  const problem = useFormProblem();
  return (
    <Space direction="vertical">
      <Select
        showSearch
        allowClear
        filterOption={false}
        style={{ minWidth: 260 }}
        aria-label={label}
        value={current}
        placeholder={t('staged.roles.nobody')}
        onOpenChange={setOpen}
        onSearch={setSearch}
        loading={candidates.isFetching}
        data-testid={`role-${role}`}
        options={(candidates.data ?? []).map((p) => ({ value: p.id, label: p.name }))}
        onChange={(user: string | undefined) => {
          setRole.mutate(
            { id, role, version, userIds: user === undefined ? [] : [user] },
            {
              onError: (error) => {
                problem.show(error);
              },
            },
          );
        }}
      />
      <FormProblem problem={problem} />
    </Space>
  );
}

/**
 * A role held by several (change manager, implementer, reviewer): its people picked here,
 * its groups kept as they are. Only shown as text before, so nobody could name a change
 * manager to approve the plan (QA P5-05).
 */
function RoleHoldersPicker({
  id,
  role,
  label,
  version,
  users,
  groups,
  people,
}: {
  id: string;
  role: string;
  label: string;
  version: number;
  users: string[];
  groups: string[];
  people: Record<string, string>;
}) {
  const t = useLabel();
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState(false);
  const candidates = useStagedRoleCandidates('changes', role, search, open);
  const setRole = useSetStagedRole('changes');
  const problem = useFormProblem();
  // The holders by name even before the candidates load, so a tag never shows an ID.
  const options = new Map(users.map((u) => [u, people[u] ?? t('staged.roles.someone')]));
  for (const p of candidates.data ?? []) options.set(p.id, p.name);
  return (
    <Space direction="vertical">
      <Select
        mode="multiple"
        showSearch
        filterOption={false}
        style={{ minWidth: 260 }}
        aria-label={label}
        value={users}
        placeholder={t('staged.roles.nobody')}
        onOpenChange={setOpen}
        onSearch={setSearch}
        loading={candidates.isFetching}
        data-testid={`role-${role}`}
        options={[...options].map(([value, name]) => ({ value, label: name }))}
        onChange={(next: string[]) => {
          setRole.mutate(
            { id, role, version, userIds: next, groupIds: groups },
            {
              onError: (error) => {
                problem.show(error);
              },
            },
          );
        }}
      />
      <FormProblem problem={problem} />
    </Space>
  );
}

/** The change's roles (REQ-CHG-034): each role and its holders; pickers offer only the eligible. */
export function RolesPart({ id }: { id: string }) {
  const t = useLabel();
  const { locale } = useAppearance();
  const roles = useStagedRoles('changes', id);
  const view = roles.data;
  if (view === undefined) return null;
  return (
    <List
      data-testid="change-roles"
      locale={{ emptyText: <EmptyText>{t('staged.roles.none')}</EmptyText> }}
      dataSource={view.roles.filter((r) => !r.disabled || r.user_ids.length > 0)}
      renderItem={(r) => {
        const name = labelled(r.labels, locale, () => t(`work_item_role.${r.code}`));
        return (
          <List.Item key={r.code} data-testid={`change-role-${r.code}`}>
            <List.Item.Meta
              title={name}
              description={
                r.group_ids.length > 0
                  ? t('staged.roles.groups', { count: r.group_ids.length })
                  : undefined
              }
            />
            {r.from_record ? (
              // The record's own field holds it (QA-2026-11-11 F-02): shown, changed in the panel.
              <Typography.Text data-testid={`change-role-${r.code}-holder`}>
                {r.user_ids[0] !== undefined
                  ? (view.people[r.user_ids[0]] ?? '')
                  : t('staged.roles.nobody')}{' '}
                <Typography.Text type="secondary">
                  ({t('staged.roles.from_record')})
                </Typography.Text>
              </Typography.Text>
            ) : r.single ? (
              <RolePicker
                id={id}
                role={r.code}
                label={name}
                version={view.version}
                current={r.user_ids[0]}
              />
            ) : (
              <RoleHoldersPicker
                id={id}
                role={r.code}
                label={name}
                version={view.version}
                users={r.user_ids}
                groups={r.group_ids}
                people={view.people}
              />
            )}
          </List.Item>
        );
      }}
    />
  );
}

function PlanSectionEditor({
  id,
  section,
  content,
  version,
  startEditing = false,
  onClose,
}: {
  id: string;
  section: string;
  content: string | null;
  version: number;
  startEditing?: boolean;
  onClose?: () => void;
}) {
  const t = useLabel();
  const write = useWriteStagedPlan('changes');
  const problem = useFormProblem();
  const [draft, setDraft] = useState<string | null>(null);
  const [editing, setEditing] = useState(startEditing);
  const label = t(`plan_section.${section}`);
  if (!editing) {
    return (
      <Space direction="vertical" style={{ width: '100%' }} data-testid={`plan-${section}`}>
        <Typography.Title level={5}>{label}</Typography.Title>
        {content ? (
          <RichTextView html={content} />
        ) : (
          <Typography.Text type="secondary">{t('staged.plan.empty')}</Typography.Text>
        )}
        <Button
          size="small"
          onClick={() => {
            setEditing(true);
          }}
          data-testid={`plan-${section}-edit`}
        >
          {t('actions.edit')}
        </Button>
      </Space>
    );
  }
  const close = () => {
    setEditing(false);
    setDraft(null);
    onClose?.();
  };
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Typography.Title level={5}>{label}</Typography.Title>
      <RichTextField
        label={label}
        value={draft ?? content}
        onChange={setDraft}
        testId={`plan-${section}-editor`}
      />
      <FormProblem problem={problem} />
      <Space>
        <WriteButton
          size="small"
          loading={write.isPending}
          onClick={() => {
            write.mutate(
              { id, section, version, content: draft ?? content },
              {
                onSuccess: close,
                onError: (error) => {
                  problem.show(error);
                },
              },
            );
          }}
          data-testid={`plan-${section}-save`}
        >
          {t('actions.save')}
        </WriteButton>
        <Button size="small" onClick={close}>
          {t('actions.cancel')}
        </Button>
      </Space>
    </Space>
  );
}

/**
 * The plans (REQ-CHG-013, -016, -017): impact, roll-out, backout and test, each with its own
 * version so editors never clash. A written one reads with its Edit; the empty ones are one
 * compact "Add …" list (D-155). The backout plan is needed before the plan goes for approval.
 */
export function PlanPart({ id }: { id: string }) {
  const t = useLabel();
  const sections = useStagedPlan('changes', id);
  const [adding, setAdding] = useState<string | null>(null);
  const all = sections.data ?? [];
  const written = all.filter((s) => Boolean(s.content) || s.section === adding);
  const empty = all.filter((s) => !s.content && s.section !== adding);
  return (
    <Flex vertical gap={24} data-testid="change-plan">
      {written.map((s) => (
        <PlanSectionEditor
          key={s.section}
          id={id}
          section={s.section}
          content={s.content}
          version={s.version}
          startEditing={s.section === adding}
          onClose={() => {
            setAdding(null);
          }}
        />
      ))}
      {empty.length > 0 && (
        <Flex vertical gap={4} align="flex-start" data-testid="change-plan-add">
          {written.length === 0 && (
            <Typography.Text type="secondary">{t('staged.plan.none_yet')}</Typography.Text>
          )}
          {empty.map((s) => (
            <WriteButton
              key={s.section}
              type="link"
              icon={<PlusOutlined aria-hidden />}
              style={{ paddingInline: 0 }}
              onClick={() => {
                setAdding(s.section);
              }}
              data-testid={`plan-${s.section}-add`}
            >
              {t(`plan_section_add.${s.section}`)}
            </WriteButton>
          ))}
        </Flex>
      )}
    </Flex>
  );
}

// The outcomes each stage records (REQ-CHG-031, -032; domain/changes.py STAGE_OUTCOMES).
const OUTCOMES: Record<string, readonly string[]> = {
  implementation: ['successful', 'successful_with_issues', 'backed_out', 'failed'],
  acceptance_testing: ['passed', 'failed'],
  deployment: ['passed', 'failed', 'partly_done'],
  review: ['successful', 'successful_with_issues', 'failed'],
};

function OutcomeSelect({ id, row }: { id: string; row: StageSchedule }) {
  const t = useLabel();
  const update = useUpdateStagedSchedule('changes');
  const problem = useFormProblem();
  return (
    <Space direction="vertical">
      <Select
        allowClear
        style={{ minWidth: 220 }}
        aria-label={t('staged.schedule.outcome_of', { stage: stageName(t, row.stage) })}
        value={row.outcome}
        data-testid={`outcome-${row.stage}`}
        options={(OUTCOMES[row.stage] ?? []).map((c) => ({
          value: c,
          label: t(`stage_outcome.${c}`),
        }))}
        onChange={(outcome: string | undefined) => {
          update.mutate(
            {
              id,
              stage: row.stage,
              version: row.version,
              body: { outcome: (outcome ?? null) as StageSchedule['outcome'] },
            },
            {
              onError: (error) => {
                problem.show(error);
              },
            },
          );
        }}
      />
      <FormProblem problem={problem} />
    </Space>
  );
}

/**
 * Each stage's planned and actual dates and its outcome (REQ-CHG-017, -031, -032): the engine
 * sets the actual dates; a stage that records an outcome takes it here, as implementing one
 * needs it before it completes. Planning the windows and the calendar come with WP-045c.
 */
export function SchedulePart({ id, canEdit = false }: { id: string; canEdit?: boolean }) {
  const t = useLabel();
  const { format } = useDateTime();
  const schedule = useStagedSchedule('changes', id);
  const [correcting, setCorrecting] = useState<StageSchedule | null>(null);
  const when = (value: string | null | undefined) => (value ? format(value) : '');
  return (
    <div
      role="region"
      aria-label={t('staged.tab.schedule')}
      tabIndex={0}
      style={{ overflowX: 'auto' }}
    >
      <Table<StageSchedule>
        rowKey="stage"
        size="small"
        pagination={false}
        data-testid="change-schedule"
        dataSource={schedule.data ?? []}
        columns={[
          {
            key: 'stage',
            title: t('work_item.field.stage'),
            render: (_, r) => stageName(t, r.stage),
          },
          {
            key: 'planned',
            title: t('staged.schedule.planned'),
            render: (_, r) =>
              [when(r.scheduled_start), when(r.scheduled_end)].filter(Boolean).join(' – '),
          },
          {
            key: 'actual',
            title: t('staged.schedule.actual'),
            render: (_, r) =>
              [when(r.actual_start), when(r.actual_end)].filter(Boolean).join(' – '),
          },
          {
            key: 'outcome',
            title: t('staged.schedule.outcome'),
            render: (_, r) => (r.stage in OUTCOMES ? <OutcomeSelect id={id} row={r} /> : null),
          },
          {
            key: 'correct',
            title: '',
            // REQ-CHG-016 AC2: the engine's actual times, corrected with a reason (history and
            // the audit log keep it). Only once a stage has started.
            render: (_, r) =>
              canEdit && r.actual_start != null ? (
                <Button
                  size="small"
                  onClick={() => {
                    setCorrecting(r);
                  }}
                  data-testid={`change-schedule-correct-${r.stage}`}
                >
                  {t('changes.schedule.correct')}
                </Button>
              ) : null,
          },
        ]}
      />
      {correcting !== null && (
        <CorrectTimes
          id={id}
          row={correcting}
          onClose={() => {
            setCorrecting(null);
          }}
        />
      )}
    </div>
  );
}

/** Correct a stage's actual start and end (REQ-CHG-016 AC2): a reason is required, If-Match. */
function CorrectTimes({
  id,
  row,
  onClose,
}: {
  id: string;
  row: StageSchedule;
  onClose: () => void;
}) {
  const t = useLabel();
  const update = useUpdateStagedSchedule('changes');
  const problem = useFormProblem();
  const [start, setStart] = useState<string | null>(row.actual_start ?? null);
  const [end, setEnd] = useState<string | null>(row.actual_end ?? null);
  const [reason, setReason] = useState('');
  const changed = start !== (row.actual_start ?? null) || end !== (row.actual_end ?? null);
  // Lane C: say so before saving; the server refuses an end before the start as well.
  const backwards = start !== null && end !== null && Date.parse(end) < Date.parse(start);
  const save = () => {
    problem.clear();
    const body: { actual_start?: string | null; actual_end?: string | null; reason: string } = {
      reason: reason.trim(),
    };
    if (start !== (row.actual_start ?? null)) body.actual_start = start;
    if (end !== (row.actual_end ?? null)) body.actual_end = end;
    update.mutate(
      { id, stage: row.stage, version: row.version, body },
      { onSuccess: onClose, onError: problem.show },
    );
  };
  return (
    <Modal
      open
      title={t('changes.schedule.correct_title', { stage: stageName(t, row.stage) })}
      onCancel={onClose}
      okText={t('actions.save')}
      okButtonProps={{
        disabled: !changed || backwards || reason.trim() === '',
        loading: update.isPending,
        'data-testid': 'change-schedule-correct-save',
      }}
      onOk={save}
      data-testid="change-schedule-correct"
    >
      <Form layout="vertical">
        <FormProblem problem={problem} />
        <Form.Item label={t('changes.schedule.actual_start')}>
          <DateTimeField value={start} onChange={setStart} testId="change-schedule-actual-start" />
        </Form.Item>
        <Form.Item
          label={t('changes.schedule.actual_end')}
          validateStatus={backwards ? 'error' : undefined}
          help={backwards ? t('changes.schedule.end_before_start') : undefined}
        >
          <DateTimeField value={end} onChange={setEnd} testId="change-schedule-actual-end" />
        </Form.Item>
        <Form.Item label={t('changes.schedule.reason')} required>
          <Input.TextArea
            value={reason}
            onChange={(event) => {
              setReason(event.target.value);
            }}
            count={lengthLimit(500)}
            autoSize={{ minRows: 2 }}
            data-testid="change-schedule-correct-reason"
          />
        </Form.Item>
      </Form>
    </Modal>
  );
}
