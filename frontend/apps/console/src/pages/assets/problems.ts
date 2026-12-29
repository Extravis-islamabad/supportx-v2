import { useState } from 'react';

import { ApiError } from '@supportx/api-client';
import { reportError, useLabel } from '@supportx/ui';

import { fieldMessages, refusalMessages } from '../admin/incidents/helpers';

/**
 * A save's refusals for the form that made it (field problems, a full plan, a taken tag), shown
 * once there; a conflict or an outage is reported as everywhere else.
 */
export function useAssetSaveProblems() {
  const t = useLabel();
  const [problems, setProblems] = useState<string[]>([]);
  /**
   * `onTheirField`: the fields whose problems the form shows under their own input (a disposed
   * asset's reason, QA-BID-005), never listed a second time on top.
   */
  const showBeside = (error: unknown, onTheirField: readonly string[]) => {
    const fields = fieldMessages(t, error);
    const shown = refusalMessages(t, error, fields);
    if (shown.length === 0) {
      reportError(error);
      return;
    }
    if (fields.length === 0 || !(error instanceof ApiError)) {
      setProblems(shown);
      return;
    }
    setProblems(
      error.fieldErrors
        .filter((f) => !onTheirField.includes(f.field))
        .map((f) => t(f.message_key, f.params ?? {})),
    );
  };
  return {
    problems,
    show: (error: unknown) => {
      showBeside(error, []);
    },
    showBeside,
    clear: () => {
      setProblems([]);
    },
  };
}
