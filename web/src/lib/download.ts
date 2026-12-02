/** The export reads the whole journal: more than the 15 s every other request gets. */
export const EXPORT_TIMEOUT_MS = 120_000;

/** The name the API gave in `Content-Disposition`, or the fallback. */
export function filenameFrom(response: Response, fallback: string): string {
  const header = response.headers.get("Content-Disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(header)?.[1];
  return name ?? fallback;
}

/** Hands the browser a file to save, without leaving the page. */
export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  // After the click has started the download
  setTimeout(() => {
    URL.revokeObjectURL(url);
  });
}
