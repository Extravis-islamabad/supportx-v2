import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { ApiError } from './errors';
import { queryKeys } from './keys';
import type { components } from './schema';

// Item 34 (VMQA-84 S1): a vendor's categories and contacts. Categories are read with
// vendors.view and managed with vendors.manage; contacts are people, so a support session gets
// their e-mail and phone withheld (`masked` says which), and erasing one asks for a recent
// sign-in (the client confirms and retries once on `reauth_required`).

type S = components['schemas'];
export type VendorCategory = S['VendorCategoryOut'];
export type VendorCategoryInput = S['VendorCategoryIn'];
export type VendorCategoryPatch = S['VendorCategoryPatch'];
export type VendorContact = S['VendorContactOut'];
export type VendorContactInput = S['VendorContactIn'];
export type VendorContactPatch = S['VendorContactPatch'];
export type VendorKind = S['VendorOut']['kind'];

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/** The tenant's vendor categories, built-ins first (procurement.vendor_categories_changed). */
export function useVendorCategories(enabled = true) {
  return useQuery({
    queryKey: queryKeys.vendors.categories,
    queryFn: () => call(api.GET('/api/v1/procurement/vendor-categories')),
    enabled,
  });
}

export type VendorCategoryChange =
  | { kind: 'create'; key: string; body: VendorCategoryInput }
  | { kind: 'update'; id: string; version: number; body: VendorCategoryPatch }
  | { kind: 'delete'; id: string; version: number };

/** Add, change or remove a category; the categories refetch after (and on a 409). */
export function useVendorCategoryChange() {
  const queryClient = useQueryClient();
  const refresh = () =>
    void queryClient.invalidateQueries({ queryKey: queryKeys.vendors.categories });
  return useMutation({
    mutationFn: async (change: VendorCategoryChange): Promise<VendorCategory | undefined> => {
      switch (change.kind) {
        case 'create':
          return call(
            api.POST('/api/v1/procurement/vendor-categories', {
              params: { header: { 'Idempotency-Key': change.key } },
              body: change.body,
            }),
          );
        case 'update':
          return call(
            api.PATCH('/api/v1/procurement/vendor-categories/{category_id}', {
              params: { header: ifMatch(change.version), path: { category_id: change.id } },
              body: change.body,
            }),
          );
        case 'delete':
          await call(
            api.DELETE('/api/v1/procurement/vendor-categories/{category_id}', {
              params: { header: ifMatch(change.version), path: { category_id: change.id } },
            }),
          );
          return undefined;
      }
    },
    onSuccess: refresh,
    onError: (error: unknown) => {
      if (error instanceof ApiError && error.isConflict) refresh();
    },
  });
}

/** A vendor's live contacts, the primary first (its `contacts` field refetches them live). */
export function useVendorContacts(vendorId: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.vendors.contacts(vendorId),
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/vendors/{vendor_id}/contacts', {
          params: { path: { vendor_id: vendorId } },
        }),
      ),
    enabled,
  });
}

export type VendorContactChange =
  | { kind: 'add'; key: string; body: VendorContactInput }
  | { kind: 'update'; id: string; version: number; body: VendorContactPatch }
  | { kind: 'remove'; id: string; version: number }
  | { kind: 'erase'; id: string; version: number };

/** Add, change, remove or erase one of a vendor's contacts; the vendor refetches after. */
export function useVendorContactChange(vendorId: string) {
  const queryClient = useQueryClient();
  // The contacts, and the vendor itself (its primary contact is mirrored onto it).
  const refresh = () => void queryClient.invalidateQueries({ queryKey: queryKeys.vendors.all });
  const path = { vendor_id: vendorId };
  return useMutation({
    mutationFn: async (change: VendorContactChange): Promise<VendorContact | undefined> => {
      switch (change.kind) {
        case 'add':
          return call(
            api.POST('/api/v1/procurement/vendors/{vendor_id}/contacts', {
              params: { header: { 'Idempotency-Key': change.key }, path },
              body: change.body,
            }),
          );
        case 'update':
          return call(
            api.PATCH('/api/v1/procurement/vendors/{vendor_id}/contacts/{contact_id}', {
              params: {
                header: ifMatch(change.version),
                path: { ...path, contact_id: change.id },
              },
              body: change.body,
            }),
          );
        case 'remove':
          await call(
            api.DELETE('/api/v1/procurement/vendors/{vendor_id}/contacts/{contact_id}', {
              params: {
                header: ifMatch(change.version),
                path: { ...path, contact_id: change.id },
              },
            }),
          );
          return undefined;
        case 'erase':
          return call(
            api.POST('/api/v1/procurement/vendors/{vendor_id}/contacts/{contact_id}/erase', {
              params: {
                header: ifMatch(change.version),
                path: { ...path, contact_id: change.id },
              },
            }),
          );
      }
    },
    onSuccess: refresh,
    onError: (error: unknown) => {
      if (error instanceof ApiError && error.isConflict) refresh();
    },
  });
}

// --- documents (item 34 S2: a type, an expiry date and reminders) -------------------------

export type VendorDocument = S['VendorDocumentOut'];
export type VendorDocumentInput = S['VendorDocumentIn'];
export type VendorDocumentPatch = S['VendorDocumentPatch'];
export type VendorDocumentType = S['VendorDocumentOut']['document_type'];
export type ExpiringVendorDocument = S['ExpiringDocumentOut'];

/** A vendor's live documents, soonest to expire first (its `documents` field refetches them). */
export function useVendorDocuments(vendorId: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.vendors.documents(vendorId),
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/vendors/{vendor_id}/documents', {
          params: { path: { vendor_id: vendorId } },
        }),
      ),
    enabled,
  });
}

/** Documents expired or expiring within 30 days, soonest first, with their vendor's name. */
export function useExpiringVendorDocuments(enabled = true) {
  return useQuery({
    queryKey: queryKeys.vendors.expiring,
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/vendor-documents/expiring', {
          params: { query: { limit: 200 } },
        }),
      ),
    enabled,
  });
}

export type VendorDocumentChange =
  | { kind: 'add'; key: string; body: VendorDocumentInput }
  | { kind: 'update'; id: string; version: number; body: VendorDocumentPatch }
  | { kind: 'remove'; id: string; version: number };

/** Add, change or remove one of a vendor's documents; the vendor's queries refetch after. */
export function useVendorDocumentChange(vendorId: string) {
  const queryClient = useQueryClient();
  const refresh = () => void queryClient.invalidateQueries({ queryKey: queryKeys.vendors.all });
  const path = { vendor_id: vendorId };
  return useMutation({
    mutationFn: async (change: VendorDocumentChange): Promise<VendorDocument | undefined> => {
      switch (change.kind) {
        case 'add':
          return call(
            api.POST('/api/v1/procurement/vendors/{vendor_id}/documents', {
              params: { header: { 'Idempotency-Key': change.key }, path },
              body: change.body,
            }),
          );
        case 'update':
          return call(
            api.PATCH('/api/v1/procurement/vendors/{vendor_id}/documents/{document_id}', {
              params: {
                header: ifMatch(change.version),
                path: { ...path, document_id: change.id },
              },
              body: change.body,
            }),
          );
        case 'remove':
          await call(
            api.DELETE('/api/v1/procurement/vendors/{vendor_id}/documents/{document_id}', {
              params: {
                header: ifMatch(change.version),
                path: { ...path, document_id: change.id },
              },
            }),
          );
          return undefined;
      }
    },
    onSuccess: refresh,
    onError: (error: unknown) => {
      if (error instanceof ApiError && error.isConflict) refresh();
    },
  });
}

/**
 * A vendor's IBAN in clear (item 34 S3, D-256): the bank details right only, audited on the
 * server, and never put in the query cache, so it leaves memory with the dialog that showed it.
 */
export function useRevealVendorIban() {
  return useMutation({
    meta: { silent: true },
    mutationFn: (vendorId: string) =>
      call(
        api.POST('/api/v1/procurement/vendors/{vendor_id}/bank/reveal', {
          params: { path: { vendor_id: vendorId } },
        }),
      ),
  });
}
