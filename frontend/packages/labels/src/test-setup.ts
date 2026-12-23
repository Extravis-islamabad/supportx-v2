import './full';
import { loadAllLocales } from './label';

// Arabic and Urdu load on demand in the app (REQ-PRT-023); the package's own tests use them all.
await loadAllLocales();
