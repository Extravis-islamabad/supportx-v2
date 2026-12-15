import { CloseOutlined } from '@ant-design/icons';
import { Button, Flex, Tooltip, theme } from 'antd';
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';

import { useLabel } from '../appearance';
import { SPACE, TYPE } from '../density';

const COLLAPSED = 'data-notices-collapsed';
const EXTRA = 'data-notice-extra';
const CRITICAL = '[data-notice-critical="true"]';

/**
 * The shell's notices (D-124, D-147): the banners decide for themselves whether to show, in order
 * of importance. One compact strip: the most important notice, and on the same line "N more"
 * to see the others in place, and a dismiss button that hides the strip until a notice is
 * added (never while a critical one shows). A page never starts below a wall of banners.
 *
 * "Showing" means having text: a banner with nothing to say may still render an empty box, which
 * never counts and never takes the visible place. A critical announcement takes that place
 * whatever its order, so it is never behind "N more notices".
 */
export function NoticeStack({ children, testId }: { children: ReactNode; testId?: string }) {
  const t = useLabel();
  const ref = useRef<HTMLDivElement>(null);
  const [count, setCount] = useState(0);
  const [open, setOpen] = useState(false);
  const [critical, setCritical] = useState(false);
  const [ownClose, setOwnClose] = useState(false);
  // The notices showing when the strip was dismissed, by their text (QA10-P3-10): the strip stays
  // hidden while only those show, through navigation and a notice that comes and goes, and comes
  // back when a new one appears. Kept for the tab's session (a reload keeps it too).
  const [texts, setTexts] = useState<string[]>([]);
  const [dismissed, setDismissed] = useState<ReadonlySet<string>>(readDismissed);
  const { token } = theme.useToken();
  // The tallest the strip has been while notices show: it never shrinks under the pointer when
  // a live notice gets shorter (a stalled service recovering), only when the last one goes
  // (QA 12-13 C-02: a click landed on the row that moved up).
  const strip = useRef<HTMLDivElement>(null);
  const [floor, setFloor] = useState(0);
  // The leading notice's own colour: the band, "N more" and the dismiss sit inside it, never on
  // the page's white beside a coloured notice (C-02 re-check).
  const [tone, setTone] = useState<string | null>(null);

  useLayoutEffect(() => {
    const element = ref.current;
    if (element === null) return undefined;
    // A banner that has nothing to say renders nothing (or an empty box): count only the
    // ones with text, so the line never promises notices that are not there.
    const update = () => {
      const showing = Array.from(element.children).filter(
        (child) => child.textContent.trim() !== '',
      );
      const first = showing.find((child) => child.querySelector(CRITICAL) !== null) ?? showing[0];
      for (const child of Array.from(element.children)) {
        // Attributes only (not observed), so marking never triggers another update.
        if (showing.includes(child) && child !== first) child.setAttribute(EXTRA, 'true');
        else child.removeAttribute(EXTRA);
      }
      setCount(showing.length);
      setTexts(showing.map((child) => child.textContent.trim()));
      setCritical(showing.some((child) => child.querySelector(CRITICAL) !== null));
      setOwnClose(first?.querySelector('.ant-alert-close-icon') != null);
      // The notice may be the alert itself (a bordered notice), or hold one (a banner).
      const alert = first?.matches('.ant-alert') ? first : first?.querySelector('.ant-alert');
      const colour = alert == null ? '' : window.getComputedStyle(alert).backgroundColor;
      setTone(colour === '' || colour === 'rgba(0, 0, 0, 0)' ? null : colour);
    };
    update();
    const observer = new MutationObserver(update);
    const box = strip.current;
    const sizes =
      box === null || typeof ResizeObserver === 'undefined'
        ? null
        : new ResizeObserver(() => {
            const height = box.getBoundingClientRect().height;
            setFloor((before) => (height > before ? height : before));
          });
    if (box !== null) sizes?.observe(box);
    // Class changes too: a notice changing type (or the theme) changes its colour.
    observer.observe(element, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ['class'],
    });
    return () => {
      observer.disconnect();
      sizes?.disconnect();
    };
  }, []);
  // The floor goes with the last notice: an empty strip takes no room.
  if (count === 0 && floor !== 0) setFloor(0);

  const collapsed = count > 1 && !open;
  // Dismissed until a notice is added: hiding the strip never hides news (D-147 global fix 3).
  // One × per line: a notice with its own close (an announcement's dismissal is stored for the
  // person) keeps it, and the strip's dismiss shows only for notices without one.
  const hidden =
    count > 0 && !critical && texts.every((text) => dismissed.has(text)) && dismissed.size > 0;
  return (
    <div data-testid={testId} data-notice-strip="true" hidden={hidden || undefined}>
      {/* Hidden notices stay mounted, so their own live state (and focus order) is kept. A
          compact strip: the banners lose their tall padding. On a phone the band itself keeps
          the page's 16 px gutter on both sides, whatever kind of notice it holds (logical
          padding, so right to left needs no rule of its own; QA 12-15 R5-UX-38 re-check). */}
      <style>{`[${COLLAPSED}="true"] > [${EXTRA}="true"] { display: none; }
[data-notice-strip] .ant-alert-banner { padding-block: 4px; }
@media (max-width: 575px) {
  [data-notice-strip] > div { padding-inline: 16px; }
}`}</style>
      {/* One band: the notice, "N more" and the dismiss sit together in the leading notice's
          colour, never loose on white beside a coloured box (C-02). */}
      <Flex
        ref={strip}
        align="center"
        // The floor holds only while the pointer is on the strip (so a click never lands on a row
        // that moved up); once it leaves, a band left taller by a notice that went shrinks (C-02
        // re-check).
        onPointerLeave={() => {
          if (floor !== 0) setFloor(0);
        }}
        style={{
          minWidth: 0,
          minHeight: count > 0 && floor > 0 ? floor : undefined,
          background: count > 0 ? (tone ?? token.colorBgContainer) : undefined,
          borderBottom: count > 0 ? `1px solid ${token.colorBorderSecondary}` : undefined,
        }}
      >
        <div ref={ref} style={{ flex: 1, minWidth: 0 }} {...{ [COLLAPSED]: String(collapsed) }}>
          {children}
        </div>
        {count > 1 && (
          <Button
            type="link"
            size="small"
            aria-expanded={open}
            onClick={() => {
              // Folding the others away is the person's own choice: the strip may shrink then.
              if (open) setFloor(0);
              setOpen(!open);
            }}
            data-testid={testId === undefined ? undefined : `${testId}-toggle`}
            style={{ flex: 'none', fontSize: TYPE.meta }}
          >
            {open ? t('layout.hide') : t('layout.notices_more', { count: count - 1 })}
          </Button>
        )}
        {count > 0 && !critical && !ownClose && (
          <Tooltip title={t('layout.notices_dismiss')}>
            <Button
              type="text"
              size="small"
              icon={<CloseOutlined />}
              aria-label={t('layout.notices_dismiss')}
              onClick={() => {
                const next = new Set([...dismissed, ...texts]);
                setDismissed(next);
                writeDismissed(next);
                setOpen(false);
              }}
              data-testid={testId === undefined ? undefined : `${testId}-dismiss`}
              style={{ flex: 'none', marginInline: SPACE.xs }}
            />
          </Tooltip>
        )}
      </Flex>
    </div>
  );
}

const DISMISSED_KEY = 'supportx.notices.dismissed';

// Per tab and best effort: storage can be missing or refuse (private windows); the strip then
// simply shows again after a reload.
function readDismissed(): ReadonlySet<string> {
  try {
    const raw = window.sessionStorage.getItem(DISMISSED_KEY);
    const parsed: unknown = raw === null ? [] : JSON.parse(raw);
    return new Set(Array.isArray(parsed) ? parsed.filter((v) => typeof v === 'string') : []);
  } catch {
    return new Set();
  }
}

function writeDismissed(texts: ReadonlySet<string>): void {
  try {
    window.sessionStorage.setItem(DISMISSED_KEY, JSON.stringify([...texts].slice(-50)));
  } catch {
    // Not stored: shown again after a reload, never an error.
  }
}
