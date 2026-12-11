import { Alert, Button, Flex, Input, Segmented, Select, Tag, Typography } from 'antd';
import { useMemo, useState } from 'react';

import { useStructure, useTestSlaPolicy, type SlaPolicyTest } from '@supportx/api-client';
import {
  DateTimeField,
  Drawer,
  FormProblem,
  useAppearance,
  useDateTime,
  useFormProblem,
  useLabel,
  zoneName,
} from '@supportx/ui';

// REQ-SLA-032: test which SLA would apply. An existing record or sample values, from a start;
// the policy, why, the earlier ones checked (AC2), and the due dates and escalation times in the
// calendar's own zone (AC1). The server makes the same choice a save does and saves nothing (AC3).

const PRIORITIES = ['p1', 'p2', 'p3', 'p4'] as const;
type Mode = 'record' | 'sample';

export function PolicyTestDrawer({
  recordType,
  open,
  onClose,
}: {
  recordType: string;
  open: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const { intlLocale } = useAppearance();
  const { zone: myZone } = useDateTime();
  const test = useTestSlaPolicy(recordType);
  const problem = useFormProblem();
  const sites = useStructure('sites', open);
  const groups = useStructure('groups', open);
  const [mode, setMode] = useState<Mode>('sample');
  const [record, setRecord] = useState('');
  const [priority, setPriority] = useState<string>('p1');
  const [site, setSite] = useState<string>();
  const [group, setGroup] = useState<string>();
  const [start, setStart] = useState<string | null>(null); // null: now
  const body = useMemo(() => {
    const values: Record<string, string> = { priority };
    if (site !== undefined) values.site_id = site;
    if (group !== undefined) values.group_id = group;
    return mode === 'record' ? { record: record.trim(), start } : { values, start };
  }, [mode, record, priority, site, group, start]);
  // A result is shown only for the inputs it was run with (derived, as in #842's preview): a
  // changed input hides it until the next test, so an old answer never reads as the new one.
  const [ranWith, setRanWith] = useState<typeof body>();
  const run = () => {
    problem.clear();
    setRanWith(body);
    test.mutate(body, { onError: problem.show });
  };
  const current = ranWith === body && test.variables === body ? test.data : undefined;
  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={t('sla.test.title')}
      width={560}
      data-testid="sla-test-drawer"
    >
      <Flex vertical gap={12}>
        <Typography.Text type="secondary">{t('sla.test.help')}</Typography.Text>
        <FormProblem problem={problem} />
        <Segmented<Mode>
          value={mode}
          onChange={setMode}
          options={[
            { value: 'sample', label: t('sla.test.mode.sample') },
            { value: 'record', label: t('sla.test.mode.record') },
          ]}
          data-testid="sla-test-mode"
        />
        {mode === 'record' ? (
          <Input
            value={record}
            onChange={(event) => {
              setRecord(event.target.value);
            }}
            placeholder={t('sla.test.record_placeholder')}
            aria-label={t('sla.test.record')}
            data-testid="sla-test-record"
          />
        ) : (
          <Flex vertical gap={8}>
            <Select<string>
              value={priority}
              onChange={setPriority}
              aria-label={t('sla.test.priority')}
              options={PRIORITIES.map((p) => ({ value: p, label: t(`priority.${p}`) }))}
              data-testid="sla-test-priority"
            />
            <Select<string>
              allowClear
              value={site}
              onChange={setSite}
              placeholder={t('sla.test.site')}
              aria-label={t('sla.test.site')}
              options={(sites.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
              data-testid="sla-test-site"
            />
            <Select<string>
              allowClear
              value={group}
              onChange={setGroup}
              placeholder={t('sla.test.group')}
              aria-label={t('sla.test.group')}
              options={(groups.data ?? []).map((g) => ({ value: g.id, label: g.name }))}
              data-testid="sla-test-group"
            />
          </Flex>
        )}
        <Flex vertical gap={2}>
          {/* The start is entered in the viewer's zone, said here; a separate note under the
              field read as the zone of the due times below, which are the calendar's (QA P8-05). */}
          <Typography.Text type="secondary" data-testid="sla-test-start-zone">
            {t('sla.test.start_now', { zone: zoneName(myZone, intlLocale) })}
          </Typography.Text>
          <DateTimeField value={start} onChange={setStart} testId="sla-test-start" hideZone />
        </Flex>
        <Flex>
          <Button
            type="primary"
            loading={test.isPending}
            disabled={mode === 'record' && record.trim() === ''}
            onClick={run}
            data-testid="sla-test-run"
          >
            {t('sla.test.run')}
          </Button>
        </Flex>
        {current !== undefined && <TestResult result={current} />}
      </Flex>
    </Drawer>
  );
}

function TestResult({ result }: { result: SlaPolicyTest }) {
  const t = useLabel();
  const { locale, intlLocale } = useAppearance();
  // AC1: in the calendar's own zone (the site's), named; written the way the rest of the app
  // writes times (QA P1-08), with the viewer's own time beside it when the zones differ.
  const { formatIn, format, zone: mine } = useDateTime();
  const nameOf = (name: string, labels: Record<string, string>) => labels[locale] ?? name;
  const zones = [...new Set(result.targets.map((target) => target.zone))];
  return (
    <Flex vertical gap={10} data-testid="sla-test-result">
      <Alert type="info" showIcon message={t('sla.test.nothing_saved')} />
      <Typography.Title level={5} style={{ margin: 0 }} data-testid="sla-test-policy">
        {result.policy_name === null
          ? t('sla.test.no_policy')
          : nameOf(result.policy_name, result.policy_labels)}
      </Typography.Title>
      {result.chosen_by !== null && (
        <Typography.Text data-testid="sla-test-why">
          {t(`sla_chosen_by.${result.chosen_by}`)}
        </Typography.Text>
      )}
      {zones.length === 1 && zones[0] !== undefined && (
        // The one zone the times below are written in (the calendar's), named once (QA P8-05).
        <Typography.Text type="secondary" data-testid="sla-test-zone">
          {t('datetime.time_zone_note', { zone: zoneName(zones[0], intlLocale) })}
        </Typography.Text>
      )}
      {result.targets.map((target) => (
        <Flex vertical gap={2} key={target.kind} data-testid={`sla-test-target-${target.kind}`}>
          <Typography.Text strong>
            {t('sla.test.due', {
              target: t(`sla_target_kind.${target.kind}`),
              due: formatIn(target.due_at, target.zone),
              zone: zoneName(target.zone, intlLocale),
            })}
          </Typography.Text>
          {target.due_at != null && target.zone !== mine && (
            <Typography.Text type="secondary" data-testid={`sla-test-mine-${target.kind}`}>
              {t('sla.test.your_time', { at: format(target.due_at) })}
            </Typography.Text>
          )}
          {target.levels.map((level) => (
            <Typography.Text key={level.position} type="secondary">
              {level.at === null
                ? t('sla.test.level_never', { position: level.position })
                : t('sla.test.level_at', {
                    position: level.position,
                    at: formatIn(level.at, target.zone),
                  })}
            </Typography.Text>
          ))}
        </Flex>
      ))}
      {result.checked.length > 0 && (
        <Flex vertical gap={4} data-testid="sla-test-checked">
          <Typography.Text type="secondary">{t('sla.test.checked')}</Typography.Text>
          {result.checked.map((checked) => (
            <Flex gap={8} align="center" key={checked.policy_id}>
              <Tag color={checked.outcome === 'conditions_not_met' ? 'default' : 'green'}>
                {t(`sla_test_outcome.${checked.outcome}`)}
              </Tag>
              <Typography.Text>{nameOf(checked.name, checked.labels)}</Typography.Text>
            </Flex>
          ))}
        </Flex>
      )}
    </Flex>
  );
}

export function PolicyTestButton({ recordType }: { recordType: string }) {
  const t = useLabel();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button
        onClick={() => {
          setOpen(true);
        }}
        data-testid="sla-test-open"
      >
        {t('sla.test.open')}
      </Button>
      {open && (
        <PolicyTestDrawer
          recordType={recordType}
          open={open}
          onClose={() => {
            setOpen(false);
          }}
        />
      )}
    </>
  );
}
