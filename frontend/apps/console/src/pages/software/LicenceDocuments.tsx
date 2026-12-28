import { useQueryClient } from '@tanstack/react-query';
import { Flex, Typography } from 'antd';

import { queryKeys, useRecordFiles } from '@supportx/api-client';
import { useRecordChannel } from '@supportx/realtime';
import { Attachments, EmptyText, useAccess, useLabel } from '@supportx/ui';

/**
 * A licence's agreement and terms and conditions (WP-065; DIBPL Annexure B item 24), through the
 * shared files service: scanned for malware like every upload, previews and short-lived download
 * links only once clean. Anyone who may read software sees them; `software.manage` adds and
 * removes. Live: the licence's own channel says `files.changed` as a scan finishes.
 */
export function LicenceDocuments({ licenceId }: { licenceId: string }) {
  const t = useLabel();
  const { can } = useAccess();
  const queryClient = useQueryClient();
  const manage = can('software.manage');
  const files = useRecordFiles('software_licence', licenceId);
  const documents = (files.data ?? []).filter(
    (f) => f.owner_type === 'software_licence' && !f.inline,
  );
  const refresh = () => {
    void queryClient.invalidateQueries({
      queryKey: queryKeys.files.record('software_licence', licenceId),
    });
  };
  useRecordChannel(
    'software_licence',
    licenceId,
    (event) => {
      if (event.covered === true) return; // a refresh: `covers` refetched the files
      if (event.type === 'files.changed') refresh();
    },
    { covers: [queryKeys.files.record('software_licence', licenceId)] },
  );
  return (
    // A plain section, not a card: inside the dialog a card nests a box in a box and, at phone
    // width, squeezes the file list (QA-1222-8).
    <Flex vertical gap={4} style={{ marginTop: 16 }} data-testid="licence-documents">
      <Typography.Text strong>{t('software.licences.documents')}</Typography.Text>
      <Typography.Text type="secondary">{t('software.licences.documents_help')}</Typography.Text>
      {documents.length === 0 && !manage && <EmptyText>{t('files.empty')}</EmptyText>}
      <Attachments
        files={documents}
        target={manage ? { ownerType: 'software_licence', ownerId: licenceId } : null}
        onStored={refresh}
        onRemoved={refresh}
        canRemove={manage}
        canRescan={can('files.manage')}
        testId="licence-documents-files"
      />
    </Flex>
  );
}
