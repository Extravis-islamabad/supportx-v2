import { describe, expect, it } from 'vitest';

import { fakeKbArticle } from '@supportx/api-client/testing';
import type { KbTopic, KbVersion } from '@supportx/api-client';

import {
  articleLanguage,
  audienceWords,
  hasArticleFlags,
  headings,
  historyField,
  historyLine,
  historyValue,
  shownLanguage,
  stepBlocked,
  subtreeIds,
  topicPath,
  topicTree,
  type UnitNames,
} from './model';

// WP-033 session 3a: the knowledge screens' rules, without rendering.

const topic = (id: string, parent: string | null, en: string, order = 0, ar?: string): KbTopic =>
  ({
    id,
    parent_id: parent,
    names: ar === undefined ? { en } : { en, ar },
    sort_order: order,
  }) as unknown as KbTopic;

const EN = (fakeKbArticle().published.en ?? {}) as KbVersion;

const TOPICS = [
  topic('net', null, 'Network', 1, 'الشبكة'),
  topic('mail', null, 'Mail', 0),
  topic('vpn', 'net', 'VPN', 0),
  topic('wifi', 'net', 'Wi-Fi', 1),
  topic('tokens', 'vpn', 'Tokens', 0),
];
const t = (key: string, params?: Record<string, string>) =>
  params === undefined ? key : `${key}(${Object.values(params).join('|')})`;
const list = (items: readonly string[]) => items.join(' & ');

describe('topics', () => {
  it('builds the tree in order, in the reader language, falling back to English', () => {
    const tree = topicTree(TOPICS, 'ar');
    expect(tree.map((n) => n.title)).toEqual(['Mail', 'الشبكة']);
    expect(tree[1]?.children.map((n) => n.title)).toEqual(['VPN', 'Wi-Fi']);
    expect(tree[1]?.children[0]?.children.map((n) => n.key)).toEqual(['tokens']);
  });

  it('names the path down to a topic and finds a subtree (never move under yourself)', () => {
    expect(topicPath(TOPICS, 'tokens', 'en')).toEqual(['Network', 'VPN', 'Tokens']);
    expect([...subtreeIds(TOPICS, 'net')].sort()).toEqual(['net', 'tokens', 'vpn', 'wifi']);
  });

  it('reads articles in Arabic on Arabic and Urdu screens', () => {
    expect(articleLanguage('ar')).toBe('ar');
    expect(articleLanguage('ur')).toBe('ar');
    expect(articleLanguage('en')).toBe('en');
  });
});

describe('REQ-KB-078: the audience in plain words', () => {
  const units: UnitNames = {
    groups: new Map([['g1', 'Network team']]),
    sites: new Map([['s1', 'Riyadh']]),
    departments: new Map([['d1', 'Finance']]),
  };

  it('says who reads it, by name, and leaves out units that are gone', () => {
    expect(
      audienceWords(
        {
          tech_all: false,
          tech_groups: ['g1', 'gone'],
          requesters: 'selected',
          req_sites: ['s1'],
          req_departments: ['d1'],
        },
        units,
        t,
        list,
      ),
    ).toEqual({
      technicians: 'knowledge.audience.groups(Network team)',
      requesters: 'knowledge.audience.requesters_in(Riyadh & Finance)',
    });
    expect(audienceWords({ tech_all: true, requesters: 'none' }, units, t, list)).toEqual({
      technicians: 'knowledge.audience.all_technicians',
      requesters: 'knowledge.audience.no_requesters',
    });
  });
});

describe('the article page', () => {
  it('shows the wanted language when it exists, else the default one', () => {
    const article = fakeKbArticle();
    expect(shownLanguage(article, 'ar')).toBe('en');
    const both = fakeKbArticle({
      drafts: { ar: { ...EN, language: 'ar', status: 'draft' } },
    });
    expect(shownLanguage(both, 'ar')).toBe('ar');
  });

  it('lists the headings for the table of contents', () => {
    expect(headings('<h2>One</h2><p>x</p><h3>Two</h3><h4>Three</h4>')).toEqual([
      { level: 2, text: 'One', index: 0 },
      { level: 3, text: 'Two', index: 1 },
      { level: 4, text: 'Three', index: 2 },
    ]);
  });

  it('labels history fields, version fields with their language', () => {
    expect(historyField('version.ar.status', t)).toBe(
      'knowledge.history.version_status(knowledge.language.ar)',
    );
    expect(historyField('review_on', t)).toBe('knowledge.field.review_on');
  });
});

describe('buttons never vanish: each says why it is off', () => {
  const published = fakeKbArticle();
  const inReview = fakeKbArticle({
    drafts: { en: { ...EN, number: 2, status: 'in_review' } },
  });

  it('a reader who may not edit', () => {
    const reader = fakeKbArticle({ can_edit: false });
    expect(stepBlocked('edit', reader, 'en')).toBe('knowledge.why.not_editor');
    expect(stepBlocked('approve', reader, 'en')).toBe('knowledge.why.not_approver');
    expect(stepBlocked('withdraw', reader, 'en')).toBe('knowledge.why.not_withdrawer');
  });

  it('the author: submit needs a draft, and a version in review is locked', () => {
    expect(stepBlocked('submit', published, 'en')).toBe('knowledge.why.no_draft');
    expect(stepBlocked('submit', inReview, 'en')).toBe('knowledge.why.already_in_review');
    expect(stepBlocked('still_correct', published, 'en')).toBeNull();
  });

  it('an approver decides only what is in review; withdraw needs something published', () => {
    const approver = { ...inReview, can_approve: true, can_withdraw: true };
    expect(stepBlocked('approve', approver, 'en')).toBeNull();
    expect(stepBlocked('reject', { ...published, can_approve: true }, 'en')).toBe(
      'knowledge.why.nothing_in_review',
    );
    expect(stepBlocked('withdraw', approver, 'ar')).toBe('knowledge.why.not_published');
    expect(stepBlocked('withdraw', { ...approver, withdrawn: true }, 'en')).toBe(
      'knowledge.why.already_withdrawn',
    );
  });
});

describe('QA10-P4-04: history values as people read them', () => {
  const t = (key: string, params?: Record<string, string>) =>
    params === undefined ? key : `${key}(${Object.values(params).join(',')})`;
  const fmt = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone: 'UTC' });
  const days = (day: string) => fmt.format(new Date(`${day}T00:00:00Z`));
  const list = (items: string[]) => items.join(' & ');

  it('labels codes, formats dates, lists keywords and hides long text and IDs', () => {
    expect(historyValue('version.en.status', 'in_review', t, days, list)).toBe(
      'kb_version_status.in_review',
    );
    expect(historyValue('type', 'how_to', t, days, list)).toBe('kb_type.how_to');
    expect(historyValue('review_on', '2026-12-01', t, days, list)).toBe('1 Dec 2026');
    expect(historyValue('keywords', ['vpn', 'wifi'], t, days, list)).toBe('vpn & wifi');
    expect(historyValue('version.ar.title', 'Reset', t, days, list)).toBe('Reset');
    expect(historyValue('version.en.body_html', '<p>x</p>', t, days, list)).toBeNull();
    expect(historyValue('topic_id', '0190-abc', t, days, list)).toBeNull();
    expect(historyValue('tech_groups', ['0190-abc'], t, days, list)).toBeNull();
    expect(historyValue('change_note', '', t, days, list)).toBe('history.empty');
  });
});

describe('QA 12-09 P6-01: every history line in plain words, never a code or an ID', () => {
  const t = (key: string, params?: Record<string, string>) =>
    params === undefined ? key : `${key}(${Object.values(params).join(',')})`;
  const fmt = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone: 'UTC' });
  const days = (day: string) => fmt.format(new Date(`${day}T00:00:00Z`));
  const list = (items: string[]) => items.join(' & ');
  const ID = '01a25cdc-9d5a-7000-8000-000000000001';
  const named = (type: string, id: string) => (id === ID ? 'INC-89' : `work_item_type.${type}`);
  const line = (kind: string, field: string, old: unknown, next: unknown) =>
    historyLine(kind, { field, old, new: next }, t, days, list, named);

  it('labels the type the history stores (type_code)', () => {
    expect(line('created', 'type_code', null, 'how_to')).toBe(
      'knowledge.history.set(knowledge.field.type_code,kb_type.how_to)',
    );
    expect(line('updated', 'type_code', 'how_to', 'troubleshooting')).toBe(
      'history.change(knowledge.field.type_code,kb_type.how_to,kb_type.troubleshooting)',
    );
  });

  it('says a draft was started in a language, never "ar:1"', () => {
    expect(line('updated', 'draft', null, 'ar:1')).toBe(
      'knowledge.history.draft_started(knowledge.language.ar,1)',
    );
  });

  it('says which version was published, never "published: 1"', () => {
    expect(line('updated', 'version.en.published', null, 1)).toBe(
      'knowledge.history.version_published_number(knowledge.language.en,1)',
    );
    expect(line('updated', 'version.en.published', 1, 2)).toBe(
      'knowledge.history.version_published_number(knowledge.language.en,2)',
    );
  });

  it('names a linked record by its display ID, or its kind when not shown, never its UUID', () => {
    expect(line('child_added', 'record_link', null, `incident:${ID}`)).toBe(
      'knowledge.history.linked(INC-89)',
    );
    const gone = line('child_removed', 'record_link', `incident:0190-other`, null);
    expect(gone).toBe('knowledge.history.unlinked(work_item_type.incident)');
    expect(gone).not.toContain('0190');
  });

  it('a field whose value is long text or an ID says it changed, never a bare name', () => {
    expect(line('updated', 'topic_id', 'a', 'b')).toBe(
      'knowledge.history.field_changed(knowledge.field.topic_id)',
    );
    expect(line('created', 'internal_note', null, 'secret text')).toBe(
      'knowledge.history.field_set(knowledge.field.internal_note)',
    );
  });

  it('leaves out a line where nothing visible changed ("In review → In review")', () => {
    expect(line('updated', 'version.en.status', 'in_review', 'in_review')).toBeNull();
    expect(line('updated', 'version.en.status', 'draft', 'in_review')).toBe(
      'history.change(knowledge.history.version_status(knowledge.language.en),' +
        'kb_version_status.draft,kb_version_status.in_review)',
    );
  });
});

describe('hasArticleFlags (R4-25)', () => {
  it('is false for a row with no flag, so no empty line sits under its title', () => {
    expect(hasArticleFlags({ expired: false, withdrawn: false, review_due: false })).toBe(false);
    expect(hasArticleFlags({ expired: true, withdrawn: false, review_due: false })).toBe(true);
    expect(hasArticleFlags({ expired: false, withdrawn: true, review_due: false })).toBe(true);
    expect(hasArticleFlags({ expired: false, withdrawn: false, review_due: true })).toBe(true);
  });
});
