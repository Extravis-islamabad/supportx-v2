import type { AnnouncementsQuery } from './announcements';
import type { CisQuery } from './cmdb';
import type { NeighboursQuery } from './cmdbGraph';
import type { BookingsQuery, ConsumablesQuery } from './assetStock';
import type {
  AssetHistoryFilters,
  AssetLoansQuery,
  AssetProductsQuery,
  AssetRecordsQuery,
} from './assets';
import type { AuditEntriesQuery, SystemLogFilters } from './audit';
import type { IncidentSearchQuery, PossibleDuplicatesQuery, IncidentsQuery } from './incidents';
import type { KnowledgeQuery } from './knowledge';
import type { ReportDefinition } from './reports';
import type { UsersQuery } from './users';

/**
 * Query keys, one convention for every resource: [resource, scope, ...params].
 *   ['users']                       everything about users (invalidate after any user change)
 *   ['users', 'list', {filters}]    one list query
 *   ['users', 'detail', id]         one record
 * Realtime events (WP-011) patch or invalidate by these same keys (architecture.md §8.3).
 */
export const queryKeys = {
  session: ['auth', 'me'] as const,
  entitlements: ['entitlements'] as const,
  releaseFlags: ['release-flags'] as const,
  entitlementsPaused: ['entitlements', 'paused'] as const, // ADR-055: the read-only banner's list
  health: ['system', 'health'] as const,
  eventDelivery: ['system', 'event-delivery'] as const,
  // The server version for the About dialog (same endpoint as health, different data shape).
  version: ['system', 'version'] as const,
  access: {
    all: ['access'] as const,
    // WP-057 S5c-1b (D-188): under `access`, so the person's `access.changed` refreshes it.
    elsewhere: ['access', 'my-elsewhere'] as const,
    catalogue: ['access', 'catalogue'] as const,
    roles: ['access', 'roles'] as const,
    role: (id: string) => ['access', 'roles', id] as const,
    user: (id: string) => ['access', 'user', id] as const,
    // ADM-024 (C): why a person holds what they hold, and why they may open a record. Under
    // `access`, so a role, group or membership change (access.changed) refreshes them too.
    explained: (id: string, source: string) => ['access', 'user', id, 'explained', source] as const,
    record: (type: string, recordId: string, userId: string, action: string, source: string) =>
      ['access', 'record', type, recordId, userId, action, source] as const,
    units: (kind: 'sites' | 'groups') => ['access', kind] as const,
  },
  instance: {
    settings: ['instance', 'settings'] as const,
  },
  ai: {
    settings: ['ai', 'settings'] as const,
    summary: (recordType: string, id: string) => ['ai', 'summary', recordType, id] as const,
    calls: ['ai', 'calls'] as const,
    callList: (filters: object) => ['ai', 'calls', 'list', filters] as const,
    call: (id: string) => ['ai', 'calls', 'one', id] as const,
    maskPatterns: ['ai', 'mask-patterns'] as const,
    maskingReport: (days: number) => ['ai', 'masking-report', days] as const,
  },
  apiKeys: {
    all: ['api-keys'] as const,
    list: ['api-keys', 'list'] as const,
    rules: ['api-keys', 'rules'] as const,
    scopes: ['api-keys', 'scopes'] as const,
    owners: ['api-keys', 'owners'] as const,
  },
  identity: {
    all: ['identity'] as const,
    settings: ['identity', 'settings'] as const,
    // D-245: a QA tenant's dev-only quick sign-in switch (under `all`: the security page follows).
    quickSignIn: ['identity', 'quick-sign-in'] as const,
    sso: ['identity', 'sso'] as const,
    // WP-057 S5c-1b: a source's group mappings (under `access`'s refresh too: they give access).
    groupMappings: (kind: string, id: string) => ['identity', 'group-mappings', kind, id] as const,
    domains: ['identity', 'domains'] as const,
    signInAddresses: ['identity', 'sign-in-addresses'] as const,
    invitations: ['identity', 'invitations'] as const,
    personInvitations: (userId: string) => ['identity', 'invitations', userId] as const,
    mfa: ['identity', 'mfa'] as const,
    overview: ['identity', 'security-overview'] as const,
    networkRules: ['identity', 'network-rules'] as const,
    siteNetworks: ['identity', 'site-networks'] as const,
    ssoPolicy: ['identity', 'sso-policy'] as const,
    signIns: (filters: Record<string, unknown>) => ['identity', 'sign-ins', filters] as const,
    signInsAll: ['identity', 'sign-ins'] as const,
    accountSecurity: ['identity', 'account-security'] as const,
    mySessions: ['identity', 'sessions', 'mine'] as const,
    personSessions: (userId: string) => ['identity', 'sessions', userId] as const,
    test: (id: string, testId: string) => ['identity', 'sso', id, 'test', testId] as const,
  },
  branding: {
    all: ['branding'] as const,
    public: ['branding', 'public'] as const,
    current: ['branding', 'current'] as const,
    settings: ['branding', 'settings'] as const,
    domains: ['branding', 'domains'] as const,
    check: (primary: string | null, gradient: readonly [string, string] | null) =>
      ['branding', 'check', primary, gradient] as const,
  },
  assets: {
    all: ['assets'] as const, // one live `assets.catalogue_changed` refetches everything here
    settings: ['assets', 'settings'] as const,
    states: ['assets', 'states'] as const,
    lifeCycles: ['assets', 'life-cycles'] as const,
    productTypes: ['assets', 'product-types'] as const,
    products: (query: AssetProductsQuery) => ['assets', 'products', query] as const,
    records: (query: AssetRecordsQuery) => ['assets', 'records', query] as const,
    // WP-049b s4a: the tree's counts per view, and an asset's linked work items.
    typeCounts: (view: string) => ['assets', 'records', 'type-counts', view] as const,
    linked: (id: string) => ['assets', 'record', id, 'linked'] as const,
    record: (id: string) => ['assets', 'record', id] as const,
    history: (id: string) => ['assets', 'history', id] as const,
    moves: (id: string) => ['assets', 'moves', id] as const,
    // Under the record's key: a change to the asset refetches what the person may change (D-157).
    access: (id: string) => ['assets', 'record', id, 'access'] as const,
    disposal: (id: string) => ['assets', 'disposal', id] as const,
    holdings: (id: string) => ['assets', 'holdings', id] as const,
    links: (id: string) => ['assets', 'links', id] as const,
    components: (id: string) => ['assets', 'components', id] as const,
    groups: ['assets', 'groups'] as const,
    groupAssets: (id: string) => ['assets', 'groups', id] as const,
    mine: ['assets', 'mine'] as const,
    loans: ['assets', 'loans'] as const,
    loanList: (query: AssetLoansQuery) => ['assets', 'loans', query] as const,
    loanable: (q: string) => ['assets', 'loanable', q] as const,
    // WP-049b s1: consumables, minimum stock, bookings ahead.
    consumables: (query: ConsumablesQuery) => ['assets', 'consumables', query] as const,
    consumable: (id: string) => ['assets', 'consumable', id] as const,
    ledger: (id: string) => ['assets', 'ledger', id] as const,
    requestAllocations: (id: string) => ['assets', 'request-allocations', id] as const,
    stockRules: ['assets', 'stock-rules'] as const,
    bookings: (query: BookingsQuery) => ['assets', 'bookings', query] as const,
    availability: (query: { productId?: string; siteId?: string; q?: string }) =>
      ['assets', 'availability', query] as const,
    myBookings: ['assets', 'my-bookings'] as const,
    bookable: (q: string) => ['assets', 'bookable', q] as const,
    // WP-049b s2: money, notes and the filtered history.
    financials: (id: string) => ['assets', 'financials', id] as const,
    notes: (id: string) => ['assets', 'notes', id] as const,
    noteHistory: (id: string) => ['assets', 'note-history', id] as const,
    historyFiltered: (id: string, filters: AssetHistoryFilters) =>
      ['assets', 'history', id, filters] as const,
    // WP-049b s3: audits, labels, scans and the overdue-scan rule.
    audits: ['assets', 'audits'] as const,
    audit: (id: string) => ['assets', 'audit', id] as const,
    auditItemsAll: (id: string) => ['assets', 'audit-items', id] as const,
    auditItems: (id: string, discrepancies: boolean) =>
      ['assets', 'audit-items', id, discrepancies] as const,
    labelJobs: ['assets', 'label-jobs'] as const,
    labelPrintsAll: ['assets', 'label-prints'] as const,
    labelPrints: (assetId: string) => ['assets', 'label-prints', assetId] as const,
    scans: (id: string) => ['assets', 'scans', id] as const,
    overdueRule: ['assets', 'overdue-rule'] as const,
    overdueRuns: ['assets', 'overdue-runs'] as const,
    overdueStates: (typeIds: string[]) => ['assets', 'overdue-states', typeIds] as const,
  },
  costCentres: {
    all: ['cost-centres'] as const, // organization.cost_centre.changed refetches everything here
    list: (retired: boolean) => ['cost-centres', 'list', retired] as const,
  },
  contracts: {
    all: ['contracts'] as const,
    list: (query: object) => ['contracts', 'list', query] as const,
    detail: (id: string, trashed: boolean) => ['contracts', 'detail', id, trashed] as const,
    items: (id: string, kind: string) => ['contracts', 'items', id, kind] as const,
    types: ['contracts', 'types'] as const,
  },
  vendors: {
    all: ['vendors'] as const, // procurement.vendors_changed refetches everything here
    list: (activeOnly: boolean) => ['vendors', 'list', activeOnly] as const,
    // Item 34: under `vendors`, so procurement.vendors_changed ("contacts") refetches them.
    contacts: (id: string) => ['vendors', 'contacts', id] as const,
    // Item 34 S2: under `vendors` too, so "documents" on procurement.vendors_changed refetches.
    documents: (id: string) => ['vendors', 'documents', id] as const,
    expiring: ['vendors', 'documents', 'expiring'] as const,
    // Not under `vendors`: procurement.vendor_categories_changed refetches these alone.
    categories: ['vendor-categories'] as const,
  },
  procurementSettings: ['procurement', 'settings'] as const, // D-234: PO numbering
  purchaseOrders: {
    all: ['purchase-orders'] as const,
    list: (query: object) => ['purchase-orders', 'list', query] as const,
    detail: (id: string, trashed: boolean) => ['purchase-orders', 'detail', id, trashed] as const,
  },
  // WP-065 B3-3: the receive-only reads (purchase_orders.receive, no money) for the phone page.
  receivableOrders: {
    all: ['receivable-orders'] as const,
    list: (q: string) => ['receivable-orders', 'list', q] as const,
    detail: (id: string) => ['receivable-orders', 'detail', id] as const,
    codes: (id: string) => ['receivable-orders', 'detail', id, 'codes'] as const,
  },
  cmdb: {
    all: ['cmdb'] as const,
    types: ['cmdb', 'types'] as const,
    states: ['cmdb', 'states'] as const,
    settings: ['cmdb', 'settings'] as const,
    // WP-053 S4a: sync rules, their runs and which source wins.
    sync: {
      all: ['cmdb', 'sync'] as const,
      rules: ['cmdb', 'sync', 'rules'] as const,
      rule: (id: string) => ['cmdb', 'sync', 'rule', id] as const,
      fields: (typeId: string | null) => ['cmdb', 'sync', 'fields', typeId] as const,
      runs: (ruleId: string) => ['cmdb', 'sync', 'runs', ruleId] as const,
      run: (id: string) => ['cmdb', 'sync', 'run', id] as const,
      precedence: ['cmdb', 'sync', 'precedence'] as const,
    },
    list: (query: CisQuery) => ['cmdb', 'list', query] as const,
    detail: (id: string) => ['cmdb', 'detail', id] as const,
    history: (id: string) => ['cmdb', 'history', id] as const,
    picker: (search: string, typeId: string | null) => ['cmdb', 'picker', search, typeId] as const,
    // WP-053 S2: relationship types, maps, business views and versions.
    relationshipTypes: (forType: string | null) => ['cmdb', 'relationship-types', forType] as const,
    neighboursOf: (id: string) => ['cmdb', 'neighbours', id] as const,
    neighbours: (id: string, query: NeighboursQuery) => ['cmdb', 'neighbours', id, query] as const,
    subscribers: (id: string) => ['cmdb', 'subscribers', id] as const,
    downtimes: (id: string) => ['cmdb', 'downtimes', id] as const,
    // Its linked work items, per type and each type's pages (S5c, the Associations tab).
    linked: (id: string) => ['cmdb', 'linked', id] as const,
    impactOf: (id: string) => ['cmdb', 'impact', id] as const,
    impact: (id: string, direction: string, depth: number) =>
      ['cmdb', 'impact', id, direction, depth] as const,
    versions: (id: string) => ['cmdb', 'versions', id] as const,
    asOf: (id: string, at: string) => ['cmdb', 'versions', id, 'as-of', at] as const,
    compare: (id: string, from: number, to: number) =>
      ['cmdb', 'versions', id, 'compare', from, to] as const,
    views: ['cmdb', 'business-views'] as const,
    viewList: (baseCiId: string | null, search: string) =>
      ['cmdb', 'business-views', 'list', baseCiId, search] as const,
    view: (id: string) => ['cmdb', 'business-views', 'detail', id] as const,
    // 0175 part 2: what moving a CI to a type would drop.
    typeChangePreview: (id: string, typeId: string) =>
      ['cmdb', 'type-change-preview', id, typeId] as const,
  },
  announcements: {
    all: ['announcements'] as const,
    list: (query: AnnouncementsQuery) => ['announcements', 'list', query] as const,
    detail: (id: string) => ['announcements', 'detail', id] as const,
    history: (id: string) => ['announcements', 'history', id] as const,
    feed: ['announcements', 'feed'] as const,
    settings: ['announcements', 'settings'] as const,
    ownerCandidates: (search: string, include: string | null) =>
      ['announcements', 'owner-candidates', search, include] as const,
  },
  reports: {
    all: ['reports'] as const,
    library: ['reports', 'library'] as const,
    entity: (entity: string) => ['reports', 'entity', entity] as const,
    detail: (id: string) => ['reports', 'detail', id] as const,
    exports: ['reports', 'exports'] as const,
    schedules: ['reports', 'schedules'] as const,
    settings: ['reports', 'settings'] as const,
    // Every run, so a list signal can refresh all reports on screen at once.
    runs: ['reports', 'run'] as const,
    run: (definition: ReportDefinition | undefined) => ['reports', 'run', definition] as const,
  },
  dashboards: {
    all: ['dashboards'] as const,
    list: ['dashboards', 'list'] as const,
    detail: (ref: string) => ['dashboards', 'detail', ref] as const,
    roleHomes: ['dashboards', 'role-homes'] as const,
    catalogue: ['dashboards', 'catalogue'] as const,
  },
  incidents: {
    all: ['incidents'] as const,
    list: (query: IncidentsQuery) => ['incidents', 'list', query] as const,
    // Under 'list': whatever refreshes the lists refreshes searches (WP-027).
    search: (query: IncidentSearchQuery) => ['incidents', 'list', 'search', query] as const,
    // Under the list key: a list refresh (a record created or closed) refreshes them too.
    duplicates: (query: PossibleDuplicatesQuery) =>
      ['incidents', 'list', 'duplicates', query] as const,
    // Under 'list' too: a change that refreshes the lists refreshes the board's counts.
    board: (query: IncidentsQuery, groupBy: string) =>
      ['incidents', 'list', 'board', query, groupBy] as const,
    views: ['incidents', 'views'] as const,
    detail: (id: string) => ['incidents', 'detail', id] as const,
    // The entries have their own segment: with the actor filter last, "automation" was the
    // automation run log's key below, and choosing that filter crashed the page (QA P2-07).
    history: (id: string, actors: string) =>
      ['incidents', 'history', id, 'entries', actors] as const,
    // Under the record's history: whatever refreshes the history refreshes this (WP-029).
    automation: (id: string) => ['incidents', 'history', id, 'automation'] as const,
    // The SLA panel changes with every save, so it lives under the history too (WP-025).
    sla: (id: string) => ['incidents', 'history', id, 'sla'] as const,
    catalogue: ['incidents', 'catalogue'] as const,
    categories: ['incidents', 'categories'] as const,
    assignees: (groupId: string | null, search: string) =>
      ['incidents', 'assignees', groupId, search] as const,
    conversation: (id: string) => ['incidents', 'conversation', id] as const,
    followers: (id: string) => ['incidents', 'followers', id] as const,
    counters: ['incidents', 'counters'] as const,
    replyTemplates: ['incidents', 'reply-templates'] as const,
    templates: ['incidents', 'templates'] as const,
    listFields: ['incidents', 'list-fields'] as const,
    viewFilters: ['incidents', 'views', 'filters'] as const,
    savedViews: ['incidents', 'saved-views'] as const,
    // WP-046b S3a: the default row colouring and the shared-view audit (D-176).
    listDisplay: ['incidents', 'settings', 'list-display'] as const,
    viewAudit: ['incidents', 'saved-views', 'audit'] as const,
    listSetting: (viewKey: string) => ['incidents', 'list-settings', viewKey] as const,
    bulkJobs: ['incidents', 'bulk-jobs'] as const,
    bulkJob: (id: string) => ['incidents', 'bulk-jobs', id] as const,
    tasks: (id: string) => ['incidents', 'tasks', id] as const,
    myTasks: ['incidents', 'my-tasks'] as const,
    worklogs: (id: string) => ['incidents', 'worklogs', id] as const,
    timeAnalysis: (id: string) => ['incidents', 'time-analysis', id] as const,
    links: (id: string) => ['incidents', 'links', id] as const,
  },
  customFields: {
    all: ['custom-fields'] as const,
    list: (entity: string, removed: boolean) => ['custom-fields', entity, removed] as const,
    // One type's fields (0175): the entity's key plus the type, so the live message (which
    // invalidates every `custom-fields` key) reaches it too.
    forType: (entity: string, removed: boolean, typeId: string) =>
      ['custom-fields', entity, removed, typeId] as const,
  },
  audit: {
    all: ['audit'] as const,
    list: (query: AuditEntriesQuery) => ['audit', 'list', query] as const,
    entry: (id: string) => ['audit', 'entry', id] as const,
    status: ['audit', 'status'] as const,
    runs: ['audit', 'runs'] as const,
    settings: ['audit', 'settings'] as const,
    exports: ['audit', 'exports'] as const,
    saved: ['audit', 'saved'] as const,
    archives: ['audit', 'archives'] as const,
    restored: (id: string) => ['audit', 'restored', id] as const,
    personalDataAccessAll: ['audit', 'personal-data-access'] as const,
    personalDataAccess: (person: string, since?: string, until?: string) =>
      ['audit', 'personal-data-access', person, since ?? '', until ?? ''] as const,
    systemLogAll: ['audit', 'system-log'] as const,
    systemLog: (filters: SystemLogFilters) => ['audit', 'system-log', filters] as const,
  },
  files: {
    all: ['files'] as const,
    record: (recordType: string, recordId: string) =>
      ['files', 'record', recordType, recordId] as const,
    detail: (id: string) => ['files', 'detail', id] as const,
    rules: ['files', 'rules'] as const,
    usage: ['files', 'usage'] as const,
    status: ['files', 'status'] as const,
  },
  sla: {
    all: ['sla'] as const,
    calendars: ['sla', 'calendars'] as const,
    holidayLists: ['sla', 'holiday-lists'] as const,
    holidays: (listId: string, year: number) => ['sla', 'holidays', listId, year] as const,
    policies: (recordType: string) => ['sla', 'policies', recordType] as const,
    settings: (recordType: string) => ['sla', 'settings', recordType] as const,
    openRecords: (calendarId: string) => ['sla', 'open-records', calendarId] as const,
    // WP-048a S1: breach reasons, the tenant-wide settings, a site's mode.
    breachReasons: ['sla', 'breach-reasons'] as const,
    tenantSettings: ['sla', 'tenant-settings'] as const,
    site: (siteId: string) => ['sla', 'sites', siteId] as const,
    // WP-048a S2: a re-apply job (REQ-SLA-031).
    reapplyJob: (jobId: string) => ['sla', 'reapply-jobs', jobId] as const,
    reapplyCount: (recordType: string, policyId: string) =>
      ['sla', 'reapply-count', recordType, policyId] as const,
  },
  automation: {
    all: ['automation'] as const,
    fields: (recordType: string) => ['automation', 'fields', recordType] as const,
    rules: (recordType: string) => ['automation', 'rules', recordType] as const,
    routing: (recordType: string) => ['automation', 'routing', recordType] as const,
    routingSettings: (recordType: string) =>
      ['automation', 'routing-settings', recordType] as const,
    assignment: (groupId: string) => ['automation', 'assignment', groupId] as const,
    availability: (userIds: string[]) => ['automation', 'availability', ...userIds] as const,
    triggers: (recordType: string) => ['automation', 'triggers', recordType] as const,
    triggerEvents: (recordType: string) => ['automation', 'trigger-events', recordType] as const,
    transitions: (recordType: string) => ['automation', 'transitions', recordType] as const,
    loopStops: ['automation', 'loop-stops'] as const,
    runLogs: (recordType: string) => ['automation', 'run-log', recordType] as const,
    runLog: (recordType: string, automationId?: string, outcome?: string) =>
      ['automation', 'run-log', recordType, automationId ?? null, outcome ?? null] as const,
  },
  // Visual workflows (WP-048b S4): the list, one workflow, the palette, a test run.
  workflows: {
    all: ['workflows'] as const,
    list: (recordType: string) => ['workflows', 'list', recordType] as const,
    detail: (id: string) => ['workflows', 'detail', id] as const,
    nodeTypes: (recordType: string) => ['workflows', 'node-types', recordType] as const,
    testRun: (id: string) => ['workflows', 'test-run', id] as const,
    record: (type: string, id: string) => ['workflows', 'record', type, id] as const,
    runs: (query: object) => ['workflows', 'runs', query] as const,
    job: (id: string) => ['workflows', 'job', id] as const,
    versions: (id: string) => ['workflows', 'versions', id] as const,
    runAs: (id: string) => ['workflows', 'run-as', id] as const,
    version: (id: string, n: number, part: string) =>
      ['workflows', 'versions', id, n, part] as const,
  },
  connectors: {
    catalogue: ['connectors', 'catalogue'] as const,
    settings: ['connectors', 'settings'] as const, // D-041: the tenant's connector defaults
  },
  directories: {
    all: ['directories'] as const,
    ldap: ['directories', 'ldap'] as const, // under `all`: one live event refetches both
    groups: (id: string, query: string) => ['directories', 'groups', id, query] as const,
  },
  mailboxes: {
    all: ['mailboxes'] as const,
    waiting: (id: string) => ['mailboxes', 'waiting', id] as const,
    blockRules: ['mailboxes', 'block-rules'] as const,
  },
  notifications: {
    all: ['notifications'] as const,
    centre: ['notifications', 'centre'] as const,
    preferences: ['notifications', 'preferences'] as const,
    rules: ['notifications', 'rules'] as const,
    // WP-056 S1: a tenant's own templates, per language, and the shared layout.
    templates: ['notifications', 'templates'] as const,
    templateList: (language: string) => ['notifications', 'templates', 'list', language] as const,
    template: (eventCode: string, language: string) =>
      ['notifications', 'templates', 'one', eventCode, language] as const,
    templateVersions: (eventCode: string, language: string) =>
      ['notifications', 'templates', 'versions', eventCode, language] as const,
    layout: (language: string) => ['notifications', 'templates', 'layout', language] as const,
    // WP-056 S2c: a support group's own subscriptions (REQ-NTF-026).
    groupSubscriptions: (groupId: string) =>
      ['notifications', 'group-subscriptions', groupId] as const,
    status: ['notifications', 'status'] as const,
    mailStatus: ['notifications', 'mail-status'] as const, // the reply composer (REQ-INC-060)
    deliveries: (recordType: string, recordId: string) =>
      ['notifications', 'deliveries', recordType, recordId] as const,
  },
  knowledge: {
    all: ['knowledge'] as const,
    topics: ['knowledge', 'topics'] as const,
    types: ['knowledge', 'types'] as const,
    list: (query: KnowledgeQuery) => ['knowledge', 'list', query] as const,
    detail: (id: string) => ['knowledge', 'detail', id] as const,
    versions: (id: string) => ['knowledge', 'versions', id] as const,
    history: (id: string) => ['knowledge', 'history', id] as const,
    approvals: ['knowledge', 'approvals'] as const,
    settings: ['knowledge', 'settings'] as const,
    links: (id: string) => ['knowledge', 'links', id] as const,
    recordArticles: (type: string, id: string) => ['knowledge', 'record', type, id] as const,
    votes: (id: string) => ['knowledge', 'votes', id] as const,
    feedback: (id: string) => ['knowledge', 'feedback', id] as const,
    suggestions: (text: string, language: string) =>
      ['knowledge', 'suggestions', language, text] as const,
    // The portal's knowledge area (WP-060 S2): refetched together on "knowledge changed".
    portal: ['knowledge', 'portal'] as const,
    portalTopics: ['knowledge', 'portal', 'topics'] as const,
    portalHome: (language: string, topicId: string | undefined) =>
      ['knowledge', 'portal', 'home', language, topicId ?? null] as const,
    // The preview (WP-060 S6): its own root, so no knowledge refresh refetches it (each fetch
    // is audited; a preview is a snapshot taken when asked).
    preview: (id: string, site: string | null, group: string | null, department: string | null) =>
      ['knowledge-preview', id, site, group, department] as const,
  },
  organization: {
    all: ['organization'] as const,
    list: (kind: string) => ['organization', kind] as const,
  },
  people: {
    imports: ['users', 'imports'] as const,
    accessSettings: ['access', 'settings'] as const,
    reactivation: (id: string) => ['users', 'reactivation', id] as const,
  },
  users: {
    all: ['users'] as const,
    list: (query: UsersQuery) => ['users', 'list', query] as const,
    detail: (id: string) => ['users', 'detail', id] as const,
    // A person's cost per hour (money): its own key, never inside the person record's.
    costRates: (id: string) => ['users', 'cost-rates', id] as const,
  },
};
