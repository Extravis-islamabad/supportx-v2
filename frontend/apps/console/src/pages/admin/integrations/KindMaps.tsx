import { App, Button, Flex, Input, Select, Table, Typography } from 'antd';
import { useMemo, useState } from 'react';

import {
  useCiTypes,
  useRelationshipTypes,
  useUpdateMonitoringConnection,
  type MonitoringConnection,
} from '@supportx/api-client';
import {
  ToneTag,
  WriteButton,
  lengthLimit,
  reportError,
  useAppearance,
  useLabel,
} from '@supportx/ui';

import { nameOf } from '../../cmdb/names';
import { relationshipTypeName } from '../../cmdb/map/words';

const DEFAULT_CI_TYPE = 'hardware';
const DEFAULT_RELATIONSHIP = 'network_link';

interface Row {
  /** MonetX's own word for the kind (outside text, shown as it came), never a SupportX code. */
  word: string;
  target: string;
  builtIn: boolean;
}

/**
 * REQ-CMDB-013: how MonetX's device kinds and link kinds become CI types and relationship types,
 * per connection (0252). The EFFECTIVE map shows, built-in rows included, never a blank form;
 * an admin's row overrides one, and removing it brings the built-in value back. A change applies
 * from the next import only (no CI is retyped), saved with If-Match and audited by the server.
 */
export function KindMaps({ connection }: { connection: MonitoringConnection }) {
  const t = useLabel();
  const { locale } = useAppearance();
  const { message } = App.useApp();
  const ciTypes = useCiTypes();
  const relTypes = useRelationshipTypes();
  const update = useUpdateMonitoringConnection();
  const [devices, setDevices] = useState<Record<string, string>>(connection.device_kinds);
  const [links, setLinks] = useState<Record<string, string>>(connection.link_kinds);
  const [newDevice, setNewDevice] = useState('');
  const [newLink, setNewLink] = useState('');
  const builtIn = connection.built_in_device_kinds;

  const ciOptions = useMemo(
    () =>
      (ciTypes.data?.items ?? []).map((x) => ({
        value: x.api_name,
        label: nameOf(t, locale, x, 'cmdb_ci_type'),
      })),
    [ciTypes.data, t, locale],
  );
  const relOptions = useMemo(
    () =>
      (relTypes.data?.items ?? []).map((x) => ({
        value: x.code,
        label: relationshipTypeName(t, locale, x),
      })),
    [relTypes.data, t, locale],
  );
  const deviceRows: Row[] = [
    ...Object.entries(builtIn)
      .filter(([kind]) => !(kind in devices))
      .map(([kind, target]) => ({ word: kind, target, builtIn: true })),
    ...Object.entries(devices).map(([kind, target]) => ({ word: kind, target, builtIn: false })),
  ].sort((a, b) => a.word.localeCompare(b.word));
  const linkRows: Row[] = Object.entries(links)
    .map(([kind, target]) => ({ word: kind, target, builtIn: false }))
    .sort((a, b) => a.word.localeCompare(b.word));
  const changed =
    JSON.stringify(devices) !== JSON.stringify(connection.device_kinds) ||
    JSON.stringify(links) !== JSON.stringify(connection.link_kinds);

  const table = (
    rows: Row[],
    options: { value: string; label: string }[],
    set: (kind: string, target: string | null) => void,
    testId: string,
  ) => (
    <Table<Row>
      rowKey="word"
      size="small"
      pagination={false}
      dataSource={rows}
      data-testid={testId}
      locale={{ emptyText: t('monitoring.kinds.none') }}
      columns={[
        {
          key: 'kind',
          title: t('monitoring.kinds.kind'),
          render: (_, row) => <bdi dir="ltr">{row.word}</bdi>,
        },
        {
          key: 'target',
          title: t('monitoring.kinds.becomes'),
          render: (_, row) => (
            <Select
              size="small"
              style={{ minWidth: 200 }}
              value={row.target}
              options={options}
              aria-label={t('monitoring.kinds.becomes_for', { kind: row.word })}
              onChange={(target: string) => {
                set(row.word, target);
              }}
              data-testid={`${testId}-target-${row.word}`}
            />
          ),
        },
        {
          key: 'from',
          title: t('monitoring.kinds.from'),
          render: (_, row) =>
            row.builtIn ? (
              <ToneTag tone="default">{t('monitoring.kinds.built_in')}</ToneTag>
            ) : (
              <Flex gap={8} align="center" wrap>
                <ToneTag tone="info">{t('monitoring.kinds.yours')}</ToneTag>
                <Button
                  size="small"
                  type="link"
                  onClick={() => {
                    set(row.word, null);
                  }}
                  data-testid={`${testId}-remove-${row.word}`}
                >
                  {row.word in builtIn && testId === 'monitoring-device-kinds'
                    ? t('monitoring.kinds.back_to_built_in')
                    : t('monitoring.kinds.remove')}
                </Button>
              </Flex>
            ),
        },
      ]}
    />
  );
  const adder = (
    value: string,
    setValue: (value: string) => void,
    add: (kind: string) => void,
    testId: string,
  ) => {
    const kind = value.trim().toLowerCase();
    return (
      <Flex gap={8} wrap>
        <Input
          size="small"
          style={{ maxWidth: 240 }}
          value={value}
          count={lengthLimit(60)}
          placeholder={t('monitoring.kinds.new_kind')}
          aria-label={t('monitoring.kinds.new_kind')}
          onChange={(event) => {
            setValue(event.target.value);
          }}
          data-testid={`${testId}-new`}
        />
        <Button
          size="small"
          disabled={kind === ''}
          onClick={() => {
            add(kind);
            setValue('');
          }}
          data-testid={`${testId}-add`}
        >
          {t('monitoring.kinds.add')}
        </Button>
      </Flex>
    );
  };

  return (
    <Flex vertical gap={12} data-testid="monitoring-kind-maps">
      <Typography.Title level={5} style={{ margin: 0 }}>
        {t('monitoring.kinds.title')}
      </Typography.Title>
      <Typography.Text type="secondary">{t('monitoring.kinds.next_import')}</Typography.Text>
      <Typography.Text strong>{t('monitoring.kinds.devices')}</Typography.Text>
      {table(
        deviceRows,
        ciOptions,
        (kind, target) => {
          setDevices((current) => {
            const rest = Object.fromEntries(Object.entries(current).filter(([k]) => k !== kind));
            return target === null ? rest : { ...rest, [kind]: target };
          });
        },
        'monitoring-device-kinds',
      )}
      <Typography.Text type="secondary">{t('monitoring.kinds.devices_other')}</Typography.Text>
      {adder(
        newDevice,
        setNewDevice,
        (kind) => {
          setDevices((current) => ({ ...current, [kind]: builtIn[kind] ?? DEFAULT_CI_TYPE }));
        },
        'monitoring-device-kinds',
      )}
      <Typography.Text strong>{t('monitoring.kinds.links')}</Typography.Text>
      {table(
        linkRows,
        relOptions,
        (kind, target) => {
          setLinks((current) => {
            const rest = Object.fromEntries(Object.entries(current).filter(([k]) => k !== kind));
            return target === null ? rest : { ...rest, [kind]: target };
          });
        },
        'monitoring-link-kinds',
      )}
      <Typography.Text type="secondary">{t('monitoring.kinds.links_other')}</Typography.Text>
      {adder(
        newLink,
        setNewLink,
        (kind) => {
          setLinks((current) => ({ ...current, [kind]: DEFAULT_RELATIONSHIP }));
        },
        'monitoring-link-kinds',
      )}
      <Flex>
        <WriteButton
          type="primary"
          disabled={!changed}
          loading={update.isPending}
          onClick={() => {
            update.mutate(
              {
                id: connection.id,
                version: connection.version,
                body: {
                  name: connection.name,
                  base_url: connection.base_url,
                  enabled: connection.enabled,
                  site_map: connection.site_map,
                  problem_url_template: connection.problem_url_template,
                  device_url_template: connection.device_url_template,
                  device_kinds: devices,
                  link_kinds: links,
                },
              },
              {
                onSuccess: () => void message.success(t('monitoring.kinds.saved')),
                onError: reportError,
              },
            );
          }}
          data-testid="monitoring-kind-maps-save"
        >
          {t('actions.save')}
        </WriteButton>
      </Flex>
    </Flex>
  );
}
