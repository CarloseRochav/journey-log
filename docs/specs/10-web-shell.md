# Spec 10: The web app's cold start

Written 2026-12-11, with [spec 09](09-cold-start.md). Not a phase of [PLAN.md](../PLAN.md).
**Not scheduled:** this spec chooses a direction and lists the slices; nothing is built until you
pick it up. The open questions are at the end.

## Goal

Opening the app on the phone shows it at once, even when `web` has scaled to zero, without
keeping `web` warm.

## The problem

`web` (nginx, 0.25 vCPU / 0.5 GiB) stays at `minReplicas: 0` (spec 09). From the logs of
2026-12-11 02:03 UTC, a cold `web` took **37 s** from the phone's request to its first answer.

`web` does two jobs:

1. It serves the app's shell: `index.html`, the scripts and styles, `theme.js`.
2. It is the only way to the API. `/api/*` goes through its nginx to the internal `api`, and its
   `real_ip` settings produce the `X-Client-IP` that the login limit per address trusts
   (spec 06).

Caching or moving the shell fixes job 1 only. When `web` is cold, the first API call still waits
for it. Spec 09's slice 04 ("Waking up the server…", up to 90 s) covers that wait, but does not
make it shorter.

## Options

### A · Shell cached by a service worker (PWA)

A service worker caches the shell, and the app can be installed to the home screen.

- **The shell:** the app opens from the cache immediately, cold `web` or not, and asks the
  network for a newer shell in the background.
- **API calls:** they still go through `web`. When it is cold, the first one waits ~37 s, behind
  spec 09's waiting state. Requests to `/api/` are never cached.
- **Updates:** a new deploy is picked up on the next open. The "A new version of the app is
  available" error already handles a page whose scripts are gone.
- **Cost:** none. **Infrastructure:** none. The API path and the IP trust are unchanged.
- **Risks:**
  - A stale shell talking to a newer API. It is bounded by the reload on the next open, and by
    the API keeping its contract within a deploy.
  - A cached shell after logout holds no data: queries are never cached.

### B · Shell on Azure Static Web Apps

The shell moves to Static Web Apps (SWA), served from its CDN, always warm.

- **The shell:** instant, from the CDN.
- **API calls:** SWA must reach the api, in one of two ways:
  - **A linked Container App backend** (SWA Standard plan). Requests to `/api` go through SWA's
    proxy to the api, which then needs a path other than through `web`.
  - **The api exposed directly**, with an external ingress. That reverses spec 06's "the `api`
    app has no public URL".
- **The login limit per address:** either way, `X-Client-IP` would no longer come from our nginx.
  The trust rule of spec 06 ("only the entry Envoy appended counts") must be redone for SWA's
  proxy, and the API's `JOURNEY_REQUIRE_CLIENT_IP` fail-closed path rechecked.
- **Cost:** the Standard plan has a monthly fee, to be priced before choosing. The Free plan has
  no linked backend.
- **Infrastructure:** a new resource, Bicep, a deploy step, and CORS or same-origin decided
  again.

## Recommendation

**A, the service worker.** It needs no new infrastructure and no cost, and it leaves the
security design of spec 06 as it is. With spec 09, the phone opens at once and the first API
call waits behind a clear message instead of a blank page. B only becomes worth it if `web`'s
cold start, as a wait for the first API call, is still a problem after spec 09. Even then, the
cheaper next step is `minReplicas: 1` for `web` at 0.25 vCPU / 0.5 GiB (about $5.83 a month, the
same arithmetic as spec 09).

## Slices (option A)

### 01 · Service worker and manifest

- `vite-plugin-pwa` (or a small hand-written worker). It precaches the built shell, uses
  network-first for `index.html` and cache-first for hashed assets, and **never** caches
  `/api/`. Its navigation fallback to `index.html` excludes `/api/` too.
- A web app manifest (name, icons, `display: standalone`), so the app installs to the home
  screen.
- nginx: `Cache-Control: no-cache` for the worker's own file, so updates are found.

**Verify**

- Web tests: no `/api/` request, a page navigation to an `/api/` URL included, is served from
  the cache; the worker updates after a deploy.
- By hand:
  - With `web` at zero replicas, the installed app opens at once.
  - The first API call shows spec 09's "Waking up the server…" and then succeeds.
  - After a deploy, the next open runs the new version.

## Open questions

1. A, B, or `web` warm at the small size?
2. Should the app be installable (the manifest), or only cached?
3. If B: a linked backend on the Standard plan, or the api exposed? Either redoes spec 06's
   client-IP trust.

## Decision log

### Questions asked

| # | Question | Options offered | Decision | Consequences |
| --- | --- | --- | --- | --- |
| 1 | Keep `web` warm too? (spec 09, question 1) | Warm api only; both warm; the app waits; warm api and waiting | **`web` not kept warm**; a separate spec for PWA shell caching or Static Web Apps | This spec, not scheduled |
