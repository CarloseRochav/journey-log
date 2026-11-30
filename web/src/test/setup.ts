import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// Vitest globals are off, so @testing-library/react does not register cleanup on its own
afterEach(cleanup);
