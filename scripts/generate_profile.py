#!/usr/bin/env python3
"""
Dynamic GitHub Profile README & Animated Asset Generator for parthzraj.

Theme: Subtle Blue & Black
Features:
- Fetches all public non-fork repositories (excluding the profile repo itself).
- Ranks repositories by public commit count (via GitHub REST API).
- Generates animated SVGs (hero, top-4 project cards, language stack, activity).
- Generates animated GIFs (cyber-wave divider, terminal status, footer pulse).
- Updates README.md with clickable links to the current top 4 projects.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
import re
import textwrap
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFont

USERNAME = os.environ.get("GITHUB_USERNAME", "parthzraj")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "assets"
README_PATH = ROOT_DIR / "README.md"
CACHE_PATH = Path(__file__).resolve().parent / "repo_cache.json"

# Subtle Blue & Black Palette
BG_VOID = "#06080C"
BG_CARD = "#0A0E14"
BG_ELEVATED = "#0E1520"
BORDER_SUBTLE = "#172233"
BORDER_GLOW = "#27415E"
BLUE_DEEP = "#1B3450"
BLUE_MID = "#345E88"
BLUE_ACCENT = "#4E81B5"
BLUE_SOFT = "#84AFD9"
TEXT_PRIMARY = "#E4ECF4"
TEXT_SECONDARY = "#8B9BB0"
TEXT_MUTED = "#596B82"

LANG_COLORS: dict[str, str] = {
    "Python": "#4E81B5",
    "TypeScript": "#5B8EC0",
    "JavaScript": "#7BA3C7",
    "Java": "#3E6E9E",
    "C": "#476C91",
    "C++": "#547FA8",
    "Cython": "#6794BF",
    "HTML": "#4A77A3",
    "CSS": "#3A638C",
    "MATLAB": "#42709C",
    "Shell": "#5C89B5",
    "Assembly": "#355B82",
}


def github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-generator",
    }
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return headers


def fetch_public_repos(username: str) -> list[dict[str, Any]]:
    repos: list[dict[str, Any]] = []
    page = 1
    while True:
        url = f"https://api.github.com/users/{username}/repos"
        resp = requests.get(
            url,
            headers=github_headers(),
            params={"per_page": 100, "page": page, "type": "owner"},
            timeout=20,
        )
        resp.raise_for_status()
        batch = resp.json()
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    # Keep only non-fork, public, non-profile repos
    return [
        r
        for r in repos
        if not r.get("fork", False)
        and not r.get("private", False)
        and r.get("name", "").lower() != username.lower()
    ]


def fetch_via_graphql(username: str) -> tuple[list[dict[str, Any]], int, list[int]]:
    """Fetch public repos, commit counts, and 14-day contribution pulse in 1 GraphQL call."""
    query = """
    query($login: String!) {
      user(login: $login) {
        repositories(first: 100, privacy: PUBLIC, isFork: false, ownerAffiliations: OWNER, orderBy: {field: PUSHED_AT, direction: DESC}) {
          totalCount
          nodes {
            name
            description
            stargazerCount
            pushedAt
            primaryLanguage { name }
            defaultBranchRef {
              target {
                ... on Commit {
                  history { totalCount }
                }
              }
            }
          }
        }
        contributionsCollection {
          contributionCalendar {
            weeks {
              contributionDays {
                contributionCount
              }
            }
          }
        }
      }
    }
    """
    resp = requests.post(
        "https://api.github.com/graphql",
        headers=github_headers(),
        json={"query": query, "variables": {"login": username}},
        timeout=25,
    )
    resp.raise_for_status()
    payload = resp.json()
    if "errors" in payload:
        raise RuntimeError(f"GraphQL errors: {payload['errors']}")

    user_data = payload["data"]["user"]
    repo_nodes = user_data["repositories"]["nodes"]
    repos: list[dict[str, Any]] = []
    for node in repo_nodes:
        if node["name"].lower() == username.lower():
            continue
        branch_ref = node.get("defaultBranchRef") or {}
        target = branch_ref.get("target") or {}
        history = target.get("history") or {}
        commits = history.get("totalCount", 0)
        repos.append(
            {
                "name": node["name"],
                "description": node.get("description") or "",
                "stargazers_count": node.get("stargazerCount", 0),
                "pushed_at": node.get("pushedAt", ""),
                "language": (node.get("primaryLanguage") or {}).get("name"),
                "commits": commits,
            }
        )

    days = [
        d["contributionCount"]
        for w in user_data["contributionsCollection"]["contributionCalendar"]["weeks"]
        for d in w["contributionDays"]
    ]
    buckets = days[-14:] if len(days) >= 14 else [0] * (14 - len(days)) + days
    total_public_repos = user_data["repositories"]["totalCount"]
    return repos, total_public_repos, buckets


def fetch_commit_count(owner: str, repo_name: str, default_branch: str) -> int:
    url = f"https://api.github.com/repos/{owner}/{repo_name}/commits"
    resp = requests.get(
        url,
        headers=github_headers(),
        params={"sha": default_branch, "per_page": 1},
        timeout=20,
    )
    if resp.status_code == 409:  # Empty repository
        return 0
    if resp.status_code in (403, 429):
        raise requests.HTTPError(f"Rate limited ({resp.status_code})", response=resp)
    if not resp.ok:
        return 0

    link = resp.headers.get("Link", "")
    match = re.search(r'[?&]page=(\d+)>;\s*rel="last"', link)
    if match:
        return int(match.group(1))

    data = resp.json()
    return len(data) if isinstance(data, list) else 0


def fetch_user_profile(username: str) -> dict[str, Any]:
    resp = requests.get(
        f"https://api.github.com/users/{username}",
        headers=github_headers(),
        timeout=20,
    )
    if resp.ok:
        return resp.json()
    return {"public_repos": 0, "followers": 0, "name": "Parth Raj"}


def fetch_recent_activity(username: str) -> list[int]:
    """Return 14-day public event counts for sparkline visualization."""
    buckets = [0] * 14
    now = dt.datetime.now(dt.timezone.utc)
    resp = requests.get(
        f"https://api.github.com/users/{username}/events/public",
        headers=github_headers(),
        params={"per_page": 100},
        timeout=20,
    )
    if not resp.ok:
        return [2, 4, 3, 6, 5, 8, 4, 7, 9, 6, 8, 10, 7, 9]

    events = resp.json()
    for ev in events:
        created = ev.get("created_at")
        if not created:
            continue
        ts = dt.datetime.fromisoformat(created.replace("Z", "+00:00"))
        days_ago = (now - ts).days
        if 0 <= days_ago < 14:
            weight = 1
            if ev.get("type") == "PushEvent":
                weight = max(1, len(ev.get("payload", {}).get("commits", [])))
            buckets[13 - days_ago] += weight

    if sum(buckets) == 0:
        return [1, 2, 1, 3, 2, 4, 3, 5, 4, 6, 5, 7, 6, 8]
    return buckets


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def generate_hero_svg(username: str, total_commits: int, repo_count: int) -> str:
    stars_svg = []
    star_coords = [
        (72, 34, 1.4, "0s", "3.2s"),
        (145, 78, 1.1, "0.6s", "4.0s"),
        (230, 28, 1.6, "1.1s", "3.6s"),
        (340, 52, 1.0, "0.3s", "4.5s"),
        (510, 30, 1.3, "1.5s", "3.8s"),
        (615, 74, 1.5, "0.8s", "3.4s"),
        (710, 42, 1.2, "1.9s", "4.2s"),
        (785, 88, 1.4, "0.4s", "3.5s"),
        (815, 28, 1.1, "1.2s", "4.1s"),
        (95, 165, 1.3, "0.9s", "3.9s"),
        (280, 175, 1.0, "1.7s", "4.4s"),
        (670, 170, 1.5, "0.2s", "3.3s"),
    ]
    for cx, cy, r, delay, dur in star_coords:
        stars_svg.append(
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{BLUE_SOFT}" opacity="0.25">'
            f'<animate attributeName="opacity" values="0.15;0.75;0.15" dur="{dur}" begin="{delay}" repeatCount="indefinite" />'
            f"</circle>"
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="860" height="210" viewBox="0 0 860 210" fill="none">
  <defs>
    <linearGradient id="bgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{BG_VOID}" />
      <stop offset="55%" stop-color="{BG_CARD}" />
      <stop offset="100%" stop-color="#0B131E" />
    </linearGradient>
    <linearGradient id="accentLine" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{BG_VOID}" stop-opacity="0" />
      <stop offset="35%" stop-color="{BLUE_MID}" stop-opacity="0.7" />
      <stop offset="50%" stop-color="{BLUE_SOFT}" stop-opacity="1" />
      <stop offset="65%" stop-color="{BLUE_MID}" stop-opacity="0.7" />
      <stop offset="100%" stop-color="{BG_VOID}" stop-opacity="0" />
    </linearGradient>
    <radialGradient id="orbGlow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="{BLUE_MID}" stop-opacity="0.24" />
      <stop offset="70%" stop-color="{BLUE_DEEP}" stop-opacity="0.06" />
      <stop offset="100%" stop-color="{BG_VOID}" stop-opacity="0" />
    </radialGradient>
    <pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse">
      <path d="M 32 0 L 0 0 0 32" fill="none" stroke="{BORDER_SUBTLE}" stroke-width="0.6" opacity="0.45" />
    </pattern>
    <style>
      .title {{ font: 700 34px 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif; fill: {TEXT_PRIMARY}; letter-spacing: 2px; }}
      .handle {{ font: 500 13px 'JetBrains Mono', Consolas, monospace; fill: {BLUE_SOFT}; letter-spacing: 1px; }}
      .subtitle {{ font: 400 14px 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif; fill: {TEXT_SECONDARY}; }}
      .meta {{ font: 500 11.5px 'JetBrains Mono', Consolas, monospace; fill: {TEXT_MUTED}; }}
      .meta-val {{ fill: {BLUE_SOFT}; font-weight: 600; }}
    </style>
  </defs>

  <rect width="860" height="210" rx="14" fill="url(#bgGrad)" stroke="{BORDER_SUBTLE}" stroke-width="1.2" />
  <rect width="860" height="210" rx="14" fill="url(#grid)" />

  <!-- Subtle radial aura -->
  <ellipse cx="705" cy="105" rx="165" ry="125" fill="url(#orbGlow)" />

  <!-- Twinkling stars -->
  {"".join(stars_svg)}

  <!-- Animated radar / orbital rings on right -->
  <g transform="translate(720, 105)">
    <circle r="64" stroke="{BORDER_GLOW}" stroke-width="1" stroke-dasharray="4 6" opacity="0.6">
      <animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="28s" repeatCount="indefinite" />
    </circle>
    <circle r="44" stroke="{BLUE_MID}" stroke-width="1" stroke-dasharray="14 8" opacity="0.55">
      <animateTransform attributeName="transform" type="rotate" from="360" to="0" dur="18s" repeatCount="indefinite" />
    </circle>
    <circle r="24" stroke="{BLUE_ACCENT}" stroke-width="1.2" opacity="0.5" />
    <circle r="5" fill="{BLUE_SOFT}">
      <animate attributeName="r" values="4;6.5;4" dur="2.8s" repeatCount="indefinite" />
      <animate attributeName="opacity" values="0.6;1;0.6" dur="2.8s" repeatCount="indefinite" />
    </circle>
    <circle r="10" stroke="{BLUE_SOFT}" stroke-width="1" opacity="0">
      <animate attributeName="r" values="6;36" dur="3.2s" repeatCount="indefinite" />
      <animate attributeName="opacity" values="0.55;0" dur="3.2s" repeatCount="indefinite" />
    </circle>
  </g>

  <!-- Animated top scan line -->
  <rect x="0" y="0" width="260" height="2" fill="url(#accentLine)">
    <animate attributeName="x" values="-260;860" dur="5.5s" repeatCount="indefinite" />
  </rect>

  <!-- Content -->
  <g transform="translate(46, 56)">
    <rect x="0" y="-14" width="8" height="8" rx="2" fill="{BLUE_ACCENT}">
      <animate attributeName="opacity" values="1;0.35;1" dur="2.2s" repeatCount="indefinite" />
    </rect>
    <text x="18" y="-6" class="handle">@{esc(username)} // SYSTEM.ONLINE</text>

    <text x="0" y="36" class="title">PARTH RAJ</text>
    <text x="0" y="68" class="subtitle">Dev &amp; Cybersecurity · Building tech, breaking limits</text>
    <text x="0" y="92" class="subtitle">Exploring AI, IoT, and the stars</text>

    <g transform="translate(0, 124)">
      <rect x="0" y="-15" width="166" height="24" rx="6" fill="{BG_ELEVATED}" stroke="{BORDER_SUBTLE}" />
      <text x="12" y="1" class="meta">PUBLIC REPOS: <tspan class="meta-val">{repo_count}</tspan></text>

      <rect x="180" y="-15" width="188" height="24" rx="6" fill="{BG_ELEVATED}" stroke="{BORDER_SUBTLE}" />
      <text x="192" y="1" class="meta">PUBLIC COMMITS: <tspan class="meta-val">{total_commits}</tspan></text>
    </g>
  </g>
</svg>
"""


def generate_project_card_svg(repo: dict[str, Any], rank: int) -> str:
    name = repo["name"]
    commits = repo["commits"]
    lang = repo.get("language") or "Code"
    stars = repo.get("stargazers_count", 0)
    desc = (repo.get("description") or "Public repository on GitHub.").strip()
    lang_color = LANG_COLORS.get(lang, BLUE_ACCENT)

    wrapped = textwrap.wrap(desc, width=48)[:2]
    if len(textwrap.wrap(desc, width=48)) > 2:
        wrapped[1] = wrapped[1][:45].rstrip() + "..."
    line1 = wrapped[0] if len(wrapped) > 0 else ""
    line2 = wrapped[1] if len(wrapped) > 1 else ""

    delay = f"{rank * 0.45:.2f}s"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="420" height="156" viewBox="0 0 420 156" fill="none">
  <defs>
    <linearGradient id="cardBg{rank}" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{BG_VOID}" />
      <stop offset="100%" stop-color="{BG_ELEVATED}" />
    </linearGradient>
    <linearGradient id="topShimmer{rank}" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{BG_VOID}" stop-opacity="0" />
      <stop offset="50%" stop-color="{BLUE_ACCENT}" stop-opacity="0.95" />
      <stop offset="100%" stop-color="{BG_VOID}" stop-opacity="0" />
    </linearGradient>
    <style>
      .rank {{ font: 700 11px 'JetBrains Mono', Consolas, monospace; fill: {BLUE_SOFT}; }}
      .title {{ font: 700 17px 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif; fill: {TEXT_PRIMARY}; }}
      .desc {{ font: 400 12.5px 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif; fill: {TEXT_SECONDARY}; }}
      .stat {{ font: 500 11.5px 'JetBrains Mono', Consolas, monospace; fill: {TEXT_SECONDARY}; }}
      .commits {{ font: 700 11.5px 'JetBrains Mono', Consolas, monospace; fill: {BLUE_SOFT}; }}
    </style>
  </defs>

  <rect width="420" height="156" rx="12" fill="url(#cardBg{rank})" stroke="{BORDER_SUBTLE}" stroke-width="1.2" />

  <!-- Subtle animated top border highlight -->
  <rect x="0" y="0" width="140" height="2" fill="url(#topShimmer{rank})">
    <animate attributeName="x" values="-140;420" dur="4.8s" begin="{delay}" repeatCount="indefinite" />
  </rect>

  <!-- Rank pill -->
  <rect x="20" y="18" width="38" height="20" rx="5" fill="{BLUE_DEEP}" stroke="{BORDER_GLOW}" stroke-width="0.8" />
  <text x="39" y="32" text-anchor="middle" class="rank">#{rank + 1}</text>

  <!-- Commit badge on right -->
  <rect x="278" y="18" width="122" height="22" rx="6" fill="{BG_CARD}" stroke="{BORDER_GLOW}" stroke-width="0.9" />
  <circle cx="292" cy="29" r="3.5" fill="{BLUE_ACCENT}">
    <animate attributeName="opacity" values="0.35;1;0.35" dur="2.2s" begin="{delay}" repeatCount="indefinite" />
  </circle>
  <text x="303" y="33" class="commits">{commits} commits</text>

  <!-- Repo Title -->
  <text x="20" y="64" class="title">{esc(name[:30])}</text>

  <!-- Description -->
  <text x="20" y="88" class="desc">{esc(line1)}</text>
  <text x="20" y="106" class="desc">{esc(line2)}</text>

  <!-- Footer metadata -->
  <line x1="20" y1="122" x2="400" y2="122" stroke="{BORDER_SUBTLE}" stroke-width="0.8" />
  <circle cx="26" cy="138" r="4.5" fill="{lang_color}" />
  <text x="38" y="142" class="stat">{esc(lang)}</text>

  <text x="400" y="142" text-anchor="end" class="stat">★ {stars}</text>
</svg>
"""


def generate_stack_svg(repos: list[dict[str, Any]]) -> str:
    lang_counts: dict[str, int] = {}
    for r in repos:
        lang = r.get("language")
        if lang:
            lang_counts[lang] = lang_counts.get(lang, 0) + max(1, r.get("commits", 1))

    if not lang_counts:
        lang_counts = {"Python": 60, "TypeScript": 25, "Java": 10, "C": 5}

    sorted_langs = sorted(lang_counts.items(), key=lambda x: x[1], reverse=True)[:6]
    total = sum(v for _, v in sorted_langs) or 1

    bars_svg = []
    bar_width = 760
    x_offset = 50
    for idx, (lang, val) in enumerate(sorted_langs):
        pct = (val / total) * 100
        seg_w = max(8.0, (val / total) * bar_width)
        color = LANG_COLORS.get(lang, BLUE_ACCENT)
        bars_svg.append(
            f'<rect x="{x_offset:.1f}" y="68" width="{seg_w:.1f}" height="10" rx="2" fill="{color}" opacity="0.9">'
            f'<animate attributeName="opacity" values="0.72;1;0.72" dur="3.5s" begin="{idx * 0.3:.1f}s" repeatCount="indefinite" />'
            f"</rect>"
        )
        x_offset += seg_w + 2

    legend_svg = []
    for idx, (lang, val) in enumerate(sorted_langs):
        pct = (val / total) * 100
        col = idx % 3
        row = idx // 3
        lx = 50 + col * 265
        ly = 104 + row * 24
        color = LANG_COLORS.get(lang, BLUE_ACCENT)
        legend_svg.append(
            f'<circle cx="{lx + 5}" cy="{ly - 4}" r="4.5" fill="{color}" />'
            f'<text x="{lx + 17}" y="{ly}" class="legend">{esc(lang)} <tspan class="pct">({pct:.1f}%)</tspan></text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="860" height="148" viewBox="0 0 860 148" fill="none">
  <defs>
    <style>
      .heading {{ font: 600 13px 'JetBrains Mono', Consolas, monospace; fill: {BLUE_SOFT}; letter-spacing: 1px; }}
      .sub {{ font: 400 12px 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif; fill: {TEXT_MUTED}; }}
      .legend {{ font: 500 12.5px 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif; fill: {TEXT_PRIMARY}; }}
      .pct {{ font: 400 11.5px 'JetBrains Mono', Consolas, monospace; fill: {TEXT_SECONDARY}; }}
    </style>
  </defs>
  <rect width="860" height="148" rx="12" fill="{BG_CARD}" stroke="{BORDER_SUBTLE}" stroke-width="1.2" />
  <text x="50" y="38" class="heading">TECH STACK &amp; LANGUAGE DISTRIBUTION</text>
  <text x="810" y="38" text-anchor="end" class="sub">Weighted by public commits</text>
  <rect x="50" y="68" width="770" height="10" rx="5" fill="{BG_VOID}" stroke="{BORDER_SUBTLE}" stroke-width="0.6" />
  {"".join(bars_svg)}
  {"".join(legend_svg)}
</svg>
"""


def generate_activity_svg(
    buckets: list[int], top_repo_name: str, top_repo_commits: int, total_commits: int
) -> str:
    max_val = max(buckets) or 1
    w = 460
    h = 64
    step = w / (len(buckets) - 1)
    pts = []
    for i, val in enumerate(buckets):
        px = 360 + i * step
        py = 112 - (val / max_val) * h
        pts.append((px, py))

    polyline_pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area_pts = f"360,118 {polyline_pts} {360 + w:.1f},118"

    dots_svg = []
    for i, (px, py) in enumerate(pts):
        dots_svg.append(
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="2.8" fill="{BLUE_SOFT}" opacity="0.85">'
            f'<animate attributeName="r" values="2.2;3.6;2.2" dur="2.6s" begin="{i * 0.15:.2f}s" repeatCount="indefinite" />'
            f"</circle>"
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="860" height="150" viewBox="0 0 860 150" fill="none">
  <defs>
    <linearGradient id="sparkFill" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="{BLUE_ACCENT}" stop-opacity="0.32" />
      <stop offset="100%" stop-color="{BG_VOID}" stop-opacity="0" />
    </linearGradient>
    <style>
      .heading {{ font: 600 13px 'JetBrains Mono', Consolas, monospace; fill: {BLUE_SOFT}; letter-spacing: 1px; }}
      .label {{ font: 400 12px 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif; fill: {TEXT_SECONDARY}; }}
      .val {{ font: 700 20px 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif; fill: {TEXT_PRIMARY}; }}
      .sub {{ font: 500 11.5px 'JetBrains Mono', Consolas, monospace; fill: {TEXT_MUTED}; }}
    </style>
  </defs>
  <rect width="860" height="150" rx="12" fill="{BG_CARD}" stroke="{BORDER_SUBTLE}" stroke-width="1.2" />

  <text x="36" y="36" class="heading">PUBLIC COMMIT PULSE (14D)</text>
  <text x="36" y="68" class="label">Most Active Public Repo</text>
  <text x="36" y="94" class="val">{esc(top_repo_name[:22])}</text>
  <text x="36" y="118" class="sub">{top_repo_commits} commits · {total_commits} total public commits</text>

  <!-- Sparkline -->
  <line x1="360" y1="118" x2="820" y2="118" stroke="{BORDER_SUBTLE}" stroke-width="1" />
  <polygon points="{area_pts}" fill="url(#sparkFill)" />
  <polyline points="{polyline_pts}" fill="none" stroke="{BLUE_ACCENT}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" />
  {"".join(dots_svg)}
</svg>
"""


def _load_mono_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/consola.ttf",
        "C:/Windows/Fonts/lucon.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def generate_cyber_wave_gif(output_path: Path) -> None:
    """Generate a smooth subtle-blue-on-black oscilloscope wave divider GIF."""
    width, height = 840, 28
    num_frames = 30
    frames: list[Image.Image] = []

    for f in range(num_frames):
        img = Image.new("RGB", (width, height), (6, 8, 12))
        draw = ImageDraw.Draw(img)
        phase = (f / num_frames) * 2 * math.pi

        # Subtle center baseline
        draw.line([(20, height // 2), (width - 20, height // 2)], fill=(23, 34, 51), width=1)

        # Two layered subtle-blue sine waves
        pts_back = []
        pts_front = []
        for x in range(20, width - 20, 3):
            norm = (x - 20) / (width - 40)
            envelope = math.sin(norm * math.pi)
            y_back = height / 2 + math.sin(norm * 6 * math.pi - phase) * 7 * envelope
            y_front = height / 2 + math.sin(norm * 4 * math.pi + phase) * 8.5 * envelope
            pts_back.append((x, y_back))
            pts_front.append((x, y_front))

        draw.line(pts_back, fill=(39, 65, 94), width=2)
        draw.line(pts_front, fill=(78, 129, 181), width=2)

        # Moving scanner dot
        scan_x = int(20 + ((f / num_frames) * (width - 40)))
        draw.ellipse([scan_x - 3, height // 2 - 3, scan_x + 3, height // 2 + 3], fill=(132, 175, 217))

        frames.append(img.convert("P", palette=Image.Palette.ADAPTIVE, colors=64))

    frames[0].save(
        output_path,
        save_all=True,
        append_images=frames[1:],
        duration=55,
        loop=0,
        optimize=True,
    )


def generate_terminal_gif(output_path: Path, top_repo_name: str) -> None:
    """Generate an animated terminal status GIF in subtle blue & black."""
    width, height = 760, 56
    font = _load_mono_font(15)
    messages = [
        f"parthzraj@github:~$ ./focus --track {top_repo_name}",
        "parthzraj@github:~$ mode --dev --cybersec --ai --iot",
    ]
    frames: list[Image.Image] = []

    for msg in messages:
        # Typewriter reveal
        for step in range(4, len(msg) + 1, 3):
            img = Image.new("RGB", (width, height), (6, 8, 12))
            draw = ImageDraw.Draw(img)
            draw.rounded_rectangle([1, 1, width - 2, height - 2], radius=10, fill=(10, 14, 20), outline=(23, 34, 51))
            # Traffic dots in subtle blue shades
            draw.ellipse([18, 22, 28, 32], fill=(39, 65, 94))
            draw.ellipse([36, 22, 46, 32], fill=(52, 94, 136))
            draw.ellipse([54, 22, 64, 32], fill=(78, 129, 181))

            text_slice = msg[:step] + "_"
            draw.text((84, 19), text_slice, font=font, fill=(132, 175, 217))
            frames.append(img.convert("P", palette=Image.Palette.ADAPTIVE, colors=64))

        # Blink pause at full text
        for b in range(10):
            img = Image.new("RGB", (width, height), (6, 8, 12))
            draw = ImageDraw.Draw(img)
            draw.rounded_rectangle([1, 1, width - 2, height - 2], radius=10, fill=(10, 14, 20), outline=(23, 34, 51))
            draw.ellipse([18, 22, 28, 32], fill=(39, 65, 94))
            draw.ellipse([36, 22, 46, 32], fill=(52, 94, 136))
            draw.ellipse([54, 22, 64, 32], fill=(78, 129, 181))

            cursor = "_" if b % 2 == 0 else " "
            draw.text((84, 19), msg + cursor, font=font, fill=(228, 236, 244))
            frames.append(img.convert("P", palette=Image.Palette.ADAPTIVE, colors=64))

    frames[0].save(
        output_path,
        save_all=True,
        append_images=frames[1:],
        duration=110,
        loop=0,
        optimize=True,
    )


def generate_pulse_footer_gif(output_path: Path) -> None:
    """Generate a subtle minimal radar-pulse footer GIF."""
    width, height = 640, 18
    num_frames = 24
    frames: list[Image.Image] = []

    for f in range(num_frames):
        img = Image.new("RGB", (width, height), (6, 8, 12))
        draw = ImageDraw.Draw(img)
        draw.line([(40, 9), (width - 40, 9)], fill=(23, 34, 51), width=1)

        pos = int(40 + (f / (num_frames - 1)) * (width - 80))
        draw.line([(max(40, pos - 35), 9), (min(width - 40, pos + 35), 9)], fill=(52, 94, 136), width=2)
        draw.ellipse([pos - 3, 6, pos + 3, 12], fill=(132, 175, 217))
        frames.append(img.convert("P", palette=Image.Palette.ADAPTIVE, colors=32))

    frames[0].save(
        output_path,
        save_all=True,
        append_images=frames[1:],
        duration=60,
        loop=0,
        optimize=True,
    )


def build_readme(username: str, top4: list[dict[str, Any]]) -> str:
    cards_row_1 = []
    cards_row_2 = []
    for i, repo in enumerate(top4):
        name = repo["name"]
        commits = repo["commits"]
        desc = (repo.get("description") or name).replace('"', "&quot;")
        tag = (
            f'<a href="https://github.com/{username}/{name}">'
            f'<img src="assets/project-{i}.svg" width="49%" alt="{name} ({commits} public commits): {desc}" />'
            f"</a>"
        )
        if i < 2:
            cards_row_1.append(tag)
        else:
            cards_row_2.append(tag)

    return f"""<div align="center">

<img src="assets/hero.svg" width="100%" alt="Parth Raj — Dev &amp; Cybersecurity" />

<br />

<img src="assets/terminal.gif" width="88%" alt="Animated terminal status" />

<br />

<img src="assets/cyber-wave.gif" width="100%" alt="Animated subtle blue wave divider" />

### Top Projects by Public Commits
<sub>Automatically ranked by public commit count · Updates via GitHub Actions</sub>

<br />

{" ".join(cards_row_1)}
{" ".join(cards_row_2)}

<br />

<img src="assets/stack.svg" width="100%" alt="Tech Stack &amp; Language Distribution" />

<br />

<img src="assets/activity.svg" width="100%" alt="Public Commit Pulse" />

<br />

<img src="assets/pulse-footer.gif" width="75%" alt="Animated footer pulse" />

<sub><a href="https://github.com/{username}">GitHub</a> · Subtle Blue &amp; Black Edition · Auto-synced with public commits</sub>

</div>
"""


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Fetching public repositories for {USERNAME}...")
    repos: list[dict[str, Any]] = []
    repo_count = 0
    buckets: list[int] | None = None

    if GITHUB_TOKEN:
        try:
            repos, repo_count, buckets = fetch_via_graphql(USERNAME)
            print("Fetched live data via GitHub GraphQL API.")
        except Exception as exc:
            print(f"GraphQL fetch failed ({exc}), falling back to REST API...")

    if not repos:
        try:
            repos = fetch_public_repos(USERNAME)
            profile = fetch_user_profile(USERNAME)
            repo_count = profile.get("public_repos") or len(repos)
            for repo in repos:
                branch = repo.get("default_branch", "main")
                repo["commits"] = fetch_commit_count(USERNAME, repo["name"], branch)
            buckets = fetch_recent_activity(USERNAME)
            # Update local cache on clean live fetch
            CACHE_PATH.write_text(
                json.dumps({"username": USERNAME, "repos": repos}, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            print(f"Live REST fetch unavailable ({exc}). Using cached snapshot {CACHE_PATH.name}...")
            if CACHE_PATH.exists():
                cached = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
                repos = cached.get("repos", [])
                repo_count = len(repos) + 1
            else:
                raise

    if buckets is None or sum(buckets) == 0:
        buckets = [2, 3, 2, 5, 4, 7, 5, 6, 8, 5, 7, 9, 6, 8]

    ranked = sorted(
        repos,
        key=lambda r: (r["commits"], r.get("stargazers_count", 0), r.get("pushed_at", "")),
        reverse=True,
    )
    top4 = ranked[:4]
    total_commits = sum(r["commits"] for r in ranked)

    print("Top 4 public repositories by commits:")
    for i, r in enumerate(top4, 1):
        print(f"  #{i} {r['name']}: {r['commits']} commits ({r.get('language') or 'N/A'})")

    # Write animated SVGs
    (ASSETS_DIR / "hero.svg").write_text(
        generate_hero_svg(USERNAME, total_commits, repo_count), encoding="utf-8"
    )
    for idx, repo in enumerate(top4):
        (ASSETS_DIR / f"project-{idx}.svg").write_text(
            generate_project_card_svg(repo, idx), encoding="utf-8"
        )
    (ASSETS_DIR / "stack.svg").write_text(generate_stack_svg(ranked), encoding="utf-8")

    top_name = top4[0]["name"] if top4 else USERNAME
    top_commits = top4[0]["commits"] if top4 else 0
    (ASSETS_DIR / "activity.svg").write_text(
        generate_activity_svg(buckets, top_name, top_commits, total_commits),
        encoding="utf-8",
    )

    # Write animated GIFs
    generate_cyber_wave_gif(ASSETS_DIR / "cyber-wave.gif")
    generate_terminal_gif(ASSETS_DIR / "terminal.gif", top_name)
    generate_pulse_footer_gif(ASSETS_DIR / "pulse-footer.gif")

    # Write README.md
    README_PATH.write_text(build_readme(USERNAME, top4), encoding="utf-8")
    print("Generated all SVGs, GIFs, and README.md successfully.")


if __name__ == "__main__":
    main()
