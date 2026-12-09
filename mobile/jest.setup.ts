// Every language registered, as the app does (src/AppProviders.tsx, #839): no dynamic import.
import '@supportx/labels/locales';

// SecureStore is native (Keychain / Keystore): tests use an in-memory stand-in.
jest.mock('expo-secure-store', () => {
  const store = new Map<string, string>();
  return {
    getItemAsync: jest.fn((key: string) => Promise.resolve(store.get(key) ?? null)),
    setItemAsync: jest.fn((key: string, value: string) => {
      store.set(key, value);
      return Promise.resolve();
    }),
    deleteItemAsync: jest.fn((key: string) => {
      store.delete(key);
      return Promise.resolve();
    }),
    __reset: () => {
      store.clear();
    },
  };
});
