import { useQueryClient } from '@tanstack/react-query';
import { Flex, Typography } from 'antd';

import { queryKeys, useRecordFiles } from '@supportx/api-client';
import { useRecordChannel } from '@supportx/realtime';
import { Attachments, EmptyText, useAccess, useLabel } from '@supportx/ui';

// An agreement shows the price, and a contract's cost has its own right (D-164), so the documents
// follow it (coordinator 12-23, pending Haider): the server enforces the same rule
// (procurement/service/contract_files.py READ and MANAGE). This only hides what it would refuse.
const READ = ['contracts.view_costs'];
const MANAGE = ['contracts.edit', 'contracts.view_costs'];

/**
 * A contract's agreement and its signed copies (WP-065; DIBPL Annexure B item 44), through the
 * shared files service: scanned for malware like every upload, previews and short-lived download
 * links only once clean. A titled section of the Details tab (QA-1222-3: no card in a card), not
 * shown at all without the cost right. Live: the contract's channel says `files.changed` as a
 * scan finishes.
 */
export function ContractDocuments({ contractId }: { contractId: string }) {
  const { can } = useAccess();
  if (!READ.every((p) => can(p))) return null;
  return <Documents contractId={contractId} manage={MANAGE.every((p) => can(p))} />;
}

function Documents({ contractId, manage }: { contractId: string; manage: boolean }) {
  const t = useLabel();
  const { can } = useAccess();
  const queryClient = useQueryClient();
  const key = queryKeys.files.record('contract', contractId);
  const files = useRecordFiles('contract', contractId);
  const documents = (files.data ?? []).filter((f) => f.owner_type === 'contract' && !f.inline);
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: key });
  };
  useRecordChannel(
    'contract',
    contractId,
    (event) => {
      if (event.covered === true) return; // a refresh: `covers` refetched the files
      if (event.type === 'files.changed') refresh();
    },
    { covers: [key] },
  );
  return (
    <Flex vertical gap={4} data-testid="contract-documents">
      <Typography.Text strong>{t('contract.section.documents')}</Typography.Text>
      <Typography.Text type="secondary">{t('contract.documents_help')}</Typography.Text>
      {documents.length === 0 && !manage && <EmptyText>{t('files.empty')}</EmptyText>}
      <Attachments
        files={documents}
        target={manage ? { ownerType: 'contract', ownerId: contractId } : null}
        onStored={refresh}
        onRemoved={refresh}
        canRemove={manage}
        canRescan={can('files.manage')}
        testId="contract-documents-files"
      />
    </Flex>
  );
}
