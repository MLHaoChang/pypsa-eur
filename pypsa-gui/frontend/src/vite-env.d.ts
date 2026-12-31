/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_AUTH_ENABLED?: string
  readonly VITE_NEW_FRAME?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
