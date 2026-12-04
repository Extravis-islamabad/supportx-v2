import { Alert, Button, Flex, Result, Spin, Typography } from 'antd';
import { useEffect, useRef, useState } from 'react';

import { onPreviewEnded, useClaimPreview, useEndPreview } from '@supportx/api-client';
import { FormProblem, useFormProblem, useLabel } from '@supportx/ui';

import {
  beginPreview,
  consumeHandoff,
  hasHandoff,
  navigation,
  forgetPreview,
  portalHome,
  previewMsLeft,
  type PreviewState,
} from './state';

function endedPage(): string {
  return `${portalHome()}preview/ended`;
}

/** Leave the preview: forget it and show the ended page (a full load: nothing of it stays). */
function leave(): void {
  forgetPreview();
  navigation.go(endedPage());
}

/**
 * The console's link lands here (PRT-032): the handoff, already taken from the address by
 * main.tsx, is claimed for this signed-in portal session (the client asks to confirm who you are
 * when the server wants it, then retries once); the portal then reloads as the preview.
 */
export function PreviewClaimPage() {
  const t = useLabel();
  const claim = useClaimPreview();
  const problem = useFormProblem();
  const [missing] = useState(() => !hasHandoff());
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return; // StrictMode runs effects twice; the handoff is single-use
    started.current = true;
    const handoff = consumeHandoff();
    if (handoff === null) return;
    claim.mutate(handoff, {
      onSuccess: (claimed) => {
        beginPreview({
          id: claimed.id,
          endsAt: claimed.ends_at,
          offsetMs: Date.parse(claimed.server_time) - Date.now(),
          person: claimed.person,
        });
        navigation.go(portalHome());
      },
      onError: (error) => {
        problem.show(error);
      },
    });
  }, [claim, problem]);
  if (missing) {
    return (
      <div data-testid="preview-link-used">
        <Result status="warning" title={t('portal.preview.link_used')} />
      </div>
    );
  }
  return (
    <Flex vertical align="center" gap={16} style={{ padding: 48 }} data-testid="preview-claim">
      {claim.isError ? <FormProblem problem={problem} /> : <Spin />}
    </Flex>
  );
}

/** Shown once the preview is over (ended, expired or refused later); no session needed. */
export function PreviewEndedPage() {
  const t = useLabel();
  return (
    <div data-testid="preview-ended">
      <Result
        status="info"
        title={t('portal.preview.ended')}
        subTitle={t('portal.preview.ended_hint')}
      />
    </div>
  );
}

function minutesSeconds(ms: number): string {
  const total = Math.ceil(ms / 1000);
  return `${String(Math.floor(total / 60))}:${String(total % 60).padStart(2, '0')}`;
}

/**
 * On every page of a preview (lane C): whom, read-only, the time left and End. The live region
 * holds the text only and speaks at the start, at one minute left and at the end; the ticking
 * time sits outside it. The server's 403 at the end stays the authority; the timer only leaves
 * when the time is up.
 */
export function PreviewBanner({ preview }: { preview: PreviewState }) {
  const t = useLabel();
  const end = useEndPreview();
  const [left, setLeft] = useState(() => previewMsLeft(preview));
  useEffect(() => onPreviewEnded(leave), []);
  useEffect(() => {
    const timer = window.setInterval(() => {
      const now = previewMsLeft(preview);
      setLeft(now);
      if (now <= 0) leave();
    }, 1000);
    return () => {
      window.clearInterval(timer);
    };
  }, [preview]);
  const lastMinute = left <= 60_000;
  return (
    <Alert
      type="warning"
      banner
      data-testid="preview-banner"
      message={
        <Flex align="center" gap={12} wrap justify="space-between">
          <span role="status" aria-live="polite">
            {lastMinute ? t('portal.preview.last_minute') : null}
            {/* One label, so each language orders it; the name is isolated by the label (bidi). */}
            {t('portal.preview.banner', { name: preview.person.display_name })}
          </span>
          <Typography.Text data-testid="preview-time-left">
            {t('portal.preview.time_left', { time: minutesSeconds(left) })}
          </Typography.Text>
          <Button
            size="small"
            loading={end.isPending}
            onClick={() => {
              end.mutate(preview.id, { onSettled: leave });
            }}
            data-testid="preview-end"
          >
            {t('portal.preview.end')}
          </Button>
        </Flex>
      }
    />
  );
}
