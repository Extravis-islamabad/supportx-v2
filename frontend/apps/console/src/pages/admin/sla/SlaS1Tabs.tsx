import { Alert, Button, Card, Flex, Input, List, Select, Switch, Tag, Typography } from 'antd';
import { useState } from 'react';

import {
  useSlaBreachReasonAdd,
  useSlaBreachReasonChange,
  useSlaBreachReasons,
  useSlaSiteMode,
  useSlaSiteModeChange,
  useSlaTenantSettings,
  useSlaTenantSettingsChange,
  useUnits,
  type SlaSiteModeCode,
} from '@supportx/api-client';
import {
  DateTimeField,
  EmptyText,
  FormProblem,
  lengthLimit,
  useAppearance,
  useDateTime,
  useFormProblem,
  useLabel,
} from '@supportx/ui';

const MODES: SlaSiteModeCode[] = ['tenant', 'own', 'copy'];

/**
 * Breach reasons and the escalation-message switch (WP-048a S1; REQ-SLA-021, REQ-SLA-026).
 * Reasons are labelled per language and disabled, never deleted (old records keep theirs).
 */
export function BreachesTab({ editable }: { editable: boolean }) {
  const t = useLabel();
  const { locale } = useAppearance();
  const dates = useDateTime(); // D-035
  const settings = useSlaTenantSettings();
  const change = useSlaTenantSettingsChange();
  const reasons = useSlaBreachReasons();
  const add = useSlaBreachReasonAdd();
  const changeReason = useSlaBreachReasonChange();
  const problem = useFormProblem();
  const [names, setNames] = useState({ en: '', ar: '', ur: '' });
  const [until, setUntil] = useState<string | null>(null);
  const [why, setWhy] = useState('');
  // When this screen opened: the server ends the pause at its time, this only words the card.
  const [openedAt] = useState(Date.now);
  const current = settings.data;
  const paused =
    current?.escalations_paused_until != null &&
    Date.parse(current.escalations_paused_until) > openedAt;
  // The admin's own words for the pause (free text, never a code).
  const pauseNote = current?.escalations_pause_reason ?? '';
  const save = (body: Parameters<typeof change.mutate>[0]['body']) => {
    if (current === undefined) return;
    problem.clear();
    change.mutate({ version: current.version, body }, { onError: problem.show });
  };
  return (
    <Flex vertical gap={16} style={{ maxWidth: 760 }} data-testid="sla-breaches">
      <FormProblem problem={problem} />
      <Card size="small" title={t('sla.messages.title')} data-testid="sla-messages">
        {paused ? (
          <Flex vertical gap={8}>
            <Alert
              type="warning"
              showIcon
              message={t('sla.messages.paused_until', {
                until: dates.format(current.escalations_paused_until ?? ''),
              })}
              description={<bdi>{pauseNote}</bdi>}
              data-testid="sla-messages-paused"
            />
            {editable && (
              <Button
                onClick={() => {
                  save({ escalations_paused_until: null, escalations_pause_reason: null });
                }}
                loading={change.isPending}
                data-testid="sla-messages-resume"
              >
                {t('sla.messages.resume')}
              </Button>
            )}
          </Flex>
        ) : (
          <Flex vertical gap={8}>
            <Typography.Text type="secondary">{t('sla.messages.hint')}</Typography.Text>
            {editable && (
              <>
                <Input
                  value={why}
                  count={lengthLimit(500)}
                  onChange={(e) => {
                    setWhy(e.target.value);
                  }}
                  placeholder={t('sla.messages.reason')}
                  aria-label={t('sla.messages.reason')}
                  data-testid="sla-messages-reason"
                />
                <DateTimeField value={until} onChange={setUntil} testId="sla-messages-until" />
                <Button
                  disabled={why.trim() === '' || until === null}
                  onClick={() => {
                    save({ escalations_paused_until: until, escalations_pause_reason: why.trim() });
                  }}
                  loading={change.isPending}
                  data-testid="sla-messages-pause"
                >
                  {t('sla.messages.pause')}
                </Button>
              </>
            )}
          </Flex>
        )}
      </Card>
      <Card size="small" title={t('sla.breach_reasons.title')} data-testid="sla-breach-reasons">
        <Flex vertical gap={12}>
          <Flex align="center" gap={12}>
            <Switch
              checked={current?.ask_breach_reason ?? false}
              disabled={!editable || current === undefined}
              onChange={(on) => {
                save({ ask_breach_reason: on });
              }}
              aria-label={t('sla.breach_reasons.ask')}
              data-testid="sla-breach-ask"
            />
            <Typography.Text>{t('sla.breach_reasons.ask')}</Typography.Text>
          </Flex>
          {(reasons.data ?? []).length === 0 ? (
            <EmptyText>{t('sla.breach_reasons.empty')}</EmptyText>
          ) : (
            <List
              size="small"
              dataSource={reasons.data ?? []}
              rowKey="id"
              renderItem={(reason) => (
                <List.Item data-testid={`sla-breach-reason-${reason.id}`}>
                  <bdi>{reason.labels[locale] ?? reason.labels.en}</bdi>
                  {!reason.enabled && <Tag>{t('sla.breach_reasons.disabled')}</Tag>}
                  {editable && (
                    <Switch
                      size="small"
                      checked={reason.enabled}
                      onChange={(enabled) => {
                        changeReason.mutate(
                          { id: reason.id, version: reason.version, body: { enabled } },
                          { onError: problem.show },
                        );
                      }}
                      aria-label={t('sla.breach_reasons.enabled', {
                        name: reason.labels[locale] ?? reason.labels.en ?? '',
                      })}
                    />
                  )}
                </List.Item>
              )}
            />
          )}
          {editable && (
            <Flex gap={8} wrap>
              {(['en', 'ar', 'ur'] as const).map((language) => (
                <Input
                  key={language}
                  value={names[language]}
                  count={lengthLimit(200)}
                  dir={language === 'en' ? 'ltr' : 'rtl'}
                  onChange={(e) => {
                    setNames({ ...names, [language]: e.target.value });
                  }}
                  placeholder={t(`locale.${language}`)}
                  aria-label={t('sla.breach_reasons.name_in', {
                    language: t(`locale.${language}`),
                  })}
                  style={{ width: 200 }}
                  data-testid={`sla-breach-new-${language}`}
                />
              ))}
              <Button
                disabled={names.en.trim() === ''}
                loading={add.isPending}
                onClick={() => {
                  const labels = Object.fromEntries(
                    Object.entries(names).filter(([, v]) => v.trim() !== ''),
                  );
                  add.mutate(
                    { labels, key: crypto.randomUUID() },
                    {
                      onSuccess: () => {
                        setNames({ en: '', ar: '', ur: '' });
                      },
                      onError: problem.show,
                    },
                  );
                }}
                data-testid="sla-breach-add"
              >
                {t('sla.breach_reasons.add')}
              </Button>
            </Flex>
          )}
        </Flex>
      </Card>
    </Flex>
  );
}

function SiteRow({ site, editable }: { site: { id: string; name: string }; editable: boolean }) {
  const t = useLabel();
  const mode = useSlaSiteMode(site.id);
  const change = useSlaSiteModeChange(site.id);
  const problem = useFormProblem();
  const data = mode.data;
  return (
    <List.Item data-testid={`sla-site-${site.id}`}>
      <Flex vertical gap={4} style={{ width: '100%' }}>
        <Flex align="center" gap={12} wrap justify="space-between">
          <bdi>{site.name}</bdi>
          <Select<SlaSiteModeCode>
            value={data?.mode}
            disabled={!editable || data === undefined}
            loading={change.isPending}
            onChange={(next) => {
              if (data === undefined) return;
              problem.clear();
              change.mutate({ version: data.version, mode: next }, { onError: problem.show });
            }}
            options={MODES.map((value) => ({ value, label: t(`sla_site_mode.${value}`) }))}
            aria-label={t('sla.sites.mode_for', { site: site.name })}
            style={{ minWidth: 260 }}
            data-testid={`sla-site-mode-${site.id}`}
          />
        </Flex>
        {data !== undefined && (
          <Typography.Text type="secondary">
            {data.mode === 'tenant'
              ? t('sla.sites.uses_tenant_wide')
              : t('sla.sites.own_count', { count: data.own_policies })}
          </Typography.Text>
        )}
        <FormProblem problem={problem} />
      </Flex>
    </List.Item>
  );
}

/**
 * SLA policies by site (REQ-SLA-007, SLA side): each site uses the tenant-wide policies (shown
 * read-only on the policies tab, AC3), its own, or its own copy (independent, AC2).
 */
export function SitesTab({ editable }: { editable: boolean }) {
  const t = useLabel();
  const sites = useUnits('sites');
  return (
    <Flex vertical gap={12} style={{ maxWidth: 760 }} data-testid="sla-sites">
      <Typography.Text type="secondary">{t('sla.sites.hint')}</Typography.Text>
      {(sites.data ?? []).length === 0 ? (
        <EmptyText>{t('sla.sites.none')}</EmptyText>
      ) : (
        <List
          size="small"
          bordered
          dataSource={sites.data ?? []}
          rowKey="id"
          renderItem={(site) => <SiteRow site={site} editable={editable} />}
        />
      )}
    </Flex>
  );
}
