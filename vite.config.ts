import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const nav = /^\/(?:app\/(?:onboard|upload|history|analysis(?:\/(?:details|whatif|report))?|analyses\/[\w-]{1,64}(?:\/(?:details|whatif|report))?))?\/?$/;

function realFilesAndNavigation(): Plugin {
  function missingAsset(req: import('node:http').IncomingMessage, res: import('node:http').ServerResponse, next: () => void) {
    // Vite itself serves modules and existing public files. An unmatched URL must not become the shell.
    const path = req.url?.split('?')[0] ?? '/';
    if (nav.test(path) || /^\/(?:@vite|@id|@fs|@react-refresh|src|node_modules|\.vite)(?:\/|$)/.test(path)) return next();
    if (path === '/api' || path.startsWith('/api/')) return next();
    if (path.startsWith('/datasets/') || path.startsWith('/assets/')) {
      req.headers.accept = 'application/octet-stream';
      return next();
    }
    res.statusCode = 404;
    res.end('Not found');
  }
  return {
    name: 'parity-navigation',
    configureServer(server) {
      // Serve the datasets through the same resolver as the production backend.
      server.middlewares.use((req, res, next) => {
        if (req.url?.startsWith('/datasets/') || req.url?.startsWith('/api/') || req.url === '/api') return next();
        missingAsset(req, res, next);
      });
    },
  };
}

const target = 'http://127.0.0.1:' + (process.env.PARITY_BACKEND_PORT ?? '8000');
export default defineConfig({
  plugins: [realFilesAndNavigation(), react(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    proxy: { '/api': { target, changeOrigin: true }, '/datasets': { target, changeOrigin: true } },
  },
});
