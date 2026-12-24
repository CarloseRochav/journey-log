import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";

// Vitest globals are off, so @testing-library/react does not register cleanup on its own
afterEach(cleanup);

// Each page test renders the whole app: router, /me, then the page's queries.
// With every file in its own jsdom and the machine busy, that first render can
// take over the 1 s default, and a random findBy* or waitFor gives up on
// "Loading…". A passing wait still returns as soon as it matches.
configure({ asyncUtilTimeout: 5000 });
