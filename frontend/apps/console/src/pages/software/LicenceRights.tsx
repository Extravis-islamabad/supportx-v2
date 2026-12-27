import { App as AntApp, Button, Flex, Form, Select, Typography } from 'antd';
import { useState } from 'react';

import {
  ApiError,
  useLicenceRights,
  useSetLicenceRights,
  useSoftwareTitles,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { reportError, useAccess, useLabel } from '@supportx/ui';

/**
 * A licence's downgrade rights (WP-065 L5; REQ-SAM-014): the other titles it may also cover,
 * and how many of its seats went to them ("allocated to downgrades", AC2). Each such seat is one
 * of the licence's own. `software.manage` changes the set (If-Match on the licence).
 */
export function LicenceRights({
  licenceId,
  titleId,
  version,
  onSaved,
}: {
  licenceId: string;
  /** The licence's own title: never offered as a right (it covers it already). */
  titleId: string;
  version: number;
  /** The licence's version after a save, for the dialog's next save (If-Match). */
  onSaved: (version: number) => void;
}) {
  const t = useLabel();
  const list = useListFormat();
  const { can } = useAccess();
  const { message } = AntApp.useApp();
  const manage = can('software.manage');
  const rights = useLicenceRights(licenceId);
  const save = useSetLicenceRights();
  const [search, setSearch] = useState('');
  const [chosen, setChosen] = useState<string[]>();
  const titles = useSoftwareTitles('all', search);
  if (rights.data === undefined) return null;
  const current = rights.data.titles;
  const value = chosen ?? current.map((title) => title.id);
  const options = new Map(current.map((title) => [title.id, title.name]));
  for (const title of titles.data?.pages.flatMap((p) => p.items) ?? []) {
    if (title.id !== titleId) {
      options.set(title.id, [title.name, title.version_label].filter(Boolean).join(' '));
    }
  }
  const store = () => {
    save
      .mutateAsync({ licenceId, version, titleIds: value })
      .then((saved) => {
        setChosen(undefined);
        onSaved(saved.version);
      })
      .catch((error: unknown) => {
        if (error instanceof ApiError) {
          void message.error(t(error.messageKey, error.params));
          return;
        }
        reportError(error);
      });
  };
  return (
    <Flex vertical gap={4} style={{ marginTop: 12 }} data-testid="licence-rights">
      <Form.Item
        label={t('software.compliance.rights')}
        extra={t('software.compliance.rights_help', {
          count: rights.data.allocated_to_downgrades,
        })}
        htmlFor="licence-rights-titles"
        // Outside the dialog's vertical Form, so it would sit beside its label (QA-1222-8, 390 px).
        layout="vertical"
        style={{ marginBottom: 0 }}
      >
        {manage ? (
          <Select
            id="licence-rights-titles"
            mode="multiple"
            showSearch
            filterOption={false}
            onSearch={setSearch}
            value={value}
            onChange={(ids: string[]) => {
              setChosen(ids);
            }}
            options={[...options].map(([id, name]) => ({ value: id, label: name }))}
            data-testid="licence-rights-titles"
          />
        ) : (
          <Typography.Text data-testid="licence-rights-list">
            {current.length === 0
              ? t('software.compliance.no_rights')
              : list(current.map((title) => title.name))}
          </Typography.Text>
        )}
      </Form.Item>
      {manage && chosen !== undefined && (
        <Button
          size="small"
          onClick={store}
          loading={save.isPending}
          style={{ alignSelf: 'flex-start' }}
          data-testid="licence-rights-save"
        >
          {t('software.compliance.save_rights')}
        </Button>
      )}
    </Flex>
  );
}
