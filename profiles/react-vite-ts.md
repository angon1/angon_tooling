---
description: React + TypeScript frontend built with Vite (vitest, eslint)
stack_tokens: react, vite
---
## Rules
- TypeScript strict. Avoid `any` — type API responses explicitly, and keep them in one place (e.g. `src/api/types.ts`) that mirrors the backend contract.
- Function components and hooks only. Data fetching lives in a thin API layer (`src/api/`); components never build URLs by hand.
- Never hard-code API hosts. Use one of two patterns, and record which one in the repo map:
  - **same-origin `/api`** — relative URLs, with a proxy in dev (Vite `server.proxy`) and in production (nginx). Preferred when the web container fronts the API;
  - **`import.meta.env.VITE_API_URL`** — only `VITE_`-prefixed vars reach the client, and the value is baked in at build time.
- Before any commit: `npm run lint && npm run build && npm test` (or the repo's equivalents in package.json).
- Tests: vitest + Testing Library for units and components (`*.test.ts(x)` next to the code). Playwright for
  end-to-end/UI flows (`e2e/`, run separately from `npm test`).
- Use `npm ci` in CI/Docker; commit `package-lock.json`.

## Knowledge
- Dev server: `npm run dev` (port 5173). `npm run build` runs `tsc -b` then `vite build` → `dist/`. `npm run preview` serves the build.
- Tests: `vitest` + `@testing-library/react` + `jsdom` (`environment: 'jsdom'` in the vitest config). Mock fetch at the API-layer boundary.
- In dev, proxy API calls through `server.proxy` in `vite.config.ts` to avoid CORS. In production: same-origin pattern → nginx `location /api/ { proxy_pass http://<api-service>:<port>; }` (keep the prefix); `VITE_API_URL` pattern → the URL comes from env at build time.
- (`VITE_API_URL` pattern) Env vars are inlined at **build** time. A Docker image built with one `VITE_API_URL` can't change it at runtime unless you add a runtime-config pattern (e.g. `/config.js` served by nginx).
- Production image: multi-stage — `node:<lts>` builds `dist/`, then `nginxinc/nginx-unprivileged:<ver>-alpine` (non-root, listens 8080) serves it, with an SPA fallback (`try_files $uri /index.html`).
