import { ApiError } from '@supportx/api-client';
import { App, Button, Input, Space, Typography } from 'antd';
import { useContext, useEffect, useRef, useState, type ReactNode } from 'react';

import { AppearanceContext, useLabel } from '../appearance';
import { ConflictDialog } from '../errors/ConflictDialog';
import { FormProblem } from '../errors/FormProblem';
import { markHandled } from '../errors/reporter';
import { useFormProblem } from '../errors/useFormProblem';
import { EditableValue } from '../layout/PropertyList';
import { lengthLimit } from '../lengthLimit';
import { TAG_TONES } from '../tones';
import { WriteButton } from '../licence/WriteButton';

import { HandedOff } from './handedOff';

/**
 * One record property edited in place (QA 12-14 R5-UX-13; the incident panel's editor, made
 * shared): the value is the control; a click or its pencil opens the editor, with Save and
 * Cancel, Esc to cancel, the "why" a tenant may require, field errors on the field, any other
 * refusal in the row, and the version-conflict dialog. It knows no record type: the caller gives
 * the control, how a value becomes the PATCH's changes, and the save (the type's own PATCH with
 * If-Match, so rules, history and live updates follow as for the form).
 *
 * Only offered where the server says the field is editable for this reader (ADR-047): a caller
 * passes no `save` for a read-only or withheld field, and the value then shows as it is.
 */
export function InlineField<V>({
  field,
  label,
  value: saved,
  version,
  save,
  toChanges,
  control,
  reload,
  conflictLabel,
  needsWhy = false,
  empty = false,
  onEditing,
  testIdPrefix = 'inline',
  children,
}: {
  /** The field's API name (test IDs and the conflict dialog). */
  field: string;
  label: string;
  /** The value now, as the control takes it. */
  value: V;
  /** The record's version (sent as If-Match by `save`). */
  version: number;
  /** The type's PATCH; it resolves when saved and rejects with the API's problem. */
  save: ((changes: Record<string, unknown>, version: number) => Promise<unknown>) | undefined;
  /** The PATCH body for a value (most fields: `{ [field]: value }`). */
  toChanges?: (value: V) => Record<string, unknown>;
  /** The editing control, given the value being edited, its setter and an id for its label. */
  control: (props: { value: V; set: (next: V) => void; id: string }) => ReactNode;
  /** Fetches the record again; resolves with its new version (for "keep mine" after a conflict). */
  reload: () => Promise<number | null>;
  /** A field's name in the conflict dialog. */
  conflictLabel: (name: string) => string;
  /** The tenant asks why for this field (kept in history). */
  needsWhy?: boolean;
  /** Nothing saved yet: reads "Add". */
  empty?: boolean;
  /** +1 while an editor is open, -1 when it closes (a page may hold live refreshes meanwhile). */
  onEditing?: (delta: number) => void;
  testIdPrefix?: string;
  /** The value as it shows when not editing. */
  children: ReactNode;
}) {
  const t = useLabel();
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  // What the editor was opened on (R5-UX-13 P4): a save is based on that version, so a change
  // someone else made meanwhile is a 409 and the conflict dialog, never silently overwritten;
  // and a change to this very field shows while the editor is open.
  const [opened, setOpened] = useState<{ version: number; value: V } | null>(null);
  const [value, setValue] = useState<V>(saved);
  const [why, setWhy] = useState('');
  const [error, setError] = useState<string | null>(null);
  const mode = useContext(AppearanceContext)?.mode ?? 'light';
  const [busy, setBusy] = useState(false);
  const [conflict, setConflict] = useState<unknown>(null);
  const problem = useFormProblem();
  const id = `${testIdPrefix}-${field}`;
  // Focus goes into the control when it opens and back to the pencil when it closes (lane C's
  // #942 review: it was left on the page, so Esc did nothing).
  const editor = useRef<HTMLDivElement>(null);
  const [returnFocus, setReturnFocus] = useState(false);
  useEffect(() => {
    if (!open) return;
    const first = editor.current?.querySelector<HTMLElement>(
      'input:not([type="hidden"]), textarea, [role="combobox"], button, [tabindex]:not([tabindex="-1"])',
    );
    first?.focus();
  }, [open]);

  if (save === undefined) {
    return <span data-testid={`${testIdPrefix}-prop-${field}`}>{children}</span>;
  }
  /** `giveBack`: focus returns to the pencil; not when a dialog took over (it keeps focus). */
  const close = (giveBack = true) => {
    setOpen(false);
    setReturnFocus(giveBack);
    setError(null);
    problem.clear();
    onEditing?.(-1);
  };
  const submit = (at: number) => {
    const changes = toChanges === undefined ? { [field]: value } : toChanges(value);
    if (needsWhy) changes.edit_reason = why;
    problem.clear();
    setBusy(true);
    save(changes, at)
      .then(() => {
        void message.success(t('layout.saved'));
        close();
      })
      .catch((failure: unknown) => {
        if (failure instanceof HandedOff) {
          // The dialog now has focus: never pull it back to the pencil (lane B, #942).
          close(false);
          return;
        }
        if (
          failure instanceof ApiError &&
          failure.isConflict &&
          failure.code === 'version_conflict'
        ) {
          setConflict(failure);
          return;
        }
        if (failure instanceof ApiError && failure.fieldErrors.length > 0) {
          markHandled(failure);
          setError(failure.fieldErrors.map((e) => t(e.message_key, e.params)).join(' '));
          return;
        }
        problem.show(failure);
      })
      .finally(() => {
        setBusy(false);
      });
  };

  if (!open) {
    return (
      <EditableValue
        label={label}
        empty={empty}
        testId={`${testIdPrefix}-edit-${field}`}
        focusTrigger={returnFocus}
        onEdit={() => {
          setOpened({ version, value: saved });
          setValue(saved);
          setWhy('');
          setOpen(true);
          onEditing?.(1);
        }}
      >
        <span data-testid={`${testIdPrefix}-prop-${field}`}>{children}</span>
      </EditableValue>
    );
  }
  return (
    <Space
      ref={editor}
      direction="vertical"
      style={{ width: '100%' }}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && !busy) close();
      }}
    >
      {control({ value, set: setValue, id })}
      {opened !== null && !Object.is(opened.value, saved) && (
        <Typography.Text
          // The readable warning text (tones.ts, 4.5:1 or more in every mode): Ant Design's own
          // warning yellow was 1.90:1 at 12 px (lane C's #959 review).
          style={{ color: TAG_TONES[mode].warning.color }}
          role="status"
          data-testid={`${testIdPrefix}-changed-${field}`}
        >
          {t('layout.changed_meanwhile', { field: label })}
        </Typography.Text>
      )}
      {needsWhy && (
        <label htmlFor={`${id}-why`}>
          <Typography.Text type="secondary">{t('incidents.edit_reason')}</Typography.Text>
        </label>
      )}
      {needsWhy && (
        <Input
          id={`${id}-why`}
          value={why}
          count={lengthLimit(500)}
          onChange={(event) => {
            setWhy(event.target.value);
          }}
          data-testid={`${testIdPrefix}-why-${field}`}
        />
      )}
      {error !== null && (
        <Typography.Text type="danger" role="alert" data-testid={`${testIdPrefix}-error-${field}`}>
          {error}
        </Typography.Text>
      )}
      <FormProblem problem={problem} />
      <Space>
        <WriteButton
          size="small"
          type="primary"
          loading={busy}
          onClick={() => {
            submit(opened?.version ?? version);
          }}
          data-testid={`${testIdPrefix}-save-${field}`}
        >
          {t('actions.save')}
        </WriteButton>
        <Button
          size="small"
          onClick={() => {
            close();
          }}
          disabled={busy}
        >
          {t('actions.cancel')}
        </Button>
      </Space>
      <ConflictDialog
        open={conflict !== null}
        error={conflict}
        fieldLabel={conflictLabel}
        onReload={() => {
          setConflict(null);
          void reload().then(() => {
            close();
          });
        }}
        onKeepMine={() => {
          // Keep mine = save mine on top of theirs, as the dialog says.
          setConflict(null);
          void reload().then((fresh) => {
            if (fresh !== null) submit(fresh);
          });
        }}
      />
    </Space>
  );
}
