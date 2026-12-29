import { App as AntApp, ConfigProvider, Grid, theme as antdTheme } from 'antd';
import dayjs from 'dayjs';
import updateLocale from 'dayjs/plugin/updateLocale';
import 'dayjs/locale/ar';
import 'dayjs/locale/ur';
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';

import { isRtlLocale, LabelsProvider, type Locale } from '@supportx/labels';

import { ANT_LOCALES } from './antdLocales';
import { TABLE_FADE_CSS } from './tableFade';
import { fontFaces, type UrduScript } from './fonts/fonts';
import {
  AppearanceContext,
  DEFAULT_DATES,
  intlLocaleFor,
  type DatePreferences,
  type Appearance,
  type Digits,
  type BrandingSource,
  type Direction,
} from './appearance';
import type { Density } from './density';
import { useDropdownFit } from './dropdownFit';
import { useUntabbedTableMeasureRows } from './tableMeasureRows';
import { useSelectAria } from './selectAria';
import { buildTheme, DEFAULT_BRANDING, type Branding, type ThemeMode } from './theme';
import { MODE_STORAGE_KEY, storedMode, systemMode } from './themeMode';

export interface AppearanceProviderProps {
  children: ReactNode;
  initialMode?: ThemeMode;
  initialLocale?: Locale;
  /** Per-tenant branding (WP-017); the Extravis default otherwise. */
  branding?: Partial<Branding>;
  /** Staff screens are compact (D-124); the portal keeps the comfortable default. */
  density?: Density;
}

/** Remembered choice, else the OS preference. */
function preferredMode(): ThemeMode {
  return storedMode() ?? systemMode();
}

/**
 * The tab icon follows the brand (WP-017): the tenant's favicon, or back to the SupportX files the
 * page was served with. The original links are remembered once so a cleared brand restores them.
 */
function useFavicon(brand: Branding): void {
  useEffect(() => {
    const links = [
      ...document.querySelectorAll<HTMLLinkElement>(
        'link[rel="icon"], link[rel="apple-touch-icon"]',
      ),
    ];
    for (const link of links) {
      link.dataset.defaultHref ??= link.getAttribute('href') ?? '';
      const touch = link.rel === 'apple-touch-icon';
      const wanted = touch ? brand.appleTouchIcon : brand.favicon;
      const href = wanted ?? link.dataset.defaultHref;
      if (link.getAttribute('href') !== href) link.setAttribute('href', href);
      if (!touch) {
        // A type or sizes attribute from the default files would be wrong for the tenant's ICO.
        if (wanted !== undefined) link.removeAttribute('type');
      }
    }
  }, [brand.favicon, brand.appleTouchIcon]);
}

/**
 * Page-wide rules Ant Design leaves to the app. No browser margin round the page (the layout,
 * and the sidebar's border, reach every edge: QA C3), and the scrollbar's place is kept when a
 * dialog hides it, so nothing moves sideways when a dialog opens (QA C5).
 */
// A table wider than the screen scrolls inside its own box, never the page (QA BUG-03, 390 px).
const PAGE_CSS =
  'html { scrollbar-gutter: stable; } body { margin: 0; } ' +
  // A record's ID that opens it reads as a link: underlined on hover and keyboard focus
  // (QA-1223-4: "I can't click any problem"). Its colour is the theme's link colour, set inline.
  '.sx-record-link:hover, .sx-record-link:focus-visible { text-decoration: underline; } ' +
  // Messages hold text only: clicks pass through to the page header under them, and resting
  // the pointer there no longer keeps them open (QA10-P4-19). Notifications keep their close.
  '.ant-message .ant-message-notice-content { pointer-events: none; } ' +
  // In a list page the page's own gaps space the header (16 px, Haider 2026-11-10); the
  // header's margin elsewhere is inline, hence the !important here.
  '.sx-list-page > .sx-page-header { margin-bottom: 0 !important; } ' +
  // Chips (Haider, 2026-11-10): the dot keeps a clear gap before its words, the dot and words
  // sit on one line, and two chips side by side never touch.
  '.ant-tag { display: inline-flex; align-items: center; gap: 4px; } ' +
  '.ant-tag > .ant-badge { margin-inline-end: 2px !important; line-height: 1; } ' +
  '.ant-tag + .ant-tag { margin-inline-start: 6px; } ' +
  // In a table cell a long chip stays inside its column, never over the next one.
  '.ant-table-cell .ant-tag { max-width: 100%; overflow: hidden; white-space: nowrap; } ' +
  // A list cell's text: cut at its own end, in its own direction, aligned as the column is.
  // An inline block: it sits at the column's start whatever its own direction, and cuts at its
  // own end once it is wider than the cell.
  '.sx-cell-text { display: inline-block; max-width: 100%; vertical-align: top; ' +
  'overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } ' +
  // Text for screen readers only (a name where the screen shows initials or an icon).
  '.sx-visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; ' +
  'clip: rect(0 0 0 0); white-space: nowrap; } ' +
  // An in-place edit (template A; QA 12-14 R5-UX-13): the value's pencil, at its end. Shown on
  // hover and while anything in the value has focus, and always where there is no hover
  // (touch); at rest the value's light edge (EditableValue) says it can be edited.
  '.sx-edit-trigger { border: 0; padding: 0 2px; background: none; cursor: pointer; ' +
  'color: inherit; opacity: 0; flex: none; line-height: 1; } ' +
  '.sx-editable:hover .sx-edit-trigger, .sx-editable:focus-within .sx-edit-trigger { opacity: 1; } ' +
  '@media (hover: none), (pointer: coarse) { .sx-edit-trigger { opacity: 1; } } ' +
  // No space before a label's colon (en typography; D-147 polish).
  '.ant-descriptions-item-label::after { margin-inline-start: 0 !important; } ' +
  // QA-BID-009: Ant Design hangs a text box's "0 / 2000" counter 22px below the box, where the
  // field's hint or error sits; with one below, the box keeps that room so neither covers the
  // other ("Impact details" at 390px). A field with no hint keeps the item's own margin for it.
  // Only a counter that shows: every lengthLimit() box carries the show-count class, and one
  // under its limit renders an empty counter, which needs no room (lane B's #1157 review).
  '.ant-form-item-control:has(.ant-form-item-additional) ' +
  '.ant-input-textarea-show-count:has(.ant-input-data-count:not(:empty)) ' +
  '{ margin-bottom: 22px; } ' +
  '.ant-table-content { overflow-x: auto; } ' +
  // A table that scrolls sideways fades out at the edge its rows go under, in the table's own
  // colour (--sx-table-fade, set from the theme), in both directions (tableFade.ts).
  TABLE_FADE_CSS +
  // Printing a record (WP-044c S1): the page's content only, without the navigation, the
  // header, the actions and anything marked not for print.
  '@media print { .ant-layout-sider, .ant-layout-header, [data-sx-no-print], ' +
  '.ant-btn, .ant-dropdown, .ant-float-btn { display: none !important; } ' +
  'body, .ant-layout { background: #fff !important; } } ' +
  // Text that only the printed copy carries (e.g. an article's version and date).
  '[data-sx-print-only] { display: none; } ' +
  '@media print { [data-sx-print-only] { display: revert !important; } } ' +
  // Printing a knowledge article (WP-060 S8, REQ-KB-068): the article alone, as a document.
  // Only while a page marked [data-sx-print-article] is shown, so other prints are unchanged:
  // the shell around the content (navigation, banners) and floating layers are left out, the
  // text is black on white with no coloured fills, and the direction and fonts stay the
  // page's own (the bundled Noto Sans Arabic above for Arabic text, D-137).
  '@media print { ' +
  'body:has([data-sx-print-article]) .ant-layout > :not(.ant-layout-content):not(.ant-layout), ' +
  'body:has([data-sx-print-article]) :is(.ant-drawer, .ant-modal-root, .ant-popover, ' +
  '.ant-tooltip, .ant-message, .ant-notification) { display: none !important; } ' +
  'body:has([data-sx-print-article]) .ant-layout-content { padding: 0 !important; ' +
  'max-width: none !important; } ' +
  '[data-sx-print-article] { page: sx-article; color: #000 !important; background: #fff !important; } ' +
  '[data-sx-print-article] * { color: #000 !important; background-color: transparent !important; ' +
  'box-shadow: none !important; } ' +
  // A record page's columns (RecordPage): the article only, without the properties panel.
  '[data-sx-print-article] [data-layout] { display: block !important; } ' +
  '[data-sx-print-article] [data-layout] > :not(main) { display: none !important; } ' +
  '[data-sx-print-article] :is(section, main) { border: 0 !important; padding: 0 !important; } ' +
  '[data-sx-print-article] a { text-decoration: underline; } ' +
  '[data-sx-print-article] img { max-width: 100% !important; break-inside: avoid; } ' +
  '[data-sx-print-article] :is(h1, h2, h3, h4) { break-after: avoid; } ' +
  '[data-sx-print-article] [lang="ar"] { font-family: \'Noto Sans Arabic\', Inter, sans-serif; } ' +
  "[data-sx-print-article] [lang=\"ur\"] { font-family: 'Noto Nastaliq Urdu', 'Noto Sans Arabic', Inter, sans-serif; } } " +
  '@page sx-article { margin: 18mm 16mm; } ' +
  // A table wider than its box shows that it scrolls: a real scrollbar, never an overlay one
  // that appears only while scrolling (QA 2026-11-05 V1: columns cut off with no cue).
  '.ant-table-content { scrollbar-width: thin; scrollbar-color: rgba(127, 127, 127, 0.55) transparent; } ' +
  '.ant-table-content::-webkit-scrollbar { height: 10px; } ' +
  '.ant-table-content::-webkit-scrollbar-thumb { background: rgba(127, 127, 127, 0.55); border-radius: 5px; } ' +
  // Tabs that do not fit scroll sideways instead of moving into a "more" menu: Ant Design puts
  // that menu's button inside the tab list, which may hold only tabs (axe aria-required-children,
  // the record at 390 px; UI pass 2).
  '.ant-tabs-nav-operations { display: none !important; } ' +
  '.ant-tabs > .ant-tabs-nav .ant-tabs-nav-wrap { overflow-x: auto; scrollbar-width: thin; } ' +
  '.ant-tabs > .ant-tabs-nav .ant-tabs-nav-list { transform: none !important; } ' +
  // Dropdown lists grow to fit their options in code (dropdownFit.ts: Ant Design's lists are
  // virtual, so CSS cannot size them by content); they never pass the screen.
  '.ant-select-dropdown { max-width: calc(100vw - 16px); } ' +
  // Multi-select tags show their whole text: no clipped descenders, readable Arabic and Urdu
  // (QA6S-SHELL-08: the single-line padding rule below no longer reaches them).
  '.ant-select-multiple .ant-select-selection-item { height: auto; min-height: 24px; ' +
  'line-height: 1.6; padding-block: 1px; } ' +
  '.ant-select-multiple .ant-select-selection-item-content { line-height: 1.6; } ' +
  // Option text wraps only between words ("Stacked bar", never "Sta / cked"); a single word
  // too long for the list ends in an ellipsis, its full text in the option's tooltip (title).
  // Room for the dots below Arabic-script letters wherever one line of user text is cut off
  // (QA 2026-11-04: "في" read as "فى"), whatever the UI language: the clip box (the padding
  // box) grows, and the equal negative margin keeps the layout exactly as it was. Two-line
  // clamps take the script's line height instead (clampLineHeight).
  '.ant-typography-ellipsis-single-line, .ant-card-head-title, .ant-select-single .ant-select-selection-item, ' +
  '.ant-select-item-option-content, .ant-menu-title-content ' +
  '{ padding-block: 0.25em; margin-block: -0.25em; } ' +
  '.ant-select-dropdown .ant-select-item-option .ant-select-item-option-content ' +
  '{ white-space: normal; word-break: normal; overflow-wrap: normal; overflow: hidden; ' +
  'text-overflow: ellipsis; }';

/**
 * Theme (light / dark / high contrast, brand seeds), text direction and language for everything
 * inside: Ant Design's ConfigProvider (+ its own locale), the labels provider and <html dir lang>.
 */
export function AppearanceProvider({
  children,
  initialMode,
  initialLocale = 'en',
  branding,
  density = 'comfortable',
}: AppearanceProviderProps) {
  const [mode, setModeState] = useState<ThemeMode>(() => initialMode ?? preferredMode());
  const [locale, setLocaleState] = useState<Locale>(initialLocale);
  const [urduScript, setUrduScript] = useState<UrduScript>('naskh');
  const [textScale, setTextScale] = useState(100);
  // The top bar's height at this text size, plus a gap: where toasts start.
  const belowHeader = Math.round((56 * textScale) / 100) + 8;
  const [digits, setDigits] = useState<Digits>('western');
  const [dates, setDatesState] = useState<DatePreferences>(DEFAULT_DATES);
  const setDates = useCallback((next: Partial<DatePreferences>) => {
    setDatesState((current) => ({ ...current, ...next }));
  }, []);
  const [direction, setDirection] = useState<Direction>(isRtlLocale(initialLocale) ? 'rtl' : 'ltr');

  useEffect(() => {
    document.documentElement.dir = direction;
    document.documentElement.lang = locale;
    document.documentElement.dataset.theme = mode;
    document.documentElement.dataset.textScale = String(textScale);
  }, [direction, locale, mode, textScale]);

  // Ant Design's pickers take month and weekday names from dayjs's global locale, and the first
  // day of the week from it too: the person's (else the organisation's) week start (P3-14).
  useEffect(() => {
    dayjs.extend(updateLocale);
    dayjs.updateLocale(locale, { weekStart: WEEK_START_DAY[dates.weekStart] });
    dayjs.locale(locale);
  }, [locale, dates.weekStart]);

  const [sources, setSources] = useState<Partial<Record<BrandingSource, Partial<Branding>>>>({});
  // The tenant's brand wins over the address's, both over the prop (tests) and the default.
  const brand = useMemo<Branding>(
    () => ({ ...DEFAULT_BRANDING, ...branding, ...sources.address, ...sources.tenant }),
    [branding, sources],
  );
  const setBranding = useCallback((source: BrandingSource, next: Partial<Branding> | undefined) => {
    setSources((current) => ({ ...current, [source]: next }));
  }, []);

  useFavicon(brand);
  useDropdownFit();
  // Tables' hidden measure rows hold copies of header controls: out of the tab order.
  useUntabbedTableMeasureRows();
  useSelectAria();
  const appearance = useMemo<Appearance>(
    () => ({
      mode,
      direction,
      locale,
      branding: brand,
      setMode: (next) => {
        setModeState(next);
        try {
          window.localStorage.setItem(MODE_STORAGE_KEY, next);
        } catch {
          // not persisted: still applied for this visit
        }
      },
      textScale,
      setTextScale,
      digits,
      setDigits,
      intlLocale: intlLocaleFor(locale, digits),
      setDirection,
      setBranding,
      urduScript,
      setUrduScript,
      dates,
      setDates,
      setLocale: (next) => {
        setLocaleState(next);
        setDirection(isRtlLocale(next) ? 'rtl' : 'ltr');
      },
    }),
    [mode, direction, locale, brand, setBranding, urduScript, textScale, digits, dates, setDates],
  );
  // Touch targets stay 40 px+ on phones in every app (R-03, the coordinator 12-21): the dense
  // console scale is for a mouse; below `md` (as AppShell decides a phone) controls are the
  // comfortable scale at the large size.
  const screens = Grid.useBreakpoint();
  const phone = screens.md === false && (screens.xs === true || screens.sm === true);
  const shownDensity: Density = phone ? 'comfortable' : density;
  const themeConfig = useMemo(
    () => buildTheme(mode, brand, locale, shownDensity, textScale, urduScript),
    [mode, brand, locale, shownDensity, textScale, urduScript],
  );
  // The page itself takes the theme, not only Ant Design's boxes: the background behind
  // everything (the loading screen, a short page) and the browser's own parts, its scrollbars
  // and form controls (QA 2026-11-12 V-01: a white splash in dark; V-02: a white scrollbar strip).
  const { pageBackground, tableBackground } = useMemo(() => {
    const token = antdTheme.getDesignToken(themeConfig);
    return { pageBackground: token.colorBgLayout, tableBackground: token.colorBgContainer };
  }, [themeConfig]);
  useEffect(() => {
    document.documentElement.style.colorScheme = mode === 'dark' ? 'dark' : 'light';
    document.body.style.background = pageBackground;
    // The colour a wide table fades into at its scrolling edge (R5-UX-18).
    document.documentElement.style.setProperty('--sx-table-fade', tableBackground);
  }, [mode, pageBackground, tableBackground]);

  return (
    <AppearanceContext.Provider value={appearance}>
      <style>{fontFaces(urduScript) + PAGE_CSS}</style>
      <LabelsProvider locale={locale}>
        <ConfigProvider
          direction={direction}
          locale={ANT_LOCALES[locale]}
          theme={themeConfig}
          componentSize={phone ? 'large' : undefined}
        >
          {/* Messages start below the header, never over its search field (UI pass 2, agreed
              with lane B); the header grows with the text size. Notifications stay top-right. */}
          <AntApp
            // Toasts open below the top bar, never over the user menu (#204 for messages;
            // QA6-SH-02 for the error notifications).
            message={{ top: belowHeader }}
            notification={{ top: belowHeader }}
          >
            {children}
          </AntApp>
        </ConfigProvider>
      </LabelsProvider>
    </AppearanceContext.Provider>
  );
}

// dayjs counts days from Sunday (0).
const WEEK_START_DAY: Record<DatePreferences['weekStart'], number> = {
  sunday: 0,
  monday: 1,
  saturday: 6,
};
