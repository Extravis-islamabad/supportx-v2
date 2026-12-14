import type {
  KbArticle,
  KbArticleRow,
  KbArticleType,
  KbLanguage,
  KbStep,
  KbTopic,
} from '@supportx/api-client';

// Knowledge screens (WP-033 session 3a): pure helpers, unit-tested without rendering.

export const LANGUAGES: readonly KbLanguage[] = ['en', 'ar'];

/** The reader's language for articles: Arabic for Arabic and Urdu screens, else English. */
export function articleLanguage(locale: string): KbLanguage {
  return locale === 'ar' || locale === 'ur' ? 'ar' : 'en';
}

/** A topic's name in the language, else in English, else in any language it has. */
export function topicName(topic: Pick<KbTopic, 'names'>, language: KbLanguage): string {
  const names = topic.names as Record<string, string | undefined>;
  return names[language] ?? names.en ?? Object.values(names).find(Boolean) ?? '';
}

/** A custom type's name from the admin, else the built-in label key's text via `t`. */
export function typeName(
  type: KbArticleType | undefined,
  code: string,
  language: KbLanguage,
  t: (key: string) => string,
): string {
  const names = (type?.names ?? {}) as Record<string, string | undefined>;
  return names[language] ?? (type?.builtin === false ? (names.en ?? code) : t(`kb_type.${code}`));
}

export interface TopicNode {
  key: string;
  title: string;
  topic: KbTopic;
  children: TopicNode[];
}

/** The topic tree, parents first and siblings in their order. */
export function topicTree(topics: readonly KbTopic[], language: KbLanguage): TopicNode[] {
  const byParent = new Map<string | null, KbTopic[]>();
  for (const topic of topics) {
    const parent = topics.some((t) => t.id === topic.parent_id) ? topic.parent_id : null;
    byParent.set(parent, [...(byParent.get(parent) ?? []), topic]);
  }
  const build = (parent: string | null): TopicNode[] =>
    (byParent.get(parent) ?? [])
      .slice()
      .sort(
        (a, b) =>
          a.sort_order - b.sort_order ||
          topicName(a, language).localeCompare(topicName(b, language)),
      )
      .map((topic) => ({
        key: topic.id,
        title: topicName(topic, language),
        topic,
        children: build(topic.id),
      }));
  return build(null);
}

/** The names from the top topic down to `id` (the article's place). */
export function topicPath(topics: readonly KbTopic[], id: string, language: KbLanguage): string[] {
  const byId = new Map(topics.map((t) => [t.id, t]));
  const path: string[] = [];
  let current = byId.get(id);
  while (current !== undefined && path.length < 10) {
    path.unshift(topicName(current, language));
    current = current.parent_id === null ? undefined : byId.get(current.parent_id);
  }
  return path;
}

/** The topic and everything below it (a deleted topic takes its subtopics along). */
export function subtreeIds(topics: readonly KbTopic[], id: string): Set<string> {
  const ids = new Set([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const topic of topics) {
      if (topic.parent_id !== null && ids.has(topic.parent_id) && !ids.has(topic.id)) {
        ids.add(topic.id);
        grew = true;
      }
    }
  }
  return ids;
}

export type Audience = KbArticle['audience'] & {
  inherited?: boolean;
  tech_all?: boolean;
  tech_groups?: string[];
  requesters?: 'none' | 'all' | 'selected';
  req_groups?: string[];
  req_sites?: string[];
  req_departments?: string[];
};

export interface UnitNames {
  groups: ReadonlyMap<string, string>;
  sites: ReadonlyMap<string, string>;
  departments: ReadonlyMap<string, string>;
}

/**
 * The audience in plain words (REQ-KB-045, 078): who reads it among technicians and requesters.
 * `list` joins names the language's way; a unit that no longer exists is left out.
 */
export function audienceWords(
  audience: Audience,
  units: UnitNames,
  t: (key: string, params?: Record<string, string>) => string,
  list: (items: string[]) => string,
): { technicians: string; requesters: string } {
  const named = (ids: readonly string[] | undefined, names: ReadonlyMap<string, string>) =>
    (ids ?? []).map((id) => names.get(id)).filter((name): name is string => name !== undefined);
  const groups = named(audience.tech_groups, units.groups);
  const technicians =
    audience.tech_all !== false
      ? t('knowledge.audience.all_technicians')
      : groups.length > 0
        ? t('knowledge.audience.groups', { names: list(groups) })
        : t('knowledge.audience.nobody');
  let requesters = t('knowledge.audience.no_requesters');
  if (audience.requesters === 'all') requesters = t('knowledge.audience.all_requesters');
  if (audience.requesters === 'selected') {
    const parts = [
      ...named(audience.req_groups, units.groups),
      ...named(audience.req_sites, units.sites),
      ...named(audience.req_departments, units.departments),
    ];
    requesters =
      parts.length > 0
        ? t('knowledge.audience.requesters_in', { names: list(parts) })
        : t('knowledge.audience.nobody');
  }
  return { technicians, requesters };
}

/** What the article page shows: the language asked for when it exists, else another one. */
export function shownLanguage(
  article: Pick<KbArticle, 'published' | 'drafts' | 'default_language'>,
  wanted: KbLanguage,
): KbLanguage {
  const has = (language: string) =>
    article.published[language] !== undefined || article.drafts[language] !== undefined;
  if (has(wanted)) return wanted;
  if (has(article.default_language)) return article.default_language as KbLanguage;
  return LANGUAGES.find(has) ?? wanted;
}

/** Headings of an article body, for its table of contents (h2-h4, in order). */
export function headings(html: string): { level: number; text: string; index: number }[] {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  return Array.from(doc.body.querySelectorAll('h2, h3, h4')).map((heading, index) => ({
    level: Number(heading.tagName.slice(1)),
    text: heading.textContent.trim(),
    index,
  }));
}

/** A history field in words: `version.ar.status` → "Arabic: status". */
export function historyField(
  field: string,
  t: (key: string, p?: Record<string, string>) => string,
) {
  const match = /^version\.(en|ar)\.(\w+)$/.exec(field);
  if (match !== null) {
    return t(`knowledge.history.version_${match[2] ?? ''}`, {
      language: t(`knowledge.language.${match[1] ?? ''}`),
    });
  }
  return t(`knowledge.field.${field}`);
}

/** Fields whose value is too long or is an ID: the history names the field only. */
const NAME_ONLY = new Set(['body_html', 'internal_note', 'topic_id', 'owner_id', 'parent_id']);
const TEXT_MAX = 80;

/**
 * One changed value as people read it (QA10-P4-04): codes labelled, dates local, keywords
 * listed, short text as typed. Null when only the field's name is shown (long text and IDs,
 * never a raw ID, rule d).
 */
export function historyValue(
  field: string,
  value: unknown,
  t: (key: string, p?: Record<string, string>) => string,
  formatDay: (day: string) => string,
  list: (items: string[]) => string,
): string | null {
  const what = /^version\.(?:en|ar)\.(\w+)$/.exec(field)?.[1] ?? field;
  if (NAME_ONLY.has(what) || what.endsWith('_id') || what.endsWith('_ids')) return null;
  if (value === null || value === undefined || value === '') return t('history.empty');
  if (typeof value === 'boolean') return t(value ? 'history.yes' : 'history.no');
  if (what === 'status' && typeof value === 'string') return t(`kb_version_status.${value}`);
  if ((what === 'type' || what === 'type_code') && typeof value === 'string') {
    return t(`kb_type.${value}`); // the history stores type_code (P6-01)
  }
  if ((what === 'review_on' || what === 'expires_on') && typeof value === 'string') {
    const day = value.slice(0, 10);
    return Number.isNaN(new Date(`${day}T00:00:00Z`).getTime()) ? null : formatDay(day);
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return t('history.empty');
    return what === 'keywords' ? list(value.map(String)) : null;
  }
  if (typeof value === 'string') {
    return value.length > TEXT_MAX ? `${value.slice(0, TEXT_MAX)}…` : value;
  }
  if (typeof value === 'number') return String(value);
  return null;
}

/** A linked record as the history names it: its display ID when known, else its kind. */
export type LinkedRecordName = (recordType: string, recordId: string) => string;

/**
 * One history change as a sentence (QA 12-09 P6-01: no raw code, ID or "x → x"); null when
 * nothing visible changed, so the line is left out.
 */
export function historyLine(
  kind: string,
  change: { field: string; old?: unknown; new?: unknown },
  t: (key: string, p?: Record<string, string>) => string,
  formatDay: (day: string) => string,
  list: (items: string[]) => string,
  recordName: LinkedRecordName,
): string | null {
  const { field } = change;
  const language = (code: string) => t(`knowledge.language.${code}`);
  if (field === 'draft' && typeof change.new === 'string') {
    // "ar:2": the Arabic draft, version 2, was started.
    const [code = '', number = ''] = change.new.split(':');
    return t('knowledge.history.draft_started', { language: language(code), number });
  }
  const published = /^version\.(en|ar)\.published$/.exec(field);
  if (published !== null && typeof change.new === 'number') {
    return t('knowledge.history.version_published_number', {
      language: language(published[1] ?? ''),
      number: String(change.new),
    });
  }
  if (field === 'record_link') {
    const value = change.new ?? change.old;
    if (typeof value !== 'string') return null;
    const [recordType = '', recordId = ''] = value.split(':');
    const record = recordName(recordType, recordId);
    return t(change.new != null ? 'knowledge.history.linked' : 'knowledge.history.unlinked', {
      record,
    });
  }
  const name = historyField(field, t);
  const before = historyValue(field, change.old, t, formatDay, list);
  const after = historyValue(field, change.new, t, formatDay, list);
  const created = kind === 'created' || change.old == null;
  if (after === null) {
    // Long text and IDs: the field is named, never its value (rule d).
    return t(created ? 'knowledge.history.field_set' : 'knowledge.history.field_changed', {
      field: name,
    });
  }
  if (created) return t('knowledge.history.set', { field: name, value: after });
  if (before === after) return null; // nothing a person could see changed
  return t('history.change', { field: name, old: before ?? t('history.empty'), new: after });
}

/**
 * Why a step is not available here, as a label key; null when it is. Buttons never vanish:
 * a person who may not use one sees it disabled with the reason (plan §9).
 */
export function stepBlocked(
  step: KbStep | 'delete' | 'edit',
  article: KbArticle,
  language: KbLanguage,
): string | null {
  const draft = article.drafts[language];
  const published = article.published[language];
  switch (step) {
    case 'edit':
      return article.can_edit ? null : 'knowledge.why.not_editor';
    case 'submit':
      if (!article.can_edit) return 'knowledge.why.not_editor';
      if (draft === undefined) return 'knowledge.why.no_draft';
      return draft.status === 'draft' ? null : 'knowledge.why.already_in_review';
    case 'approve':
    case 'reject':
      if (!article.can_approve) return 'knowledge.why.not_approver';
      if (draft?.status !== 'in_review') return 'knowledge.why.nothing_in_review';
      // Your own version while self-approval is off (QA6-KB-02): someone else approves it.
      if (step === 'approve' && (article.self_approval_blocked ?? []).includes(language)) {
        return 'knowledge.why.own_version';
      }
      return null;
    case 'withdraw':
      if (!article.can_withdraw) return 'knowledge.why.not_withdrawer';
      if (article.withdrawn) return 'knowledge.why.already_withdrawn';
      return published === undefined ? 'knowledge.why.not_published' : null;
    case 'still_correct':
      if (!article.can_edit) return 'knowledge.why.not_editor';
      return published === undefined ? 'knowledge.why.not_published' : null;
    case 'delete':
    case 'restore':
      return null; // the server checks knowledge.delete and answers with the reason
  }
}

/** Where a requester reads an article (the portal's knowledge page, WP-034). */
export const portalArticlePath = (id: string) => `/portal/knowledge/articles/${id}`;

/** Whether the row shows any flag: none, and no empty line is kept under the title (R4-25). */
export function hasArticleFlags(
  flags: Pick<KbArticleRow, 'expired' | 'withdrawn' | 'review_due'>,
): boolean {
  return flags.withdrawn || flags.expired || flags.review_due;
}
