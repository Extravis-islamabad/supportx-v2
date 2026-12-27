import { fireEvent, screen, waitFor } from '@testing-library/react';
import { ApiError } from '@supportx/api-client';
import { Input } from 'antd';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';

import { renderUi } from '../test/render';
import { contrastRatio } from '../tones';
import { HandedOff } from './handedOff';
import { InlineField } from './InlineField';

// R5-UX-13: one shared in-place editor for record panels, with a cue that it edits.

function field(save?: (changes: Record<string, unknown>, version: number) => Promise<unknown>) {
  return (
    <InlineField<string>
      field="site_id"
      label="Site"
      value="hq"
      version={4}
      save={save}
      reload={() => Promise.resolve(5)}
      conflictLabel={(name) => name}
      control={({ value, set, id }) => (
        <Input
          id={id}
          aria-label="Site"
          value={value}
          onChange={(event) => {
            set(event.target.value);
          }}
        />
      )}
    >
      Islamabad
    </InlineField>
  );
}

describe('InlineField', () => {
  it('an editable value shows it: a light edge at rest and a named pencil', () => {
    renderUi(field(() => Promise.resolve()));
    const value = screen.getByTestId('inline-prop-site_id').closest('.sx-editable');
    if (!(value instanceof HTMLElement)) throw new Error('no editable value');
    expect(value.style.boxShadow).toMatch(/^0 0 0 1px /);
    expect(screen.getByRole('button', { name: 'Edit Site' })).toBeTruthy();
  });

  it('with no save (read only or withheld) it is plain text, with no edge and no pencil', () => {
    renderUi(field(undefined));
    expect(screen.getByTestId('inline-prop-site_id').closest('.sx-editable')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Edit Site' })).toBeNull();
  });

  it('saves the change with the version read, and closes', async () => {
    const save = vi.fn(() => Promise.resolve());
    renderUi(field(save));
    fireEvent.click(screen.getByRole('button', { name: 'Edit Site' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Site' }), { target: { value: 'dxb' } });
    fireEvent.click(screen.getByTestId('inline-save-site_id'));
    await waitFor(() => {
      expect(save).toHaveBeenCalledWith({ site_id: 'dxb' }, 4);
    });
    await waitFor(() => {
      expect(screen.queryByTestId('inline-save-site_id')).toBeNull();
    });
  });

  it('Esc cancels without saving; a field error shows on the field', async () => {
    const save = vi.fn(() =>
      Promise.reject(
        new ApiError(
          422,
          {
            type: 'about:blank',
            title: 'Invalid',
            status: 422,
            code: 'validation_failed',
            message_key: 'errors.validation_failed',
            params: {},
            errors: [
              {
                field: 'body.site_id',
                code: 'not_found',
                message_key: 'errors.field.not_found',
                params: {},
              },
            ],
          },
          null,
        ),
      ),
    );
    renderUi(field(save));
    fireEvent.click(screen.getByRole('button', { name: 'Edit Site' }));
    fireEvent.keyDown(screen.getByRole('textbox', { name: 'Site' }), { key: 'Escape' });
    expect(screen.queryByTestId('inline-save-site_id')).toBeNull();
    expect(save).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Edit Site' }));
    fireEvent.click(screen.getByTestId('inline-save-site_id'));
    expect(await screen.findByTestId('inline-error-site_id')).toBeTruthy();
  });

  it('focus goes into the control on open and back to the pencil on close (lane C, #942)', async () => {
    renderUi(field(() => Promise.resolve()));
    fireEvent.click(screen.getByRole('button', { name: 'Edit Site' }));
    await waitFor(() => {
      expect(document.activeElement).toBe(screen.getByRole('textbox', { name: 'Site' }));
    });
    fireEvent.keyDown(screen.getByRole('textbox', { name: 'Site' }), { key: 'Escape' });
    await waitFor(() => {
      expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Edit Site' }));
    });
  });

  it('a save handed to a dialog closes quietly: no "Saved", no error (lane B, #942)', async () => {
    renderUi(field(() => Promise.reject(new HandedOff())));
    fireEvent.click(screen.getByRole('button', { name: 'Edit Site' }));
    fireEvent.click(screen.getByTestId('inline-save-site_id'));
    await waitFor(() => {
      expect(screen.queryByTestId('inline-save-site_id')).toBeNull();
    });
    expect(screen.queryByText('Saved.')).toBeNull();
    expect(screen.queryByTestId('inline-error-site_id')).toBeNull(); // no error in the row
    // The dialog that took over keeps focus: it is never pulled back to the pencil (lane B).
    expect(document.activeElement).not.toBe(screen.getByRole('button', { name: 'Edit Site' }));
  });

  it('P4: a change made meanwhile is said, and the save is based on what was opened (409, never an overwrite)', async () => {
    const save = vi.fn(() => Promise.resolve());
    function Harness() {
      const [record, setRecord] = useState({ value: 'hq', version: 4 });
      return (
        <>
          <button
            type="button"
            onClick={() => {
              setRecord({ value: 'dxb', version: 5 }); // someone else saved it (live update)
            }}
          >
            live update
          </button>
          <InlineField<string>
            field="site_id"
            label="Site"
            value={record.value}
            version={record.version}
            save={save}
            reload={() => Promise.resolve(record.version)}
            conflictLabel={(name) => name}
            control={({ value, set, id }) => (
              <Input
                id={id}
                aria-label="Site"
                value={value}
                onChange={(event) => {
                  set(event.target.value);
                }}
              />
            )}
          >
            {record.value}
          </InlineField>
        </>
      );
    }
    renderUi(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'Edit Site' }));
    expect(screen.queryByTestId('inline-changed-site_id')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'live update' }));
    const note = screen.getByTestId('inline-changed-site_id');
    expect(note.textContent).toContain('Site');
    // Readable on the light card (lane C's #959 review: antd's warning yellow was 1.90:1).
    const hex = (rgb: string) =>
      '#' +
      (rgb.match(/\d+/g) ?? [])
        .slice(0, 3)
        .map((n) => Number(n).toString(16).padStart(2, '0'))
        .join('');
    expect(contrastRatio(hex(note.style.color), '#ffffff')).toBeGreaterThanOrEqual(4.5);
    fireEvent.click(screen.getByTestId('inline-save-site_id'));
    await waitFor(() => {
      expect(save).toHaveBeenCalledWith({ site_id: 'hq' }, 4);
    });
  });
});
