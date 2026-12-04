// Tells TypeScript about the settings this project reads from
// import.meta.env. Without it the values would be typed as "any".
// (VITE_SITE_URL is read by vite.config.ts alone.)
interface ImportMetaEnv {
  readonly VITE_BACKEND_URL?: string;
  readonly VITE_FEEDBACK_EMAIL?: string;
}
