import { queryOptions } from "@tanstack/react-query";

import { getMeOptions } from "../client/@tanstack/react-query.gen";

export const meOptions = queryOptions({
  ...getMeOptions(),
  // The error page has a retry; waiting for more would delay it
  retry: false,
  // The layout's check has just loaded it when the layout mounts
  staleTime: 60_000,
  // The session may have ended in another tab
  refetchOnWindowFocus: "always",
});
