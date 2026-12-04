// Tells TypeScript about the one setting this project reads from
// import.meta.env. Without it the value would be typed as "any".
interface ImportMetaEnv {
  readonly VITE_BACKEND_URL?: string;
}
