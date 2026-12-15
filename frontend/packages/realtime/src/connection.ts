import { Centrifuge, UnauthorizedError, type Subscription } from 'centrifuge';

import {
  ApiError,
  currentApiOrigin,
  fetchConnectionToken,
  fetchSubscriptionToken,
} from '@supportx/api-client';

import type { ConnectionStatus, PresenceMember, RealtimeMessage } from './types';
import { duringCatchUp } from './catchup';

/** Disconnect code the server uses after an access change (backend app/shared/realtime). */
export const ACCESS_CHANGED = 4000;
// The server ended the person's sessions (an admin's sign-out, a vendor support grant's end): the
// backend's SESSION_ENDED disconnect code (app/shared/realtime/centrifugo.py).
export const SESSION_ENDED = 4001;
// centrifuge-js's `disconnectedCodes.unauthorized`: the connection token was refused (401/403).
const UNAUTHORIZED = 1;
/** Without a connection for this long, screens fall back to timed refreshes. */
/** How far the refetch after an access change is spread, at random (ms; lane C's #513 note). */
export const ACCESS_REFETCH_SPREAD_MS = 3000;
export const FALLBACK_AFTER_MS = 10_000;
export const POLL_INTERVAL_MS = 15_000;
/** A followed channel that was refused or ended is tried again after these delays (then every last one). */
export const RETRY_DELAYS_MS = [2_000, 5_000, 10_000, 30_000] as const;

/**
 * A channel the API refuses (code 1, unauthorized) is asked again only these few times, quietly:
 * enough for an access cache that was stale after a permission change (QA BUG-02), never for
 * ever with a "paused" banner (QA 12-14 R4-1, R5-1b: an approver on a request channel they may
 * not follow, a CI address that doesn't exist). The screen works without the channel.
 */
export const DENIED_RETRY_DELAYS_MS = [2_000, 5_000, 10_000] as const;

type MessageListener = (message: RealtimeMessage) => void;
type PresenceListener = (members: PresenceMember[]) => void;

interface ChannelEntry {
  subscription: Subscription;
  listeners: Set<MessageListener>;
  presenceListeners: Set<PresenceListener>;
  members: Map<string, PresenceMember>;
  presence: boolean;
  denied: boolean;
  /** Not subscribed although a screen follows it: refused, or ended by the server. */
  lost: boolean;
  /** Live at least once: the first `subscribed` catches up on what changed before it (§8.3). */
  liveOnce: boolean;
  retries: number;
  retryTimer: ReturnType<typeof setTimeout> | null;
  /** Refused since it was last live: catch up when it comes back, without a banner meanwhile. */
  refused: boolean;
}

/** What centrifuge-js needs from us; tests replace it with a fake. */
export type ClientFactory = (getToken: () => Promise<string>) => Centrifuge;

/** WebSocket first; HTTP streaming, then SSE when a proxy blocks WebSockets (§8.3). */
export const defaultClientFactory: ClientFactory = (getToken) => {
  // The mobile app talks to a server chosen at run time (D-157); the web to its own page.
  const { location } = globalThis as { location?: { origin?: string } };
  const origin = currentApiOrigin() ?? location?.origin ?? '';
  const ws = origin.replace(/^http/, 'ws');
  return new Centrifuge(
    [
      { transport: 'websocket', endpoint: `${ws}/connection/websocket` },
      { transport: 'http_stream', endpoint: `${origin}/connection/http_stream` },
      { transport: 'sse', endpoint: `${origin}/connection/sse` },
    ],
    {
      getToken,
      emulationEndpoint: `${origin}/emulation`,
      minReconnectDelay: 500,
      maxReconnectDelay: 10_000,
    },
  );
};

let activeFactory: ClientFactory = defaultClientFactory;

/** Replace the client factory app-wide (app test setups use `inertClientFactory`). */
export function setDefaultClientFactory(factory: ClientFactory): void {
  activeFactory = factory;
}

/** A client that never connects: for app-level tests that do not exercise realtime. */
export const inertClientFactory: ClientFactory = () => {
  const subscription = {
    on: () => subscription,
    subscribe: () => undefined,
    unsubscribe: () => undefined,
    presence: () => Promise.resolve({ clients: {} }),
  };
  const client = {
    on: () => client,
    newSubscription: () => subscription,
    getSubscription: () => null,
    removeSubscription: () => undefined,
    connect: () => undefined,
    disconnect: () => undefined,
  };
  return client as unknown as Centrifuge;
};

function denial(error: unknown): never {
  // 401: the session ended; 403: the policy layer said no. Either way stop asking.
  if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
    throw new UnauthorizedError(error.message);
  }
  throw error;
}

function isMessage(data: unknown): data is RealtimeMessage {
  return (
    typeof data === 'object' &&
    data !== null &&
    typeof (data as { type?: unknown }).type === 'string' &&
    Array.isArray((data as { ids?: unknown }).ids)
  );
}

/**
 * One realtime connection for one session (tenant + user): the Centrifugo client, the channels
 * screens follow (shared and reference-counted), presence, and the status shown to the user.
 */
export class RealtimeConnection {
  readonly client: Centrifuge;
  private readonly channels = new Map<string, ChannelEntry>();
  private readonly statusListeners = new Set<(status: ConnectionStatus) => void>();
  private readonly reconnectListeners = new Set<(code: number) => void>();
  private readonly endedListeners = new Set<() => void>();
  private status: ConnectionStatus = 'connecting';
  private clientId: string | null = null;
  private fallbackTimer: ReturnType<typeof setTimeout> | null = null;
  private pollTimer: ReturnType<typeof setInterval> | null = null;
  private transport: string | null = null;
  // One connection per tab (QA BUG-02): screens acquire and release it; the last release closes it
  // on the next tick, so React StrictMode's unmount-and-remount in development reuses the live
  // connection instead of closing it and opening a second one.
  private holders = 0;
  private started = false;
  private closeTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnects = 0;
  // The session is over (4001, or the token refused with 401): never reconnect again.
  private ended = false;
  // The last connection-token answer was 401 (the session ended), not 403 or a failure.
  private tokenSessionEnded = false;

  constructor(factory: ClientFactory = activeFactory) {
    this.client = factory(() =>
      fetchConnectionToken().then(
        (token) => {
          this.tokenSessionEnded = false;
          return token;
        },
        (error: unknown) => {
          this.tokenSessionEnded = error instanceof ApiError && error.status === 401;
          return denial(error);
        },
      ),
    );
    this.client.on('connecting', (ctx) => {
      this.setStatus(this.status === 'connected' ? 'reconnecting' : this.status);
      this.armFallback();
      for (const listener of this.reconnectListeners) listener(ctx.code);
      // The server ended the session: tell the screens, and stop (no reconnect loop).
      if (ctx.code === SESSION_ENDED) this.end();
    });
    this.client.on('connected', (ctx) => {
      const wasPolling = this.status === 'polling';
      this.clientId = ctx.client;
      this.transport = ctx.transport;
      this.clearTimers();
      this.reconnects = 0;
      this.setStatus(this.anyLost() ? 'limited' : 'connected');
      if (wasPolling) this.refreshAll(); // reconcile what changed while we were polling
      // A (re)connection, which is also how an access change arrives (code 4000): channels that
      // were refused and stopped asking try again with fresh tokens and a fresh set of quiet
      // retries, so a role added later brings them back live without leaving the page.
      for (const entry of this.channels.values()) {
        if (entry.denied && entry.retryTimer === null) {
          entry.retries = 0;
          entry.subscription.subscribe();
        }
      }
    });
    this.client.on('disconnected', (ctx) => {
      this.clearTimers();
      // The token was refused with 401: the session is over. Screens learn it now, not at their
      // next request (lane B's condition 6 on #566: the console signs out). A 403, a network
      // drop, a timeout or a 5xx is not an ended session: those keep retrying as before.
      if (ctx.code === UNAUTHORIZED && this.tokenSessionEnded) this.end();
      if (this.ended) {
        this.setStatus('offline');
        return;
      }
      // Dropped while screens still use it (token refused, server ended it): show "reconnecting"
      // and try again with backoff, never silently offline (QA BUG-02). Closed on purpose: offline.
      if (this.started) {
        this.setStatus('reconnecting');
        this.scheduleReconnect();
      } else {
        this.setStatus('offline');
      }
    });
  }

  connect(): void {
    this.started = true;
    this.setStatus('connecting');
    this.armFallback();
    this.client.connect();
  }

  /** A screen starts using the connection: connects once, cancels a pending close. */
  acquire(): void {
    this.holders += 1;
    if (this.closeTimer !== null) clearTimeout(this.closeTimer);
    this.closeTimer = null;
    if (!this.started) this.connect();
  }

  /** A screen stops using it; the last one closes it on the next tick unless someone re-acquires. */
  release(): void {
    this.holders = Math.max(0, this.holders - 1);
    if (this.holders > 0 || this.closeTimer !== null) return;
    this.closeTimer = setTimeout(() => {
      this.closeTimer = null;
      if (this.holders === 0) this.close();
    }, 0);
  }

  close(): void {
    this.clearTimers();
    if (this.reconnectTimer !== null) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
    if (this.closeTimer !== null) clearTimeout(this.closeTimer);
    this.closeTimer = null;
    for (const entry of this.channels.values()) this.stopRetry(entry);
    this.started = false;
    this.channels.clear(); // first: the disconnect's unsubscribe events must not schedule retries
    this.client.disconnect();
  }

  get currentStatus(): ConnectionStatus {
    return this.status;
  }

  get currentTransport(): string | null {
    return this.transport;
  }

  get ownClientId(): string | null {
    return this.clientId;
  }

  onStatus(listener: (status: ConnectionStatus) => void): () => void {
    this.statusListeners.add(listener);
    return () => this.statusListeners.delete(listener);
  }

  /** Called with the reason code whenever the connection starts (re)connecting. */
  /** The session ended on the server (4001), or the connection's token was refused. */
  onEnded(listener: () => void): () => void {
    this.endedListeners.add(listener);
    return () => this.endedListeners.delete(listener);
  }

  /** Once: no more reconnects, the client closed, the screens told (they ask for the session). */
  private end(): void {
    if (this.ended) return;
    this.ended = true;
    this.clearTimers();
    if (this.reconnectTimer !== null) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
    this.client.disconnect();
    for (const listener of this.endedListeners) listener();
  }

  onReconnect(listener: (code: number) => void): () => void {
    this.reconnectListeners.add(listener);
    return () => this.reconnectListeners.delete(listener);
  }

  /**
   * Follow `channel`: `listener` gets every message. When missed messages cannot be recovered
   * (history too short, long disconnect) it gets a `{type: 'refresh'}` message instead, which
   * screens treat as "refetch what you show" (architecture.md §8.3).
   */
  join(channel: string, listener: MessageListener, presence = false): () => void {
    const entry =
      this.channels.get(channel) ??
      this.open(channel, presence, (opened) => opened.listeners.add(listener));
    entry.listeners.add(listener); // a no-op after the seed: a Set holds each listener once
    return () => {
      entry.listeners.delete(listener);
      if (entry.listeners.size === 0 && entry.presenceListeners.size === 0) this.drop(channel);
    };
  }

  /** Who else follows `channel` (record channels only). */
  watchPresence(channel: string, listener: PresenceListener): () => void {
    const entry =
      this.channels.get(channel) ??
      this.open(channel, true, (opened) => opened.presenceListeners.add(listener));
    entry.presenceListeners.add(listener); // a no-op after the seed (a Set)
    listener(this.membersOf(entry));
    return () => {
      entry.presenceListeners.delete(listener);
      if (entry.listeners.size === 0 && entry.presenceListeners.size === 0) this.drop(channel);
    };
  }

  isDenied(channel: string): boolean {
    return this.channels.get(channel)?.denied ?? false;
  }

  /**
   * `seed` adds the first listener before subscribing: a client may confirm the subscription
   * synchronously, and its first-subscribe catch-up must not go to an empty channel.
   */
  private open(
    channel: string,
    presence: boolean,
    seed: (entry: ChannelEntry) => void,
  ): ChannelEntry {
    const existing = this.client.getSubscription(channel);
    if (existing !== null) this.client.removeSubscription(existing);
    const subscription = this.client.newSubscription(channel, {
      getToken: (ctx) => fetchSubscriptionToken(ctx.channel).catch(denial),
    });
    const entry: ChannelEntry = {
      subscription,
      listeners: new Set(),
      presenceListeners: new Set(),
      members: new Map(),
      presence,
      denied: false,
      lost: false,
      liveOnce: false,
      retries: 0,
      retryTimer: null,
      refused: false,
    };
    subscription.on('publication', (ctx) => {
      if (isMessage(ctx.data)) this.deliver(entry, ctx.data);
    });
    subscription.on('subscribed', (ctx) => {
      entry.denied = false;
      const wasLost = entry.lost || entry.refused;
      entry.refused = false;
      this.stopRetry(entry);
      const first = !entry.liveOnce;
      entry.liveOnce = true;
      if ((ctx.wasRecovering && !ctx.recovered) || wasLost) {
        this.deliver(entry, { type: 'refresh', ids: [] }); // fetch what was missed meanwhile
      } else if (first && !ctx.recovered) {
        // The first time it's live: what changed after the screen fetched but before now was
        // published to nobody, so each active query fetches once more (catchup.ts). A
        // subscription that recovered its stream already got every message it missed.
        duringCatchUp(Date.now(), () => {
          this.deliver(entry, { type: 'refresh', ids: [], catchUp: true });
        });
      }
      if (entry.presence) void this.loadPresence(entry);
      if (wasLost && this.status === 'limited' && !this.anyLost()) this.setStatus('connected');
    });
    subscription.on('unsubscribed', (ctx) => {
      // Code 1 = unauthorized: the API refused the token (permission removed, or its access
      // cache not yet refreshed after a change). The screen works without the channel, so it is
      // retried quietly a few times (no banner) and then left alone until the next reconnect
      // (R4-1). Other codes: the server ended it. While a screen still follows the channel it is
      // never left silently dead (QA BUG-02): the connection reports "limited" (a banner shows
      // it) and retries with backoff. Leaving the channel stops either kind of retry.
      entry.denied = ctx.code === 1;
      entry.members.clear();
      this.notifyPresence(entry);
      if (this.channels.get(channel) !== entry) return;
      if (entry.denied) this.scheduleDeniedRetry(entry);
      else this.scheduleRetry(entry);
    });
    subscription.on('join', (ctx) => {
      entry.members.set(ctx.info.client, member(ctx.info.client, ctx.info.connInfo));
      this.notifyPresence(entry);
    });
    subscription.on('leave', (ctx) => {
      entry.members.delete(ctx.info.client);
      this.notifyPresence(entry);
    });
    this.channels.set(channel, entry);
    seed(entry);
    subscription.subscribe();
    return entry;
  }

  private drop(channel: string): void {
    const entry = this.channels.get(channel);
    if (entry === undefined) return;
    this.channels.delete(channel);
    this.stopRetry(entry);
    if (this.status === 'limited' && !this.anyLost()) this.setStatus('connected');
    entry.subscription.unsubscribe();
    this.client.removeSubscription(entry.subscription);
  }

  private scheduleReconnect(): void {
    if (this.ended) return;
    if (this.reconnectTimer !== null) return;
    const delay = RETRY_DELAYS_MS[Math.min(this.reconnects, RETRY_DELAYS_MS.length - 1)] ?? 30_000;
    this.reconnects += 1;
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      if (this.started) this.client.connect();
    }, delay);
  }

  private anyLost(): boolean {
    return [...this.channels.values()].some((entry) => entry.lost);
  }

  private scheduleRetry(entry: ChannelEntry): void {
    if (this.ended) return; // the session is over: no channel asks again
    entry.lost = true;
    if (this.status === 'connected') this.setStatus('limited');
    if (entry.retryTimer !== null) return;
    const delay = RETRY_DELAYS_MS[Math.min(entry.retries, RETRY_DELAYS_MS.length - 1)] ?? 30_000;
    entry.retries += 1;
    entry.retryTimer = setTimeout(() => {
      entry.retryTimer = null;
      if (this.channels.get(entry.subscription.channel) === entry) entry.subscription.subscribe();
    }, delay);
  }

  /** A refusal: retried quietly a few times (no "limited" status), then left alone. */
  private scheduleDeniedRetry(entry: ChannelEntry): void {
    if (this.ended) return;
    if (!entry.refused) {
      // First refusal of this run: its quiet retries start from the first delay, even when the
      // channel was lost before (its backoff count must not use them up), and a refused channel
      // no longer counts as lost, so "limited" clears if nothing else is lost.
      entry.refused = true;
      entry.retries = 0;
      if (entry.lost) {
        entry.lost = false;
        if (this.status === 'limited' && !this.anyLost()) this.setStatus('connected');
      }
    }
    if (entry.retryTimer !== null) return;
    const delay = DENIED_RETRY_DELAYS_MS[entry.retries];
    if (delay === undefined) {
      // Once, so a console shows why this screen isn't live; never shown to the person.
      console.warn(`realtime: ${entry.subscription.channel} refused; not asking again`);
      return;
    }
    entry.retries += 1;
    entry.retryTimer = setTimeout(() => {
      entry.retryTimer = null;
      if (this.channels.get(entry.subscription.channel) === entry) entry.subscription.subscribe();
    }, delay);
  }

  private stopRetry(entry: ChannelEntry): void {
    if (entry.retryTimer !== null) clearTimeout(entry.retryTimer);
    entry.retryTimer = null;
    entry.lost = false;
    entry.retries = 0;
  }

  private deliver(entry: ChannelEntry, message: RealtimeMessage): void {
    for (const listener of entry.listeners) listener(message);
  }

  private async loadPresence(entry: ChannelEntry): Promise<void> {
    try {
      const result = await entry.subscription.presence();
      entry.members = new Map(
        Object.entries(result.clients).map(([id, info]) => [id, member(id, info.connInfo)]),
      );
      this.notifyPresence(entry);
    } catch {
      // presence is a nicety; the record still updates live
    }
  }

  private membersOf(entry: ChannelEntry): PresenceMember[] {
    return [...entry.members.values()].filter((m) => m.clientId !== this.clientId);
  }

  private notifyPresence(entry: ChannelEntry): void {
    const members = this.membersOf(entry);
    for (const listener of entry.presenceListeners) listener(members);
  }

  private setStatus(status: ConnectionStatus): void {
    if (status === this.status) return;
    this.status = status;
    // Visible to tests and to anyone diagnosing a proxy: which state, over which transport.
    // React Native has no document.
    if (typeof document !== 'undefined') {
      document.documentElement.dataset.realtimeStatus = status;
      document.documentElement.dataset.realtimeTransport = this.transport ?? '';
    }
    for (const listener of this.statusListeners) listener(status);
  }

  private armFallback(): void {
    if (this.fallbackTimer !== null || this.status === 'polling') return;
    this.fallbackTimer = setTimeout(() => {
      this.fallbackTimer = null;
      if (this.status === 'connected') return;
      this.setStatus('polling');
      this.pollTimer = setInterval(() => {
        this.refreshAll();
      }, POLL_INTERVAL_MS);
    }, FALLBACK_AFTER_MS);
  }

  private clearTimers(): void {
    if (this.fallbackTimer !== null) clearTimeout(this.fallbackTimer);
    if (this.pollTimer !== null) clearInterval(this.pollTimer);
    this.fallbackTimer = null;
    this.pollTimer = null;
  }

  /** Every followed screen refetches (polling fallback, or back from it). */
  private refreshAll(): void {
    for (const entry of this.channels.values()) this.deliver(entry, { type: 'refresh', ids: [] });
  }
}

function member(clientId: string, info: unknown): PresenceMember {
  const data = (info ?? {}) as { user_id?: unknown; name?: unknown };
  return {
    clientId,
    userId: typeof data.user_id === 'string' ? data.user_id : '',
    name: typeof data.name === 'string' ? data.name : '',
  };
}
