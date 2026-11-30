const HOME = "/";

/** The path to go to after login: only a path on this site, and not the login page. */
export function safeRedirect(
  value: string | undefined,
  origin: string,
): string {
  if (!value?.startsWith("/")) return HOME;
  let url: URL;
  try {
    url = new URL(value, origin);
  } catch {
    return HOME;
  }
  // "//host", and "/\host" or a tab between the slashes, which browsers read the same way
  if (url.origin !== origin) return HOME;
  // "/.//host" is on this site, but its normalized path is not
  if (url.pathname.startsWith("//")) return HOME;
  if (/^\/login\/*$/.test(url.pathname)) return HOME;
  return url.pathname + url.search + url.hash;
}
