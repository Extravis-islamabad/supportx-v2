import { Alert, Button, Flex, Input, List, Select, Tag, Typography } from 'antd';
import { useState } from 'react';

import { useStructure, useTestAssignment, type AssignmentTest } from '@supportx/api-client';
import { Drawer, FormProblem, useFormProblem, useLabel } from '@supportx/ui';

import { useAutomationType } from './automationTypes';

// REQ-ASG-015 AC2: what a save would route and assign for sample values, and why: the routing
// rules checked, the group, and each member with the reason they were or were not picked.
// The server runs the same live steps as a save and writes nothing.

const PRIORITIES = ['p1', 'p2', 'p3', 'p4'] as const;

export function AssignmentTestButton() {
  const t = useLabel();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button
        onClick={() => {
          setOpen(true);
        }}
        data-testid="assignment-test-open"
      >
        {t('automation.test.open')}
      </Button>
      {open && (
        <AssignmentTestDrawer
          onClose={() => {
            setOpen(false);
          }}
        />
      )}
    </>
  );
}

function AssignmentTestDrawer({ onClose }: { onClose: () => void }) {
  const t = useLabel();
  const type = useAutomationType();
  const test = useTestAssignment(type);
  const problem = useFormProblem();
  const sites = useStructure('sites');
  const [subject, setSubject] = useState('');
  const [priority, setPriority] = useState<string>('p3');
  const [site, setSite] = useState<string>();
  const run = () => {
    problem.clear();
    const values: Record<string, unknown> = { subject, priority };
    if (site !== undefined) values.site_id = site;
    test.mutate(values, { onError: problem.show });
  };
  return (
    <Drawer
      open
      onClose={onClose}
      title={t('automation.test.title')}
      width={560}
      data-testid="assignment-test"
    >
      <Flex vertical gap={12}>
        <Typography.Text type="secondary">{t('automation.test.help')}</Typography.Text>
        <FormProblem problem={problem} />
        <Input
          value={subject}
          onChange={(event) => {
            setSubject(event.target.value);
          }}
          aria-label={t('work_item.field.subject')}
          placeholder={t('work_item.field.subject')}
          data-testid="assignment-test-subject"
        />
        <Select<string>
          value={priority}
          onChange={setPriority}
          aria-label={t('work_item.field.priority')}
          options={PRIORITIES.map((p) => ({ value: p, label: t(`priority.${p}`) }))}
          data-testid="assignment-test-priority"
        />
        <Select<string>
          allowClear
          value={site}
          onChange={setSite}
          placeholder={t('work_item.field.site_id')}
          aria-label={t('work_item.field.site_id')}
          options={(sites.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
          data-testid="assignment-test-site"
        />
        <Flex>
          <Button
            type="primary"
            loading={test.isPending}
            onClick={run}
            data-testid="assignment-test-run"
          >
            {t('automation.test.run')}
          </Button>
        </Flex>
        {test.data !== undefined && <TestResult result={test.data} />}
      </Flex>
    </Drawer>
  );
}

function TestResult({ result }: { result: AssignmentTest }) {
  const t = useLabel();
  const groups = useStructure('groups');
  const groupName = groups.data?.find((g) => g.id === result.group_id)?.name;
  const name = (id: string | null | undefined) =>
    id ? (result.people[id]?.display_name ?? t('automation.someone')) : '';
  return (
    <Flex vertical gap={10} data-testid="assignment-test-result">
      <Alert type="info" showIcon message={t('automation.test.nothing_saved')} />
      <Typography.Text data-testid="assignment-test-group">
        {t('automation.test.group')}: <bdi>{groupName ?? '—'}</bdi>
      </Typography.Text>
      <Typography.Text data-testid="assignment-test-technician">
        {t('automation.test.technician')}:{' '}
        {result.assignment_skipped !== null ? (
          t(`assignment_skipped.${result.assignment_skipped}`)
        ) : result.technician_id !== null ? (
          <bdi>{name(result.technician_id)}</bdi>
        ) : result.assignment_reason !== null ? (
          t(`assignment_reason.${result.assignment_reason}`)
        ) : (
          '—'
        )}
      </Typography.Text>
      {result.rules_checked.length > 0 && (
        <Flex vertical gap={4} data-testid="assignment-test-rules">
          <Typography.Text type="secondary">{t('automation.test.rules')}</Typography.Text>
          {result.rules_checked.map((r) => (
            <Tag key={r.rule_id}>{t(`routing_rule_check.${r.outcome}`)}</Tag>
          ))}
        </Flex>
      )}
      {result.candidates.length > 0 && (
        <Flex vertical gap={4}>
          <Typography.Text type="secondary">
            {t('automation.test.considered')} · {t('automation.test.considered_note')}
          </Typography.Text>
          <List
            size="small"
            dataSource={result.candidates}
            rowKey="user_id"
            data-testid="assignment-test-candidates"
            renderItem={(c) => (
              <List.Item data-testid={`assignment-test-candidate-${c.user_id}`}>
                <Flex gap={8} align="center" wrap>
                  <bdi>{name(c.user_id)}</bdi>
                  <Tag color={c.outcome === 'picked' ? 'green' : 'default'}>
                    {t(`assignment_candidate.${c.outcome}`)}
                  </Tag>
                  <Typography.Text type="secondary">
                    {t('automation.test.load', { load: c.load, count: c.open_count })}
                  </Typography.Text>
                </Flex>
              </List.Item>
            )}
          />
        </Flex>
      )}
    </Flex>
  );
}
