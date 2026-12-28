import { Alert, Button, Empty, Flex, Modal, Select, Typography } from 'antd';
import { useState } from 'react';

import {
  useSoftwareChange,
  useSoftwareTitles,
  useSuiteMembers,
  type SoftwareTitle,
} from '@supportx/api-client';
import { useLabel } from '@supportx/ui';

import { problemText } from '../assets/problemText';

/**
 * BID-045 (REQ-SAM-004): a suite's member titles on screen. Everyone who reads software sees them
 * by name; a person with software.manage replaces them as a whole (If-Match on the suite's
 * version). Another suite is never offered (the server refuses a suite in a suite too).
 */
export function SuiteMembers({
  suite,
  canManage,
  onClose,
}: {
  suite: SoftwareTitle;
  canManage: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const members = useSuiteMembers(suite.id);
  const [search, setSearch] = useState('');
  const titles = useSoftwareTitles('all', search, canManage);
  const change = useSoftwareChange();
  const [chosen, setChosen] = useState<string[]>();
  const [problem, setProblem] = useState<string | null>(null);
  const current = members.data ?? [];
  const value = chosen ?? current.map((m) => m.id);
  const named = (name: string, version: string | null | undefined) =>
    [name, version].filter(Boolean).join(' ');
  const offered = (titles.data?.pages ?? [])
    .flatMap((page) => page.items)
    .filter((title) => !title.is_suite && title.id !== suite.id)
    .map((title) => ({ value: title.id, label: named(title.name, title.version_label) }));
  for (const member of current) {
    if (!offered.some((o) => o.value === member.id)) {
      offered.unshift({ value: member.id, label: named(member.name, member.version_label) });
    }
  }
  const save = () => {
    setProblem(null);
    change.mutate(
      { kind: 'members', id: suite.id, version: suite.version, memberIds: value },
      {
        onSuccess: onClose,
        onError: (error) => {
          setProblem(problemText(t, error) ?? t('software.members.failed'));
        },
      },
    );
  };
  return (
    <Modal
      open
      title={t('software.members.title', { name: suite.name })}
      onCancel={onClose}
      destroyOnHidden
      data-testid="suite-members"
      footer={
        canManage
          ? undefined
          : [
              <Button key="close" onClick={onClose}>
                {t('actions.close')}
              </Button>,
            ]
      }
      okText={t('actions.save')}
      cancelText={t('actions.cancel')}
      onOk={save}
      confirmLoading={change.isPending}
    >
      {problem !== null && (
        <Alert
          type="error"
          showIcon
          message={problem}
          style={{ marginBottom: 12 }}
          data-testid="suite-members-problem"
        />
      )}
      {canManage ? (
        <Flex vertical gap={8}>
          <Typography.Text type="secondary">{t('software.members.help')}</Typography.Text>
          <Select<string[]>
            mode="multiple"
            showSearch
            filterOption={false}
            onSearch={setSearch}
            value={value}
            onChange={(ids) => {
              setChosen(ids);
            }}
            options={offered}
            loading={members.isLoading}
            aria-label={t('software.members.label')}
            style={{ width: '100%' }}
            data-testid="suite-members-picker"
          />
        </Flex>
      ) : current.length === 0 ? (
        <Empty description={t('software.members.none')} />
      ) : (
        <ul data-testid="suite-members-list">
          {current.map((member) => (
            <li key={member.id}>
              <bdi dir="auto">{named(member.name, member.version_label)}</bdi>
            </li>
          ))}
        </ul>
      )}
    </Modal>
  );
}
