import { defineConfig, loadEnv, type Plugin } from 'vite';

// The address that the deployed site is open on. A link preview needs it:
// the address of its picture in index.html must be a whole one, and the apps
// that read it run no script. VITE_SITE_URL names another site
// (.env.example).
const DEFAULT_SITE_URL = 'https://cozy-study-room.vercel.app';

// The site's address without a slash at its end. An address that no browser
// could open stops the build: a preview without its picture is easy to miss.
function siteUrl(given: string | undefined): string {
  const address = given?.trim() || DEFAULT_SITE_URL;
  let url: URL;
  try {
    url = new URL(address);
  } catch {
    throw new Error(`VITE_SITE_URL is no address: "${address}". Write it like ${DEFAULT_SITE_URL}`);
  }
  if (!/^https?:$/.test(url.protocol)) {
    throw new Error(`VITE_SITE_URL must start with https:// or http://, and it is "${address}"`);
  }
  return url.href.replace(/\/+$/, '');
}

// Writes the site's address into index.html, wherever __SITE_URL__ stands.
function siteAddress(site: string): Plugin {
  return {
    name: 'site-address',
    transformIndexHtml: { order: 'pre', handler: (html) => html.replaceAll('__SITE_URL__', site) },
  };
}

export default defineConfig(({ mode }) => {
  // The setting comes from the environment or from a .env file, like
  // VITE_BACKEND_URL. Nothing else is set here: the page is built with
  // Vite's defaults, as it was before this file.
  const env = loadEnv(mode, process.cwd(), 'VITE_');
  return { plugins: [siteAddress(siteUrl(env.VITE_SITE_URL))] };
});
