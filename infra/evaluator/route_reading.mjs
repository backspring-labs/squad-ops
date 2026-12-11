// One route's page, read live (SIP-0109 §24fb, #2782). Chromium's --dump-dom writes the markup the
// page built, in which an element a stylesheet hides can't be told from a visible one: a class
// whose rule says display: none, a media query, a hiding rule on a parent. So the page is opened
// here, given the virtual time --dump-dom gave it, and asked which of its test ids are on an
// element it shows. The markup is still written out: the runner reads the ids from it by its one
// rule (route_rendering.view_anchors), and counts an id only when the live page shows it too.

// Runs in the page. An id is shown when some element carrying it has a box and isn't
// visibility: hidden or collapse (checkVisibility). An element with display: contents has no box
// of its own, and shows what its parent shows.
export function shownTestIds() {
  const shown = (el) => {
    if (el.checkVisibility({ visibilityProperty: true })) return true;
    const style = getComputedStyle(el);
    return (
      style.display === "contents" &&
      style.visibility !== "hidden" &&
      style.visibility !== "collapse" &&
      el.parentElement !== null &&
      shown(el.parentElement)
    );
  };
  const visible = new Set();
  const all = new Set();
  for (const el of document.querySelectorAll("[data-testid]")) {
    const id = el.getAttribute("data-testid");
    all.add(id);
    if (shown(el)) visible.add(id);
  }
  return { visible: [...visible].sort(), hidden: [...all].filter((id) => !visible.has(id)).sort() };
}

// The page at `url` after `settleMs` of virtual time, which stops while a fetch is pending, as
// --virtual-time-budget does. `page` is a Puppeteer page; `wait` bounds the real time spent.
export async function readRoute(page, url, settleMs, wait = 60000) {
  const cdp = await page.createCDPSession();
  const settled = new Promise((resolve) => cdp.once("Emulation.virtualTimeBudgetExpired", resolve));
  const response = await page.goto(url, { waitUntil: "load", timeout: wait });
  await cdp.send("Emulation.setVirtualTimePolicy", {
    policy: "pauseIfNetworkFetchesPending",
    budget: settleMs,
  });
  let timer;
  const gaveUp = new Promise((resolve) => {
    timer = setTimeout(() => resolve("gave up"), wait);
  });
  const outcome = await Promise.race([settled, gaveUp]);
  clearTimeout(timer);
  if (outcome === "gave up") throw new Error(`the page didn't settle in ${wait / 1000}s`);
  const ids = await page.evaluate(shownTestIds);
  const dom = await page.evaluate(() => document.documentElement.outerHTML);
  return {
    dom,
    ...ids,
    // A single-page app answers 200 with its index for any path, so the status is evidence only
    // for a server-rendered route, and only beside the URL the navigation ended at.
    final_url: page.url(),
    status: response ? response.status() : null,
  };
}
