import { useEffect, useRef } from 'react';

import { useFiles, useSession } from '@supportx/api-client';
import { Attachments, useLabel } from '@supportx/ui';

// The catalogue's limit per answer (service_catalog MAX_ATTACHMENTS); the server checks it too.
const MAX_FILES = 10;

/**
 * An "attachment" question on a portal request form (D-237). Files go up as the requester's own
 * drafts (scanned, refused early when too large or blocked by the tenant's rules) and the answer
 * keeps their IDs; the server claims them with the request, in its own transaction, and only if
 * they are this person's drafts (lane B's rules). Removing one deletes the draft.
 */
export function FileAnswer({
  id,
  value,
  onChange,
  disabled,
}: {
  id: string;
  value: string[];
  onChange: (ids: string[]) => void;
  disabled: boolean;
}) {
  const t = useLabel();
  const me = useSession().data?.user.id;
  const files = useFiles(value);
  const full = value.length >= MAX_FILES;
  // Several uploads finish one after another before the form re-renders: each adds to the
  // latest list, never to the one this render saw.
  const latest = useRef(value);
  useEffect(() => {
    latest.current = value;
  }, [value]);
  return (
    <div id={id}>
      <Attachments
        files={files}
        target={disabled || full || me === undefined ? null : { ownerType: 'draft', ownerId: me }}
        onStored={(stored) => {
          latest.current = [...latest.current, stored.id];
          onChange(latest.current);
        }}
        onRemoved={(removed) => {
          latest.current = latest.current.filter((f) => f !== removed.id);
          onChange(latest.current);
        }}
        canRemove={!disabled}
        compact
        camera
        testId="portal-file-answer"
      />
      {full && (
        <span data-testid="portal-file-answer-full">
          {t('portal.files.full', { max: MAX_FILES })}
        </span>
      )}
    </div>
  );
}
