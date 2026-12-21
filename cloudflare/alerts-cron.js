// Cloudflare Worker "trading-chart-alerts": starts the "Trade alerts" GitHub workflow every 15 minutes.
// GitHub's own schedule (*/15) often runs 30-60 minutes late; a workflow_dispatch starts within seconds.
// The workflow never runs twice at once and reads the newest state, so this plus GitHub's backup
// schedule cannot send the same alert twice. Shabbat quiet hours are handled inside monitor.py.
//
// Needs one secret on the Worker: GH_TOKEN, a GitHub fine-grained token for reuven20202/trading-chart
// with "Actions: Read and write" (the same kind of token the site's "נתח עכשיו" button uses).
// Cron trigger: */15 * * * *

const WORKFLOW = "https://api.github.com/repos/reuven20202/trading-chart/actions/workflows/monitor.yml/dispatches";

async function startAlerts(env) {
  if (!env.GH_TOKEN) {
    console.log("GH_TOKEN secret is missing: add it in the Worker's Settings > Variables and Secrets");
    return;
  }
  const r = await fetch(WORKFLOW, {
    method: "POST",
    headers: {
      Authorization: "Bearer " + env.GH_TOKEN,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "trading-chart-alerts-cron",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ref: "main" }),
  });
  console.log("GitHub answered", r.status, r.status === 204 ? "(alerts run started)" : await r.text());
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(startAlerts(env));
  },
  // The Worker's web address does nothing, so nobody can start runs from outside.
  async fetch() {
    return new Response("Not found", { status: 404 });
  },
};
