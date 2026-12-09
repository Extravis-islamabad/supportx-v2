import { ApartmentOutlined, CloseOutlined, PlusOutlined } from '@ant-design/icons';
import {
  Alert,
  Button,
  Flex,
  InputNumber,
  List,
  Segmented,
  Select,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import { useMemo, useState } from 'react';
import { Link } from 'react-router';

import {
  useChangeImpact,
  useCiPicker,
  useLinkCis,
  useRecordCis,
  useUnlinkCi,
  type ChangeImpact,
  type ChangeImpactCi,
  type CiBase,
  type ImpactBase,
  type ImpactWay,
  type RecordCi,
} from '@supportx/api-client';
import { EmptyText, WriteButton, reportError, useLabel } from '@supportx/ui';

import { useDebounced, SEARCH_DELAY_MS } from '../../useDebounced';

type Translate = ReturnType<typeof useLabel>;

function ciText(t: Translate, link: RecordCi): string {
  if (link.gone) return t('cis.link.gone');
  if (link.hidden) return t('cis.link.hidden');
  return [link.display_id, link.name].filter(Boolean).join(' · ');
}

/** The CI picker of the panel: CIs the reader may see, by name or ID (cmdb's picker). */
function CiPickerField({
  value,
  onChange,
  testId,
}: {
  value: string[];
  onChange: (ids: string[]) => void;
  testId: string;
}) {
  const t = useLabel();
  const [search, setSearch] = useState('');
  const [opened, setOpened] = useState(false);
  const q = useDebounced(search.trim(), SEARCH_DELAY_MS);
  const picker = useCiPicker(q, undefined, opened);
  const options = useMemo(
    () =>
      (picker.data?.items ?? []).map((ci) => {
        const text = [ci.display_id, ci.name].filter(Boolean).join(' · ');
        return { value: ci.id, label: text, 'aria-label': text };
      }),
    [picker.data],
  );
  return (
    <Select
      mode="multiple"
      allowClear
      showSearch
      filterOption={false}
      value={value}
      onChange={onChange}
      onSearch={setSearch}
      onOpenChange={(open) => {
        if (open) setOpened(true);
      }}
      loading={picker.isFetching}
      placeholder={t('cis.link.placeholder')}
      notFoundContent={picker.isFetching ? undefined : t('cis.link.none_found')}
      options={options}
      maxCount={20}
      style={{ width: '100%' }}
      aria-label={t('cis.link.open')}
      data-testid={testId}
    />
  );
}

/**
 * A record's configuration items (REQ-INC-015, REQ-PRB-006, REQ-CHG-080): each as the reader may
 * see it (a removed or hidden one says so, never named), live through the record channel, with
 * link and unlink for those who may edit the record. The server checks every link (cmdb).
 */
export function RecordCis({
  base,
  recordId,
  canEdit,
}: {
  base: CiBase;
  recordId: string;
  canEdit: boolean;
}) {
  const t = useLabel();
  const found = useRecordCis(base, recordId);
  const link = useLinkCis(base, recordId);
  const unlink = useUnlinkCi(base, recordId);
  const [adding, setAdding] = useState<string[]>([]);
  const [open, setOpen] = useState(false);
  const rows = found.data?.items ?? [];
  const linked = new Set(rows.map((r) => r.ci_id));
  const add = () => {
    const fresh = adding.filter((id) => !linked.has(id));
    if (fresh.length === 0) return;
    link.mutate(
      { ciIds: fresh, key: crypto.randomUUID() },
      {
        onSuccess: () => {
          setAdding([]);
        },
        onError: reportError,
      },
    );
  };
  return (
    <Flex vertical gap={8} data-testid={`${base}-cis`}>
      {!found.isPending && rows.length === 0 && <EmptyText>{t('cis.link.empty')}</EmptyText>}
      {rows.map((row) => (
        <Flex
          key={row.id}
          align="center"
          gap={8}
          data-testid={`record-ci-${row.ci_id}`}
          data-state={row.gone ? 'gone' : row.hidden ? 'hidden' : 'shown'}
        >
          <ApartmentOutlined aria-hidden />
          <Typography.Text
            type={row.gone || row.hidden ? 'secondary' : undefined}
            ellipsis={{ tooltip: ciText(t, row) }}
            style={{ flex: 1, minWidth: 0 }}
          >
            <bdi>{ciText(t, row)}</bdi>
          </Typography.Text>
          {canEdit && (
            <Tooltip title={t('cis.link.remove', { name: ciText(t, row) })}>
              <Button
                type="text"
                size="small"
                icon={<CloseOutlined aria-hidden />}
                aria-label={t('cis.link.remove', { name: ciText(t, row) })}
                loading={unlink.isPending && unlink.variables.link.id === row.id}
                onClick={() => {
                  unlink.mutate({ link: row }, { onError: reportError });
                }}
                data-testid={`record-ci-remove-${row.ci_id}`}
              />
            </Tooltip>
          )}
        </Flex>
      ))}
      {canEdit && !open && (
        <Button
          type="link"
          size="small"
          icon={<PlusOutlined aria-hidden />}
          style={{ paddingInline: 0, alignSelf: 'flex-start' }}
          onClick={() => {
            setOpen(true);
          }}
          data-testid={`${base}-cis-open`}
        >
          {t('cis.link.open')}
        </Button>
      )}
      {canEdit && open && (
        <Flex gap={8} align="start">
          <div style={{ flex: 1, minWidth: 0 }}>
            <CiPickerField value={adding} onChange={setAdding} testId={`${base}-cis-add`} />
          </div>
          <WriteButton
            onClick={add}
            loading={link.isPending}
            disabled={adding.length === 0}
            whyDisabled={t('cis.link.choose_first')}
            data-testid={`${base}-cis-link`}
          >
            {t('cis.link.add')}
          </WriteButton>
        </Flex>
      )}
    </Flex>
  );
}

function impactCiText(t: Translate, ci: ChangeImpactCi): string {
  return ci.visible ? [ci.display_id, ci.name].filter(Boolean).join(' · ') : t('cis.link.hidden');
}

/**
 * What the record's CIs reach (REQ-CHG-082 AC1, AC2; REQ-PRB-007; REQ-CMDB-011): cmdb's one
 * impact service, by direction and depth, as the reader may see it (hidden CIs as placeholders,
 * REQ-PRB-007 AC3), with the open incidents and changes on the CIs they can see (AC2). Live: a
 * link or unlink refetches it, and so does the record channel.
 */
export function ChangeImpactPanel({
  recordId,
  base = 'changes',
}: {
  recordId: string;
  base?: ImpactBase;
}) {
  const t = useLabel();
  const [direction, setDirection] = useState<ImpactWay>('down');
  const [depth, setDepth] = useState(3);
  const impact = useChangeImpact(recordId, direction, depth, true, base);
  const data = impact.data;
  return (
    <Flex vertical gap={12} data-testid="change-impact">
      <Typography.Title level={3} style={{ margin: 0 }}>
        {t('changes.impact.title')}
      </Typography.Title>
      <Flex gap={12} wrap align="center">
        <Segmented<ImpactWay>
          value={direction}
          onChange={setDirection}
          options={(['down', 'up', 'both'] as const).map((value) => ({
            value,
            label: t(`change_impact_direction.${value}`),
          }))}
          aria-label={t('changes.impact.direction')}
          data-testid="change-impact-direction"
        />
        <Flex gap={8} align="center">
          <Typography.Text>{t('changes.impact.depth')}</Typography.Text>
          <InputNumber
            min={1}
            max={10}
            precision={0}
            value={depth}
            onChange={(value) => {
              setDepth(value ?? 3);
            }}
            aria-label={t('changes.impact.depth')}
            data-testid="change-impact-depth"
          />
        </Flex>
      </Flex>
      {data?.starts.length === 0 && (
        <EmptyText>
          {t(base === 'problems' ? 'problems.impact.no_cis' : 'changes.impact.no_cis')}
        </EmptyText>
      )}
      {data?.truncated === true && (
        <Alert type="warning" showIcon message={t('changes.impact.truncated')} />
      )}
      {data !== undefined && data.starts.length > 0 && (
        <>
          <Typography.Text strong>{t('changes.impact.services')}</Typography.Text>
          {data.services.length === 0 ? (
            <EmptyText>{t('changes.impact.no_services')}</EmptyText>
          ) : (
            <Flex gap={8} wrap data-testid="change-impact-services">
              {data.services.map((service) => (
                <Tag key={service.id}>
                  <bdi>{service.name}</bdi>
                </Tag>
              ))}
            </Flex>
          )}
          <Typography.Text data-testid="change-impact-users">
            {data.affected_users === null
              ? t('changes.impact.users_not_configured')
              : t(
                  data.affected_users_partial
                    ? 'changes.impact.users_partial'
                    : 'changes.impact.users',
                  { count: data.affected_users },
                )}
          </Typography.Text>
          <Typography.Text strong>
            {t('changes.impact.cis', { count: data.cis.length })}
          </Typography.Text>
          <List
            size="small"
            dataSource={data.cis}
            rowKey="key"
            data-testid="change-impact-cis"
            renderItem={(ci) => (
              <List.Item data-state={ci.visible ? 'shown' : 'hidden'}>
                <Typography.Text type={ci.visible ? undefined : 'secondary'}>
                  <bdi>{impactCiText(t, ci)}</bdi>
                </Typography.Text>
                <Typography.Text type="secondary">
                  {t('changes.impact.level', { depth: ci.depth })}
                </Typography.Text>
              </List.Item>
            )}
          />
          <Typography.Text strong>{t('changes.impact.records')}</Typography.Text>
          {data.records.length === 0 ? (
            <EmptyText>{t('changes.impact.no_records')}</EmptyText>
          ) : (
            <List
              size="small"
              dataSource={data.records}
              rowKey={(r) => `${r.id}:${r.ci_key}`}
              data-testid="change-impact-records"
              renderItem={(r) => (
                <List.Item data-testid={`change-impact-record-${r.display_id}`}>
                  <Flex gap={8} align="baseline" wrap>
                    <Link to={`/${r.type === 'incident' ? 'incidents' : 'changes'}/${r.id}`}>
                      <bdi>{r.display_id}</bdi>
                    </Link>
                    <Typography.Text>
                      <bdi>{r.subject}</bdi>
                    </Typography.Text>
                  </Flex>
                  <Typography.Text type="secondary">
                    <bdi>{impactCiText(t, ciOf(data, r.ci_key))}</bdi>
                  </Typography.Text>
                </List.Item>
              )}
            />
          )}
          {data.records_more && (
            <Typography.Text type="secondary">{t('changes.impact.records_more')}</Typography.Text>
          )}
        </>
      )}
    </Flex>
  );
}

/** The CI an open record is linked to: one of the starting CIs or one reached from them. */
function ciOf(data: ChangeImpact, key: string): ChangeImpactCi {
  return (
    data.starts.find((c) => c.key === key) ??
    data.cis.find((c) => c.key === key) ?? {
      key,
      depth: 0,
      via: null,
      visible: false,
      type_names: {},
    }
  );
}
