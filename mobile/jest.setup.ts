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

// Arabic and Urdu labels load on demand in the apps (REQ-PRT-023, #839); tests switch language
// at once, as the app does once its language is in, so every language is loaded up front here.
beforeAll(async () => {
  const { loadAllLocales } = await import('@supportx/labels');
  await loadAllLocales();
});
