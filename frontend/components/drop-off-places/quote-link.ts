/**
 * The page's address with the quote as a text fragment: browsers that know
 * them scroll to the words and highlight them, and others open the page.
 */
export function quoteLink(url: string, quote: string): string {
  if (/\.pdf($|[?#])/i.test(url)) {
    return url;
  }
  // "-" separates a fragment's parts, and encodeURIComponent leaves it.
  const words = encodeURIComponent(quote).replaceAll("-", "%2D");
  return `${url}${url.includes("#") ? "" : "#"}:~:text=${words}`;
}
