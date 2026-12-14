import type { ReactNode } from 'react';

// A label that already ends in its own punctuation ("Is a licence needed?") takes no second
// colon from the details list ("?:", QA 12-14 R4-4). Ant Design draws that colon with ::after on
// the label cell, so one rule, added once, turns it off where the label carries its own.
const OWN = 'sx-own-colon';
const RULE = `.ant-descriptions .ant-descriptions-item-label:has(.${OWN})::after { content: none; }`;
const ENDS_OWN = /[?؟:：]\s*$/u;
let added = false;

function addRule(): void {
  if (added || typeof document === 'undefined') return;
  const style = document.createElement('style');
  style.setAttribute('data-sx', OWN);
  style.textContent = RULE;
  document.head.appendChild(style);
  added = true;
}

/** A question's text as a details-list label: no colon added after "?", "؟" or ":". */
export function questionLabel(text: string): ReactNode {
  if (!ENDS_OWN.test(text)) return text;
  addRule();
  return <span className={OWN}>{text}</span>;
}
