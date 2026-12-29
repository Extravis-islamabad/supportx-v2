import { Alert, Button, Flex, Typography } from 'antd';
import { useState } from 'react';
import { useNavigate } from 'react-router';

import { useAssetLookup, type AssetCodeMatch } from '@supportx/api-client';
import {
  ListPage,
  NoAccess,
  PageHeader,
  ScanField,
  useAccess,
  useLabel,
  usePageCrumbs,
} from '@supportx/ui';

import { problemText } from './problemText';

/**
 * Find an asset by scanning it (BID-033): the phone's camera, a handheld scanner or a typed tag,
 * then Enter. One asset opens it; a serial or barcode several assets share asks which (never the
 * first); a code that names nothing you may see says so, and the field is ready for the next.
 * Phone first: one column, full width up to a desk's reading width.
 */
export function AssetScanPage() {
  const t = useLabel();
  const navigate = useNavigate();
  const { can } = useAccess();
  const lookup = useAssetLookup();
  const [choices, setChoices] = useState<AssetCodeMatch[]>();
  const [missing, setMissing] = useState<string>();
  usePageCrumbs([{ label: t('nav.assets'), path: '/assets' }, { label: t('assets.scan.title') }]);
  if (!can('assets.view')) return <NoAccess titleKey="assets.scan.title" />;
  const open = (match: AssetCodeMatch) => {
    void navigate(`/assets/${match.id}`);
  };
  const find = (code: string) => {
    setChoices(undefined);
    setMissing(undefined);
    lookup.mutate(code, {
      onSuccess: (found) => {
        const [only] = found;
        if (found.length === 1 && only !== undefined) open(only);
        else setChoices(found);
      },
      onError: (error) => {
        setMissing(problemText(t, error) ?? undefined);
      },
    });
  };
  return (
    <ListPage
      testId="asset-scan-page"
      header={
        <PageHeader
          title={t('assets.scan.title')}
          back={{
            label: t('nav.assets'),
            onClick: () => void navigate('/assets'),
          }}
        />
      }
    >
      <Flex vertical gap={16} style={{ maxWidth: 560, width: '100%' }}>
        <Typography.Paragraph type="secondary" style={{ margin: 0 }}>
          {t('assets.scan.help')}
        </Typography.Paragraph>
        <ScanField label={t('assets.scan.field')} autoFocus onScan={find} testId="asset-scan" />
        {missing !== undefined && (
          <Alert
            type="warning"
            role="status"
            showIcon
            message={missing}
            data-testid="asset-scan-missing"
          />
        )}
        {choices !== undefined && choices.length > 1 && (
          <Flex vertical gap={8} data-testid="asset-scan-choices">
            <Typography.Text strong>
              {t('assets.scan.which', { count: choices.length })}
            </Typography.Text>
            {choices.map((match) => (
              <Button
                key={match.id}
                size="large"
                block
                style={{ justifyContent: 'flex-start', textAlign: 'start' }}
                onClick={() => {
                  open(match);
                }}
                data-testid={`asset-scan-choice-${match.id}`}
              >
                <Flex gap={8} style={{ minWidth: 0 }}>
                  {match.tag !== null && <bdi dir="ltr">{match.tag}</bdi>}
                  <Typography.Text ellipsis>
                    <bdi>{match.name}</bdi>
                  </Typography.Text>
                </Flex>
              </Button>
            ))}
          </Flex>
        )}
        <Typography.Paragraph
          type="secondary"
          style={{ margin: 0 }}
          data-testid="asset-scan-camera-hint"
        >
          {t('assets.scan.camera_hint')}
        </Typography.Paragraph>
      </Flex>
    </ListPage>
  );
}
