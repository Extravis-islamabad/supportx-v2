import {
  AppstoreOutlined,
  BulbOutlined,
  ExclamationCircleOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Card,
  Flex,
  Grid as AntGrid,
  Input,
  Skeleton,
  Statistic,
  Typography,
} from 'antd';
import type { ReactNode } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';

import {
  portalKeys,
  useCatalogItemList,
  usePopularCatalogItems,
  usePortalSummary,
  useSession,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { usePersonalChannel } from '@supportx/realtime';
import { brandText, FROM_CONSOLE, useAppearance, useLabel, useLicence } from '@supportx/ui';

import { AnnouncementsList } from './announcements/AnnouncementsList';
import { Grid } from './catalog/cards';

// The home page's counts, refreshed live and on every catch-up (§8.3).
const SUMMARY = [...portalKeys.all, 'summary'] as const;

/** One of the three starting points (REQ-PRT-002 AC2). */
function Start({
  to,
  icon,
  title,
  hint,
  testId,
}: {
  to: string;
  icon: ReactNode;
  title: string;
  hint: string;
  testId: string;
}) {
  return (
    <Link to={to} data-testid={testId} style={{ display: 'block' }}>
      <Card hoverable style={{ height: '100%' }}>
        <Flex gap={12} align="flex-start">
          <span aria-hidden style={{ fontSize: 24 }}>
            {icon}
          </span>
          <Flex vertical gap={2}>
            <Typography.Text strong>{title}</Typography.Text>
            <Typography.Text type="secondary">{hint}</Typography.Text>
          </Flex>
        </Flex>
      </Card>
    </Link>
  );
}

/**
 * My open requests per kind and status, approvals waiting and open tasks; live on my channel.
 * With service requests licensed: their tile and the approvals tile too.
 */
function Summary({ serviceRequests }: { serviceRequests: boolean }) {
  const t = useLabel();
  const listFormat = useListFormat();
  const summary = usePortalSummary();
  const data = summary.data;
  // REQ-PRT-023: the summary's shape while it loads, so the page does not jump when it arrives.
  if (summary.isPending) {
    return (
      <Flex gap={12} wrap data-testid="portal-summary-loading" aria-busy="true">
        {[0, 1].map((n) => (
          <Card size="small" key={n} style={{ minWidth: 200 }}>
            <Skeleton active title={false} paragraph={{ rows: 2 }} />
          </Card>
        ))}
      </Flex>
    );
  }
  if (data === undefined) return null;
  // G1: one tile per "My requests" tab, counted as that tab lists them (open_by_type), so the
  // number on the tile is the number of rows the tab it opens shows.
  const tile = (kind: 'incident' | 'service_request', to: string, title: string) => {
    const rows = data.open_by_type.filter((e) => e.type === kind);
    return (
      <Link to={to} data-testid={`portal-summary-open-${kind}`}>
        <Card size="small">
          <Statistic title={title} value={rows.reduce((n, e) => n + e.count, 0)} />
          <Typography.Text type="secondary">
            {listFormat(rows.map((e) => `${t(`portal_status.${e.status}`)}: ${String(e.count)}`))}
          </Typography.Text>
        </Card>
      </Link>
    );
  };
  return (
    <section aria-labelledby="summary-heading" data-testid="portal-summary">
      <Typography.Title level={2} id="summary-heading">
        {t('portal.home.summary')}
      </Typography.Title>
      <Flex gap={12} wrap>
        {tile('incident', '/requests', t('portal.home.open_issues'))}
        {serviceRequests &&
          tile('service_request', '/service-requests', t('portal.home.open_service_requests'))}
        {/* As the menu's Approvals entry: only for someone who approves (Haider, 12-15). */}
        {serviceRequests &&
          (data.approvals > 0 || data.may_approve || data.decided_recently > 0) && (
            <Link to="/approvals" data-testid="portal-summary-approvals">
              <Card size="small">
                <Statistic title={t('portal.home.approvals')} value={data.approvals} />
              </Card>
            </Link>
          )}
        {data.tasks > 0 && (
          <Card size="small" data-testid="portal-summary-tasks">
            <Statistic title={t('portal.home.tasks')} value={data.tasks} />
          </Card>
        )}
      </Flex>
    </section>
  );
}

/** Featured and most requested items (REQ-CAT-027), shown when the tenant has the catalog. */
function Items() {
  const t = useLabel();
  const featured = useCatalogItemList({ featured: true });
  const popular = usePopularCatalogItems();
  const featuredItems = (featured.data ?? []).filter((i) => i.enabled).slice(0, 6);
  const shown = new Set(featuredItems.map((i) => i.id));
  const popularItems = (popular.data ?? []).filter((i) => !shown.has(i.id));
  if (featured.isPending || popular.isPending) {
    return (
      <div data-testid="portal-items-loading" aria-busy="true">
        <Skeleton active paragraph={{ rows: 3 }} />
      </div>
    );
  }
  return (
    <>
      {featuredItems.length > 0 && (
        <section aria-labelledby="featured-heading" data-testid="portal-featured">
          <Typography.Title level={2} id="featured-heading">
            {t('portal.home.featured')}
          </Typography.Title>
          <Grid items={featuredItems} />
        </section>
      )}
      {popularItems.length > 0 && (
        <section aria-labelledby="popular-heading" data-testid="portal-popular">
          <Typography.Title level={2} id="popular-heading">
            {t('portal.home.popular')}
          </Typography.Title>
          <Grid items={popularItems} />
        </section>
      )}
    </>
  );
}

/**
 * Portal home (WP-032 D1, REQ-PRT-002): a greeting with one search box, three starting points
 * (report an issue, request something, find an answer), a live summary of my requests,
 * approvals and tasks, featured and most requested items, and the announcements live for me.
 */
export function HomePage() {
  const t = useLabel();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { locale, mode, branding } = useAppearance();
  const welcome = brandText(branding, 'welcomeText', locale);
  const screens = AntGrid.useBreakpoint();
  // A phone, as the layout decides it: the short placeholder fits the narrow box (Haider 12-16).
  const phone = screens.md === false && (screens.xs === true || screens.sm === true);
  const session = useSession().data;
  const licence = useLicence();
  const catalog = licence.has('service_request');
  const [params] = useSearchParams();
  const fromConsole = `from=${params.get('from') ?? ''}` === FROM_CONSOLE;
  // Anything about my records or approvals: the counts follow within a second (AC1).
  usePersonalChannel(
    (event) => {
      if (event.covered === true) return; // the hook refreshed the counts already (§8.3)
      void queryClient.invalidateQueries({ queryKey: SUMMARY });
    },
    { covers: [SUMMARY] },
  );
  return (
    <>
      {fromConsole && (
        // Sent here from the console, which is for the service desk (D-129, QA10).
        <Alert
          type="info"
          showIcon
          closable
          message={t('portal.from_console')}
          style={{ marginBottom: 16 }}
          data-testid="portal-from-console"
        />
      )}
      {/* Welcome band in the brand gradient; white text on it reaches 4.97:1 at its lightest
          (branding.md). High contrast shows plain black on white instead. */}
      <section
        data-testid="portal-welcome"
        style={{
          borderRadius: 12,
          padding: '28px 32px',
          marginBottom: 32,
          ...(mode === 'high_contrast'
            ? { border: '2px solid #000000' }
            : {
                backgroundImage: `linear-gradient(90deg, ${branding.gradient[0]}, ${branding.gradient[1]})`,
                color: '#ffffff',
              }),
        }}
      >
        <Typography.Title level={1} style={{ color: 'inherit', marginTop: 0 }}>
          {t('home.title', { name: session?.user.display_name ?? '' })}
        </Typography.Title>
        {/* The tenant's welcome text only (WP-017, REQ-PRT-016). Haider 12-16: no portal name in
            the banner; the header already names the portal. */}
        {welcome !== undefined && (
          <Typography.Paragraph
            style={{ color: 'inherit', marginBottom: 0, fontSize: 16, whiteSpace: 'pre-line' }}
          >
            {welcome}
          </Typography.Paragraph>
        )}
        {/* QA-1221-2: the primary (brand-coloured) search button vanished into the brand gradient
            behind it (about 1:1, under WCAG 1.4.11's 3:1 for a control's edge), so only its icon
            showed, seemingly apart from the field; most visibly in Arabic. A plain button takes
            the field's own fill (white, or dark in dark mode): one field with its search icon. */}
        <Input.Search
          size="large"
          enterButton={
            <Button
              icon={<SearchOutlined />}
              aria-label={t('portal.search.title')}
              data-testid="portal-home-search-button"
            />
          }
          allowClear
          placeholder={t(phone ? 'portal.search.placeholder_phone' : 'portal.search.placeholder')}
          aria-label={t('portal.search.label')}
          data-testid="portal-home-search"
          style={{ marginTop: 16, maxWidth: 640 }}
          onSearch={(value) => {
            const text = value.trim();
            if (text !== '') void navigate(`/search?q=${encodeURIComponent(text)}`);
          }}
        />
      </section>
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))',
          gap: 12,
          marginBottom: 32,
        }}
      >
        <Start
          to="/requests/new"
          icon={<ExclamationCircleOutlined />}
          title={t('portal.home.report')}
          hint={t('portal.home.report_hint')}
          testId="portal-start-report"
        />
        {catalog && (
          <Start
            to="/catalog"
            icon={<AppstoreOutlined />}
            title={t('portal.home.request')}
            hint={t('portal.home.request_hint')}
            testId="portal-start-request"
          />
        )}
        <Start
          to="/search"
          icon={<BulbOutlined />}
          title={t('portal.home.answer')}
          hint={t('portal.home.answer_hint')}
          testId="portal-start-answer"
        />
      </div>
      <Flex vertical gap={32} style={{ marginBottom: 32 }}>
        <Summary serviceRequests={catalog} />
        {catalog && <Items />}
      </Flex>
      <AnnouncementsList level={2} />
    </>
  );
}
