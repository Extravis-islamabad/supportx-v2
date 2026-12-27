// Vite's `?url` import of a static asset: the URL it is served from, in our own build.
declare module '*.wasm?url' {
  const url: string;
  export default url;
}
