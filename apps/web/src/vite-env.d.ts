/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Defaulted in vite.config.ts, so always set. */
  readonly VITE_APP_NAME: string;
  readonly VITE_API_URL?: string;
  readonly VITE_WS_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

/** Injected as a literal by vite.config.ts, so the minifier can drop dev notes. */
declare const __DEV_NOTES__: boolean;
