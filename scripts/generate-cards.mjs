// Generates themed SVG cards (cream-grid light / glass dark) and rewrites the
// "top projects" block in README.md. Zero dependencies. Node 18+.
import { writeFileSync, readFileSync, mkdirSync } from "node:fs";

const USER = process.env.GH_USER || "parthzraj";
const TOKEN = process.env.GITHUB_TOKEN;
const H = {
  ...(TOKEN ? { Authorization: `Bearer ${TOKEN}` } : {}),
  "User-Agent": "profile-cards",
  Accept: "application/vnd.github+json",
};
const FONT = "'Segoe UI', 'Helvetica Neue', Arial, sans-serif";
const LANG = {
  Java: "#e76f51", JavaScript: "#f1e05a", TypeScript: "#3178c6", Python: "#3572a5",
  HTML: "#e34c26", CSS: "#a76bff", C: "#8a96a8", "C++": "#f34b7d", Shell: "#34d058",
  Kotlin: "#a97bff", Dart: "#22d3ee", Go: "#00add8", Rust: "#dea584",
};

const THEMES = {
  dark: {
    bg: "#0b0f14", panel: "#0f151c", stroke: "#2b5a9c", text: "#e8eef7", muted: "#8a96a8",
    track: "#1b222b", grid: "#ffffff", gridOpacity: 0.03,
    stars: "#5aa9ff", contrib: "#22d3ee", repos: "#a76bff", followers: "#34d058",
    glow: true,
  },
  light: {
    bg: "#f8f1e1", panel: "#fbf6ea", stroke: "#cdbf9e", text: "#2a2823", muted: "#7b7463",
    track: "#e8dec5", grid: "#bfae82", gridOpacity: 0.28,
    stars: "#2563eb", contrib: "#0891b2", repos: "#7c3aed", followers: "#16a34a",
    glow: false,
  },
};

const esc = (s = "") =>
  String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

function wrap(text, max, maxLines) {
  const words = (text || "").split(/\s+/).filter(Boolean);
  const lines = [];
  let cur = "";
  for (const w of words) {
    if ((cur + " " + w).trim().length > max) { lines.push(cur); cur = w; }
    else cur = (cur + " " + w).trim();
  }
  if (cur) lines.push(cur);
  if (lines.length > maxLines) {
    lines.length = maxLines;
    lines[maxLines - 1] = lines[maxLines - 1].replace(/.{0,3}$/, "") + "…";
  }
  return lines;
}

function frame(w, h, t, inner, id) {
  const glow = t.glow
    ? `<circle cx="${w * 0.15}" cy="0" r="${h * 0.9}" fill="url(#gb${id})"/>
       <circle cx="${w * 0.85}" cy="${h * 0.55}" r="${h * 0.8}" fill="url(#gg${id})"/>
       <circle cx="${w * 0.6}" cy="${h}" r="${h * 0.7}" fill="url(#gp${id})"/>`
    : "";
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" font-family="${FONT}">
<defs>
  <pattern id="grid${id}" width="36" height="36" patternUnits="userSpaceOnUse">
    <path d="M36 0H0V36" fill="none" stroke="${t.grid}" stroke-opacity="${t.gridOpacity}" stroke-width="1"/>
  </pattern>
  <radialGradient id="gb${id}"><stop offset="0" stop-color="#2f6bd6" stop-opacity=".28"/><stop offset="1" stop-color="#2f6bd6" stop-opacity="0"/></radialGradient>
  <radialGradient id="gg${id}"><stop offset="0" stop-color="#1f9d55" stop-opacity=".18"/><stop offset="1" stop-color="#1f9d55" stop-opacity="0"/></radialGradient>
  <radialGradient id="gp${id}"><stop offset="0" stop-color="#8b3fd1" stop-opacity=".22"/><stop offset="1" stop-color="#8b3fd1" stop-opacity="0"/></radialGradient>
  <clipPath id="clip${id}"><rect x="1" y="1" width="${w - 2}" height="${h - 2}" rx="18"/></clipPath>
</defs>
<g clip-path="url(#clip${id})">
  <rect width="${w}" height="${h}" fill="${t.bg}"/>
  ${glow}
  <rect width="${w}" height="${h}" fill="url(#grid${id})"/>
</g>
<rect x="1" y="1" width="${w - 2}" height="${h - 2}" rx="18" fill="none" stroke="${t.stroke}" stroke-opacity=".7" stroke-width="1.5"/>
${inner}
</svg>`;
}

function banner(t) {
  return frame(800, 150, t, `
  <text x="40" y="72" font-size="38" font-weight="800" fill="${t.text}">Parth Raj</text>
  <text x="40" y="104" font-size="15" font-weight="600" fill="${t.muted}" letter-spacing=".5">Dev &amp; Cybersecurity · Building tech, breaking limits</text>
  <text x="40" y="126" font-size="12" fill="${t.muted}" opacity=".8">Exploring AI, IoT, and the stars</text>
  <circle cx="750" cy="40" r="5" fill="${t.stars}"/><circle cx="728" cy="40" r="5" fill="${t.repos}"/><circle cx="706" cy="40" r="5" fill="${t.followers}"/>`, "b");
}

function signal(t, s) {
  const items = [
    ["Stars", s.stars, t.stars, 50], ["Contributions", s.contributions, t.contrib, 1000],
    ["Repos", s.repos, t.repos, 50], ["Followers", s.followers, t.followers, 50],
  ];
  const tiles = items.map(([label, val, color, target], i) => {
    const x = 36 + i * 184, pct = Math.max(0.05, Math.min(1, val / target));
    return `<g transform="translate(${x},92)">
      <rect width="170" height="110" rx="14" fill="${t.panel}" fill-opacity=".7" stroke="${color}" stroke-opacity=".55"/>
      <text x="18" y="30" font-size="12" font-weight="700" fill="${t.muted}" letter-spacing="1">${label.toUpperCase()}</text>
      <text x="18" y="70" font-size="38" font-weight="800" fill="${color}">${val}</text>
      <rect x="18" y="86" width="134" height="7" rx="3.5" fill="${t.track}"/>
      <rect x="18" y="86" width="${134 * pct}" height="7" rx="3.5" fill="${color}"/></g>`;
  }).join("");
  return frame(800, 230, t, `
  <text x="40" y="48" font-size="28" font-weight="800" fill="${t.text}">Profile Signal</text>
  <text x="40" y="70" font-size="13" font-weight="600" fill="${t.muted}">Live GitHub stats · refreshed daily</text>${tiles}`, "s");
}

function card(t, r, i) {
  const lines = wrap(r.description || "No description yet.", 46, 2);
  const lc = LANG[r.language] || t.muted;
  return frame(392, 160, t, `
  <text x="24" y="38" font-size="12" font-weight="700" fill="${t.muted}" letter-spacing="1">#${i + 1} · TOP PROJECT</text>
  <text x="24" y="66" font-size="21" font-weight="800" fill="${t.text}">${esc(r.name.length > 26 ? r.name.slice(0, 25) + "…" : r.name)}</text>
  ${lines.map((l, k) => `<text x="24" y="${90 + k * 18}" font-size="13" fill="${t.muted}">${esc(l)}</text>`).join("")}
  <circle cx="30" cy="138" r="5" fill="${lc}"/>
  <text x="42" y="142" font-size="12" font-weight="600" fill="${t.text}">${esc(r.language || "—")}</text>
  <text x="150" y="142" font-size="12" font-weight="700" fill="${t.contrib}">${r.commits} commits</text>
  <text x="268" y="142" font-size="12" font-weight="700" fill="${t.stars}">★ ${r.stargazers_count}</text>`, "c" + i);
}

async function gh(path) {
  const res = await fetch(`https://api.github.com${path}`, { headers: H });
  return res;
}

async function commitCount(full) {
  const res = await gh(`/repos/${full}/commits?author=${USER}&per_page=1`);
  if (!res.ok) return 0;
  const link = res.headers.get("link");
  const m = link && link.match(/[?&]page=(\d+)>; rel="last"/);
  if (m) return Number(m[1]);
  const body = await res.json();
  return Array.isArray(body) ? body.length : 0;
}

async function main() {
  const user = await (await gh(`/users/${USER}`)).json();
  let repos = [], page = 1;
  for (;;) {
    const batch = await (await gh(`/users/${USER}/repos?type=owner&per_page=100&page=${page++}`)).json();
    repos.push(...batch);
    if (batch.length < 100) break;
  }
  repos = repos.filter((r) => !r.fork && !r.private && r.name.toLowerCase() !== USER.toLowerCase());
  for (const r of repos) r.commits = await commitCount(r.full_name);
  repos.sort((a, b) => b.commits - a.commits || b.stargazers_count - a.stargazers_count ||
    new Date(b.pushed_at) - new Date(a.pushed_at));
  const top = repos.slice(0, 4);

  const gq = await fetch("https://api.github.com/graphql", {
    method: "POST", headers: H,
    body: JSON.stringify({ query: `{ user(login:"${USER}"){ contributionsCollection{ contributionCalendar{ totalContributions } } } }` }),
  }).then((r) => r.json()).catch(() => ({}));
  const contributions = gq?.data?.user?.contributionsCollection?.contributionCalendar?.totalContributions ?? Number(process.env.CONTRIB_FALLBACK || 0);

  const stats = {
    stars: repos.reduce((n, r) => n + r.stargazers_count, 0),
    contributions, repos: user.public_repos, followers: user.followers,
  };

  mkdirSync("assets", { recursive: true });
  for (const [name, t] of Object.entries(THEMES)) {
    writeFileSync(`assets/banner-${name}.svg`, banner(t));
    writeFileSync(`assets/signal-${name}.svg`, signal(t, stats));
    top.forEach((r, i) => writeFileSync(`assets/project-${i}-${name}.svg`, card(t, r, i)));
  }

  const pic = (file, w, alt) => `<picture><source media="(prefers-color-scheme: light)" srcset="assets/${file}-light.svg"/><img src="assets/${file}-dark.svg" width="${w}" alt="${esc(alt)}"/></picture>`;
  const block = top.map((r, i) =>
    `<a href="${r.html_url}">${pic(`project-${i}`, "49%", `${r.name}: ${r.commits} commits`)}</a>`
  ).join("\n");
  const readme = readFileSync("README.md", "utf8").replace(
    /<!--TOP:START-->[\s\S]*<!--TOP:END-->/,
    `<!--TOP:START-->\n${block}\n<!--TOP:END-->`
  );
  writeFileSync("README.md", readme);
  console.log("Top:", top.map((r) => `${r.name} (${r.commits})`).join(", "));
}
main().catch((e) => { console.error(e); process.exit(1); });
