import { DownOutlined } from '@ant-design/icons';
import { Tabs as AntTabs, Dropdown, theme, type TabsProps } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';

import { useLabel } from '../appearance';

/**
 * A "More" menu for a tab row that does not fit (A-10, Haider 12-17: "all fit or a More menu";
 * before, QA 2026-11-11 F-06/V-04's scroll arrows). Ant Design's own overflow menu puts its
 * button inside the tab list, which may hold only tabs (axe aria-required-children), so it stays
 * hidden (AppearanceProvider); this one sits beside the list, outside it, at the row's end (the
 * left in RTL). It lists only the tabs not wholly in view, and choosing one opens it and brings
 * it into view. While the row overflows, its scrolling part is narrowed by the button's width on
 * the end side, so the button never covers a tab (the #402 smoke run: a click on a tab must never
 * be taken by a button). The keyboard moves through the tabs with the arrow keys; the focused tab
 * is scrolled into view, and the menu is reached by Tab.
 */
const WIDTH = 88;

interface Hidden {
  key: string;
  label: string;
}

function MoreMenu() {
  const t = useLabel();
  const { token } = theme.useToken();
  const anchor = useRef<HTMLSpanElement>(null);
  // The row's scrolling part, found once mounted; a ref, as its style is set from here.
  const wrapRef = useRef<HTMLElement | null>(null);
  const [over, setOver] = useState(false);
  const [rtl, setRtl] = useState(false);
  const [hidden, setHidden] = useState<Hidden[]>([]);
  // Where the row's scrolling part is, inside the tabs box: the button sits at its end, never
  // over the content beside the row (tabBarExtraContent).
  const [box, setBox] = useState({ top: 0, height: 0, left: 0, right: 0 });

  const measure = useCallback(() => {
    const wrap = wrapRef.current;
    if (wrap === null) return;
    const room = wrap.scrollWidth - wrap.clientWidth;
    // The room the button takes counts back in, so the row stops overflowing (and the button
    // goes) only once it fits without it.
    const narrowed = wrap.style.marginInlineEnd !== '' ? WIDTH : 0;
    const now = room - narrowed > 1 || (narrowed === 0 && room > 1);
    wrap.style.marginInlineEnd = now ? `${String(WIDTH)}px` : '';
    setOver(now);
    setRtl(getComputedStyle(wrap).direction === 'rtl');
    const seen = wrap.getBoundingClientRect();
    const out: Hidden[] = [];
    for (const tab of wrap.querySelectorAll<HTMLElement>('.ant-tabs-tab')) {
      const at = tab.getBoundingClientRect();
      if (at.left < seen.left - 1 || at.right > seen.right + 1) {
        const key = tab.getAttribute('data-node-key');
        if (key !== null) out.push({ key, label: tab.textContent });
      }
    }
    setHidden((before) =>
      // The labels count too: a language switch keeps the same tabs hidden, with new names
      // (#1061's e2e: "Workflows" stayed in the Arabic menu).
      JSON.stringify(before) === JSON.stringify(out) ? before : out,
    );
    const outer = wrap.closest('.ant-tabs')?.getBoundingClientRect();
    if (outer !== undefined) {
      setBox({
        top: seen.top - outer.top,
        height: seen.height,
        left: seen.left - outer.left,
        right: seen.right - outer.left,
      });
    }
  }, []);

  useEffect(() => {
    const tabs = anchor.current?.closest('.ant-tabs');
    // Only a row of tabs overflows sideways; tabs down the side keep Ant Design's own layout.
    const row =
      tabs !== null &&
      tabs !== undefined &&
      (tabs.classList.contains('ant-tabs-top') || tabs.classList.contains('ant-tabs-bottom'));
    const wrap = row
      ? (tabs.querySelector<HTMLElement>(':scope > .ant-tabs-nav .ant-tabs-nav-wrap') ?? null)
      : null;
    wrapRef.current = wrap;
    if (wrap === null) return undefined;
    // The first measure after the paint, then on every scroll and size change.
    const first = requestAnimationFrame(measure);
    // A focused tab keeps the row where it is. Ant Design's tab list resets the row's scroll
    // to the start on every tab focus (it scrolls by transform, which is off here), so a tab
    // pressed in a scrolled row slid away before the press ended and the click never landed
    // (the #402 smoke runs: the designer's Test tab, an incident's Automation tab). The scroll
    // is put back once its handler has run, before the pointer is released; keyboard focus then
    // brings the focused tab into view.
    const onFocus = (event: FocusEvent) => {
      const tab = event.target;
      if (!(tab instanceof HTMLElement)) return;
      const kept = wrap.scrollLeft;
      let keyboard: boolean;
      try {
        keyboard = tab.matches(':focus-visible');
      } catch {
        keyboard = false; // an engine without :focus-visible: never move on focus
      }
      queueMicrotask(() => {
        if (wrap.scrollLeft !== kept) wrap.scrollLeft = kept;
        if (keyboard) tab.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      });
    };
    // A pointer press never moves focus onto a tab: focusing one makes Ant Design reset the
    // row's scroll (above), and in a real browser the tab still slid out from under the press,
    // so the click never chose it (the #402 smoke runs). The click itself still chooses the tab;
    // the keyboard reaches tabs by Tab and the arrow keys as before.
    const onPress = (event: MouseEvent) => {
      if (
        event.button === 0 &&
        event.target instanceof Element &&
        event.target.closest('[role="tab"]')
      ) {
        event.preventDefault();
      }
    };
    wrap.addEventListener('scroll', measure, { passive: true });
    wrap.addEventListener('focusin', onFocus);
    wrap.addEventListener('mousedown', onPress, { capture: true });
    const watch = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(measure);
    watch?.observe(wrap);
    const list = wrap.querySelector('.ant-tabs-nav-list');
    if (list !== null) watch?.observe(list);
    return () => {
      cancelAnimationFrame(first);
      wrap.style.marginInlineEnd = '';
      wrap.removeEventListener('scroll', measure);
      wrap.removeEventListener('focusin', onFocus);
      wrap.removeEventListener('mousedown', onPress, { capture: true });
      watch?.disconnect();
    };
  }, [measure]);

  const open = (key: string) => {
    const row = anchor.current?.closest('.ant-tabs');
    const tab = row?.querySelector<HTMLElement>(
      `.ant-tabs-tab[data-node-key="${CSS.escape(key)}"]`,
    );
    // The tab's own click chooses it, controlled or not, as a press on it would.
    tab?.querySelector<HTMLElement>('[role="tab"]')?.click();
    tab?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  };
  return (
    <span ref={anchor} style={{ display: 'contents' }}>
      {over && (
        <Dropdown
          trigger={['click']}
          menu={{
            items: hidden.map((h) => ({ key: h.key, label: h.label })),
            onClick: ({ key }) => {
              open(key);
            },
          }}
          disabled={hidden.length === 0}
        >
          <button
            type="button"
            className="sx-tabs-more"
            aria-label={t('layout.tabs_more')}
            aria-haspopup="menu"
            data-testid="tabs-more"
            style={{
              position: 'absolute',
              top: box.top,
              height: box.height,
              // In the room at the row's end, never over it: physical places (measured on
              // screen), and the end is on the left in RTL.
              left: rtl ? box.left - WIDTH : box.right,
              zIndex: 2,
              width: WIDTH,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: 4,
              border: 'none',
              cursor: hidden.length > 0 ? 'pointer' : 'default',
              color: hidden.length > 0 ? token.colorText : token.colorTextDisabled,
              background: token.colorBgContainer,
            }}
          >
            {t('layout.tabs_more')}
            <DownOutlined style={{ fontSize: 10 }} />
          </button>
        </Dropdown>
      )}
    </span>
  );
}

/**
 * Ant Design's tabs with a "More" menu for the tabs a row that does not fit hides (A-10).
 * Use it for every tab row: Ant Design's own overflow menu is turned off app-wide.
 */
export function Tabs(props: TabsProps) {
  const { renderTabBar, style } = props;
  return (
    <AntTabs
      {...props}
      style={{ position: 'relative', ...style }}
      renderTabBar={(barProps, DefaultTabBar) => (
        <>
          {renderTabBar === undefined ? (
            <DefaultTabBar {...barProps} />
          ) : (
            renderTabBar(barProps, DefaultTabBar)
          )}
          <MoreMenu />
        </>
      )}
    />
  );
}

export type { TabsProps };
