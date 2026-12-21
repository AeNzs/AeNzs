#!/usr/bin/env python3
"""Generate cohesive daylight sky & turquoise sea GitHub profile SVGs for AeNzs.

Reads palette settings from ./theme.json and writes:
  - assets/terminal.svg    (deep-ocean glass terminal + live neofetch stats)
  - assets/languages.svg   (commit-weighted languages across owned + contributed repos)
  - assets/telemetry.svg   (contribution metrics, streaks, weekday cadence, 52w waveform)
  - assets/oss.svg         (public open-source contributions & featured public repos)

With --all, also writes:
  - assets/header.svg      (bright daylight sky, clouds, sun reticle, animated ocean waves)
  - assets/divider.svg     (nautical compass wave-glint divider)
  - assets/cards.svg       (identity + focus & stack cards)
  - assets/about.svg       (how I work)
  - assets/footer.svg      (horizon sunset-free daylight sky + ocean wave footer)

With --init-snake, writes:
  - assets/snake.svg       (light-mode animated contribution-eating snake)
  - assets/snake-dark.svg  (dark-mode animated contribution-eating snake)

Privacy guarantee:
  When GH_STATS_TOKEN is supplied with private repo access, private repos are
  ONLY used to compute anonymous aggregate counts (language shares, commit totals,
  calendar counts). Private repo names, descriptions, and URLs are NEVER written
  to any SVG or log output.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import math
import os
import subprocess
import sys
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any

# Vivid, high-contrast colors tuned for bright sunlit sky-glass backgrounds (#f0f9ff / #dcf4fb)
LANG_COLORS_LIGHT = {
    "Rust": "#c85a32",
    "TypeScript": "#2563eb",
    "Python": "#2b6cb0",
    "JavaScript": "#ca9a04",
    "HTML": "#dc4c24",
    "CSS": "#7c3aed",
    "C++": "#db2777",
    "C": "#475569",
    "C#": "#6d28d9",
    "Go": "#0284c7",
    "Java": "#c2410c",
    "Kotlin": "#7c3aed",
    "Shell": "#16a34a",
    "PowerShell": "#1d4ed8",
    "Batchfile": "#65a30d",
    "Rhai": "#d97706",
    "Standard ML": "#be123c",
    "NSIS": "#0891b2",
    "GDScript": "#3b6ea5",
    "GDShader": "#0284c7",
    "GLSL": "#4f46e5",
    "PLpgSQL": "#2563eb",
    "MDX": "#d97706",
    "Objective-C++": "#4338ca",
    "Luau": "#0284c7",
}

SHORT_LANG_NAMES = {
    "TypeScript": "TS",
    "JavaScript": "JS",
    "Python": "Py",
    "PowerShell": "PS",
    "Objective-C++": "ObjC++",
    "Batchfile": "Bat",
    "Standard ML": "SML",
}

FONT_STACK = (
    'ui-monospace,SFMono-Regular,Menlo,Consolas,'
    '"DejaVu Sans Mono","Liberation Mono","Courier New",monospace'
)

GRAPHQL_QUERY = """
query($login: String!, $includeViewer: Boolean!) {
  user(login: $login) {
    login
    name
    createdAt
    followers { totalCount }
    repositories(first: 50, privacy: PUBLIC, ownerAffiliations: OWNER, orderBy: {field: PUSHED_AT, direction: DESC}) {
      totalCount
      nodes {
        name
        nameWithOwner
        isPrivate
        isFork
        description
        stargazerCount
        forkCount
        pushedAt
        primaryLanguage { name color }
        defaultBranchRef {
          target {
            ... on Commit { history(first: 1) { totalCount } }
          }
        }
        languages(first: 12, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
    repositoriesContributedTo(first: 50, contributionTypes: [COMMIT, PULL_REQUEST, REPOSITORY], privacy: PUBLIC) {
      totalCount
      nodes {
        name
        nameWithOwner
        isPrivate
        description
        stargazerCount
        forkCount
        primaryLanguage { name color }
        languages(first: 12, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalPullRequestReviewContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            weekday
          }
        }
      }
      commitContributionsByRepository(maxRepositories: 50) {
        repository {
          nameWithOwner
          isPrivate
          isFork
          stargazerCount
          description
          primaryLanguage { name color }
          languages(first: 12, orderBy: {field: SIZE, direction: DESC}) {
            edges { size node { name color } }
          }
        }
        contributions { totalCount }
      }
      pullRequestContributionsByRepository(maxRepositories: 50) {
        repository {
          nameWithOwner
          isPrivate
          isFork
          stargazerCount
          description
          primaryLanguage { name color }
          languages(first: 12, orderBy: {field: SIZE, direction: DESC}) {
            edges { size node { name color } }
          }
        }
        contributions { totalCount }
      }
    }
  }
  viewer @include(if: $includeViewer) {
    login
    repositories(first: 100, ownerAffiliations: [OWNER, COLLABORATOR, ORGANIZATION_MEMBER]) {
      totalCount
      nodes {
        isPrivate
        isFork
        defaultBranchRef {
          target {
            ... on Commit { history(first: 1) { totalCount } }
          }
        }
        languages(first: 12, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}
"""


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def clamp(val: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, val))


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"


def tune_color_for_light(hex_color: str | None, name: str = "", max_lum: float = 0.56) -> str:
    """Ensure language colors remain vivid and readable on sunlit sky-glass cards."""
    if name in LANG_COLORS_LIGHT:
        return LANG_COLORS_LIGHT[name]
    if not hex_color or not hex_color.startswith("#"):
        return "#0284c7"
    r, g, b = hex_to_rgb(hex_color)
    lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
    if lum <= max_lum:
        return hex_color
    # Smoothly darken pale Linguist hues toward a saturated mid-tone
    scale = clamp(max_lum / max(0.01, lum) * 0.90, 0.35, 0.88)
    nr = int(round(r * scale))
    ng = int(round(g * scale))
    nb = int(round(b * scale))
    return rgb_to_hex(nr, ng, nb)


def fmt_num(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 10_000:
        return f"{n / 1_000:.0f}k"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def truncate(text: str, max_len: int) -> str:
    text = " ".join(text.split())
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


def wave_path(
    y_base: float,
    amp: float,
    cycles_per_period: int,
    bottom_y: float,
    width: float = 2000.0,
    period: float = 1000.0,
    phase: float = 0.0,
    amp2: float = 0.0,
    cycles2: int = 2,
    samples_per_period: int = 64,
    closed: bool = True,
) -> str:
    """Build a seamless periodic ocean wave SVG path that repeats identically every `period` px."""
    total_samples = int(round((width / period) * samples_per_period))
    pts: list[str] = []
    for i in range(total_samples + 1):
        x = (i / samples_per_period) * period
        ang = (2.0 * math.pi * cycles_per_period * x / period) + phase
        y = y_base + amp * math.sin(ang)
        if amp2:
            ang2 = (2.0 * math.pi * cycles2 * x / period) + phase * 1.4
            y += amp2 * math.cos(ang2)
        cmd = "M" if i == 0 else "L"
        pts.append(f"{cmd}{x:.1f},{y:.1f}")
    if closed:
        pts.append(f"L{width:.1f},{bottom_y:.1f} L0,{bottom_y:.1f} Z")
    return " ".join(pts)


def chamfer_wave_defs(prefix: str, w: int, h: int, theme: dict[str, str], opacity_a: float = 0.34, opacity_b: float = 0.22) -> tuple[str, str]:
    """Return clipPath def and subtle translucent wave ribbon inside a chamfered card."""
    clip_id = f"{prefix}cardclip"
    poly = f"16,0 {w},0 {w},{h - 16} {w - 16},{h} 0,{h} 0,16"
    wave_a = wave_path(h - 24, 5.5, 2, h + 4, width=w, period=w, phase=0.4, closed=True)
    wave_b = wave_path(h - 15, 4.0, 3, h + 4, width=w, period=w, phase=1.9, closed=True)
    c_wave = theme["card_wave"]
    c_soft = theme["border_soft"]
    defs = f'<clipPath id="{clip_id}"><polygon points="{poly}"/></clipPath>'
    layer = (
        f'<g clip-path="url(#{clip_id})">'
        f'<path d="{wave_a}" fill="{c_wave}" fill-opacity="{opacity_a:.2f}"/>'
        f'<path d="{wave_b}" fill="{c_soft}" fill-opacity="{opacity_b:.2f}"/>'
        f'</g>'
    )
    return defs, layer


def graphql_request(query: str, variables: dict[str, Any], token: str) -> dict[str, Any]:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "aenzs-profile-updater/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data and not data.get("data"):
        raise RuntimeError(f"GraphQL error: {data['errors']}")
    return data


def graphql_request_via_gh(query: str, login: str) -> dict[str, Any]:
    """Fallback for local VM runs using the authenticated `gh` CLI (never reads raw tokens)."""
    proc = subprocess.run(
        [
            "gh",
            "api",
            "graphql",
            "-f",
            f"query={query}",
            "-F",
            f"login={login}",
            "-F",
            "includeViewer=false",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    if "errors" in data and not data.get("data"):
        raise RuntimeError(f"GraphQL error: {data['errors']}")
    return data


def compute_stats(raw: dict[str, Any], include_private: bool, mode: str = "commit-weighted") -> dict[str, Any]:
    user = raw["data"]["user"]
    viewer = raw["data"].get("viewer") if include_private else None
    has_private_repos = False

    lang_scores: dict[str, float] = {}
    lang_colors: dict[str, str] = {}
    repos_scanned = 0

    if viewer and viewer.get("repositories", {}).get("nodes"):
        repo_nodes = viewer["repositories"]["nodes"]
        for r in repo_nodes:
            if r.get("isPrivate"):
                has_private_repos = True
            if r.get("isFork"):
                continue
            edges = (r.get("languages") or {}).get("edges") or []
            if not edges:
                continue
            repos_scanned += 1
            total_bytes = sum(e["size"] for e in edges)
            if total_bytes <= 0:
                continue
            ref = r.get("defaultBranchRef") or {}
            commits = ((ref.get("target") or {}).get("history") or {}).get("totalCount") or 1
            for e in edges:
                name = e["node"]["name"]
                color = e["node"].get("color")
                lang_colors[name] = tune_color_for_light(color, name)
                if mode == "bytes":
                    lang_scores[name] = lang_scores.get(name, 0.0) + float(e["size"])
                else:
                    lang_scores[name] = lang_scores.get(name, 0.0) + float(commits) * (float(e["size"]) / total_bytes)
    else:
        for r in (user.get("repositories") or {}).get("nodes") or []:
            if r.get("isFork"):
                continue
            edges = (r.get("languages") or {}).get("edges") or []
            if not edges:
                continue
            repos_scanned += 1
            total_bytes = sum(e["size"] for e in edges)
            if total_bytes <= 0:
                continue
            ref = r.get("defaultBranchRef") or {}
            commits = ((ref.get("target") or {}).get("history") or {}).get("totalCount") or 1
            for e in edges:
                name = e["node"]["name"]
                color = e["node"].get("color")
                lang_colors[name] = tune_color_for_light(color, name)
                if mode == "bytes":
                    lang_scores[name] = lang_scores.get(name, 0.0) + float(e["size"])
                else:
                    lang_scores[name] = lang_scores.get(name, 0.0) + float(commits) * (float(e["size"]) / total_bytes)

    cc = user["contributionsCollection"]
    contrib_repo_count = 0
    seen_contrib_names: set[str] = set()
    contrib_buckets = (cc.get("commitContributionsByRepository") or []) + (
        cc.get("pullRequestContributionsByRepository") or []
    )
    for item in contrib_buckets:
        repo = item.get("repository") or {}
        if repo.get("isPrivate"):
            continue
        rname = repo.get("nameWithOwner") or ""
        edges = (repo.get("languages") or {}).get("edges") or []
        if not edges:
            continue
        if rname and rname not in seen_contrib_names:
            seen_contrib_names.add(rname)
            contrib_repo_count += 1
        total_bytes = sum(e["size"] for e in edges)
        cnt = float((item.get("contributions") or {}).get("totalCount") or 0)
        if total_bytes <= 0 or cnt <= 0:
            continue
        for e in edges:
            name = e["node"]["name"]
            color = e["node"].get("color")
            lang_colors[name] = tune_color_for_light(color, name)
            if mode == "bytes":
                lang_scores[name] = lang_scores.get(name, 0.0) + float(e["size"]) * (cnt / 50.0)
            else:
                lang_scores[name] = lang_scores.get(name, 0.0) + cnt * (float(e["size"]) / total_bytes)

    repos_scanned += contrib_repo_count

    total_score = sum(lang_scores.values()) or 1.0
    languages = sorted(
        [
            {
                "name": name,
                "score": score,
                "pct": (score / total_score) * 100.0,
                "color": lang_colors.get(name, "#0284c7"),
            }
            for name, score in lang_scores.items()
            if score > 0
        ],
        key=lambda x: x["score"],
        reverse=True,
    )

    weeks = cc["contributionCalendar"]["weeks"]
    days = [d for w in weeks for d in w["contributionDays"]]
    total_contribs = int(cc["contributionCalendar"]["totalContributions"])
    active_days = sum(1 for d in days if d["contributionCount"] > 0)

    peak_day_count = 0
    peak_day_date = "—"
    for d in days:
        c = int(d["contributionCount"])
        if c > peak_day_count:
            peak_day_count = c
            peak_day_date = d["date"]

    longest_streak = 0
    tmp = 0
    for d in days:
        if d["contributionCount"] > 0:
            tmp += 1
            if tmp > longest_streak:
                longest_streak = tmp
        else:
            tmp = 0

    current_streak = 0
    for idx, d in enumerate(reversed(days)):
        if idx == 0 and d["contributionCount"] == 0:
            continue
        if d["contributionCount"] > 0:
            current_streak += 1
        else:
            break

    weekday_totals = [0] * 7
    for d in days:
        wd = int(d["weekday"])
        if 0 <= wd <= 6:
            weekday_totals[wd] += int(d["contributionCount"])

    weekly_totals = [sum(int(d["contributionCount"]) for d in w["contributionDays"]) for w in weeks]

    # Featured PUBLIC open-source repos / contributions (strictly isPrivate == False)
    oss_items: list[dict[str, Any]] = []
    contrib_stats: dict[str, dict[str, int]] = {}
    for item in cc.get("pullRequestContributionsByRepository") or []:
        repo = item.get("repository") or {}
        if repo.get("isPrivate"):
            continue
        key = repo.get("nameWithOwner", "")
        contrib_stats.setdefault(key, {"prs": 0, "commits": 0})
        contrib_stats[key]["prs"] += int((item.get("contributions") or {}).get("totalCount") or 0)
    for item in cc.get("commitContributionsByRepository") or []:
        repo = item.get("repository") or {}
        if repo.get("isPrivate"):
            continue
        key = repo.get("nameWithOwner", "")
        contrib_stats.setdefault(key, {"prs": 0, "commits": 0})
        contrib_stats[key]["commits"] += int((item.get("contributions") or {}).get("totalCount") or 0)

    seen_oss: set[str] = set()
    ext_repos = sorted(
        [r for r in (user.get("repositoriesContributedTo") or {}).get("nodes") or [] if not r.get("isPrivate")],
        key=lambda r: (r.get("stargazerCount", 0), contrib_stats.get(r.get("nameWithOwner", ""), {}).get("prs", 0)),
        reverse=True,
    )
    for r in ext_repos:
        nwo = r.get("nameWithOwner", "")
        if not nwo or nwo.lower() == f"{user['login']}/{user['login']}".lower():
            continue
        seen_oss.add(nwo)
        st = contrib_stats.get(nwo, {"prs": 0, "commits": 0})
        pl = r.get("primaryLanguage") or {}
        parts = []
        if st["prs"] > 0:
            parts.append(f"{st['prs']} PR{'s' if st['prs'] != 1 else ''}")
        if st["commits"] > 0:
            parts.append(f"{st['commits']} commit{'s' if st['commits'] != 1 else ''}")
        oss_items.append(
            {
                "name": nwo,
                "desc": r.get("description") or "Open-source contribution",
                "stars": int(r.get("stargazerCount") or 0),
                "lang": pl.get("name") or "CODE",
                "lang_color": tune_color_for_light(pl.get("color"), pl.get("name") or ""),
                "meta": " · ".join(parts) if parts else "CONTRIBUTOR",
                "tag": "CONTRIB",
            }
        )

    own_repos = [
        r
        for r in (user.get("repositories") or {}).get("nodes") or []
        if not r.get("isPrivate")
        and not r.get("isFork")
        and r.get("name", "").lower() != user["login"].lower()
    ]
    own_repos.sort(key=lambda r: (r.get("stargazerCount", 0), r.get("pushedAt") or ""), reverse=True)
    for r in own_repos:
        nwo = r.get("nameWithOwner") or f"{user['login']}/{r['name']}"
        if nwo in seen_oss:
            continue
        seen_oss.add(nwo)
        pl = r.get("primaryLanguage") or {}
        oss_items.append(
            {
                "name": nwo,
                "desc": r.get("description") or "Public repository",
                "stars": int(r.get("stargazerCount") or 0),
                "lang": pl.get("name") or "PUBLIC",
                "lang_color": tune_color_for_light(pl.get("color"), pl.get("name") or "") if pl.get("name") else "",
                "meta": f"UPDATED {(r.get('pushedAt') or '')[:10]}" if r.get("pushedAt") else "ACTIVE",
                "tag": "OWNER",
            }
        )

    today_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    return {
        "login": user["login"],
        "name": user.get("name") or user["login"],
        "created_year": (user.get("createdAt") or "2025")[:4],
        "followers": int((user.get("followers") or {}).get("totalCount") or 0),
        "mode_label": "PUB + PRIV" if has_private_repos else "PUBLIC ONLY",
        "weight_label": "BYTES" if mode == "bytes" else "COMMIT-WEIGHTED",
        "repos_scanned": repos_scanned,
        "languages": languages,
        "total_contribs": total_contribs,
        "public_commits": int(cc.get("totalCommitContributions") or 0),
        "prs": int(cc.get("totalPullRequestContributions") or 0),
        "issues": int(cc.get("totalIssueContributions") or 0),
        "reviews": int(cc.get("totalPullRequestReviewContributions") or 0),
        "private_contribs": int(cc.get("restrictedContributionsCount") or 0),
        "active_days": active_days,
        "total_days": len(days),
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "peak_day_count": peak_day_count,
        "peak_day_date": peak_day_date,
        "weekday_totals": weekday_totals,
        "weekly_totals": weekly_totals,
        "calendar_weeks": weeks,
        "oss": oss_items[:3],
        "updated_at": today_utc,
    }


def render_header_svg(theme: dict[str, str], login: str = "AeNzs") -> str:
    sky_top = theme["sky_top"]
    sky_upper = theme["sky_upper"]
    sky_mid = theme["sky_mid"]
    sky_horizon = theme["sky_horizon"]
    sun_core = theme["sun_core"]
    sun_mid = theme["sun_mid"]
    sun_glow = theme["sun_glow"]
    sea_far = theme["sea_far"]
    sea_mid = theme["sea_mid"]
    sea_near = theme["sea_near"]
    sea_deep = theme["sea_deep"]
    sea_abyss = theme["sea_abyss"]
    foam = theme["foam"]
    border = theme["border"]

    # Degree ticks for the nautical compass / sun reticle
    ticks = []
    for i in range(24):
        ang = math.radians(i * 15)
        is_major = i % 3 == 0
        r1 = 102.0 if is_major else 104.5
        r2 = 113.0 if is_major else 109.5
        op = "0.80" if is_major else "0.35"
        sw = "1.6" if is_major else "1.0"
        col = sun_core if is_major else foam
        x1, y1 = r1 * math.cos(ang), r1 * math.sin(ang)
        x2, y2 = r2 * math.cos(ang), r2 * math.sin(ang)
        ticks.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{col}" stroke-opacity="{op}" stroke-width="{sw}"/>'
        )

    # Seamless periodic ocean waves (period=1000, total width=2000)
    w_far_fill = wave_path(266, 6.0, 2, 342, width=2000, period=1000, phase=0.2, amp2=2.2, cycles2=5, closed=True)
    w_mid_fill = wave_path(283, 7.5, 3, 342, width=2000, period=1000, phase=1.4, amp2=2.5, cycles2=4, closed=True)
    w_mid_line = wave_path(283, 7.5, 3, 342, width=2000, period=1000, phase=1.4, amp2=2.5, cycles2=4, closed=False)
    w_near_fill = wave_path(303, 8.5, 2, 342, width=2000, period=1000, phase=2.6, amp2=3.0, cycles2=6, closed=True)
    w_near_line = wave_path(303, 8.5, 2, 342, width=2000, period=1000, phase=2.6, amp2=3.0, cycles2=6, closed=False)
    w_front_fill = wave_path(322, 6.0, 4, 342, width=2000, period=1000, phase=0.9, amp2=1.8, cycles2=7, closed=True)

    # Sun reflection sparkles shimmering beneath the sun reticle (x=730..905)
    sparkles = [
        (760, 260, 44, 2.2, 0.52, "3.2s", "0s"),
        (792, 269, 66, 2.6, 0.65, "2.8s", "0.6s"),
        (774, 279, 86, 3.0, 0.55, "3.6s", "1.1s"),
        (802, 291, 58, 3.2, 0.60, "2.9s", "0.3s"),
        (764, 304, 102, 3.0, 0.44, "4.0s", "0.9s"),
        (788, 316, 70, 2.6, 0.40, "3.4s", "1.5s"),
        (838, 264, 32, 2.0, 0.48, "3.0s", "0.8s"),
        (816, 327, 48, 2.4, 0.34, "3.8s", "0.4s"),
    ]
    sparkle_svg = "".join(
        f'<rect x="{sx}" y="{sy}" width="{sw}" height="{sh}" rx="{sh / 2:.1f}" fill="{sun_core}" opacity="{op}">'
        f'<animate attributeName="opacity" values="{op * 0.35:.2f};{op:.2f};{op * 0.35:.2f}" dur="{dur}" begin="{beg}" repeatCount="indefinite"/>'
        f'<animate attributeName="x" values="{sx};{sx + 8};{sx}" dur="{dur}" begin="{beg}" repeatCount="indefinite"/>'
        f'</rect>'
        for sx, sy, sw, sh, op, dur, beg in sparkles
    )

    # Soft translucent sunbeams radiating around (818, 148)
    rays = []
    for angle in (18, 62, 114, 156, 208, 250, 302, 344):
        a1 = math.radians(angle - 6)
        a2 = math.radians(angle + 6)
        r_in, r_out = 52, 290
        p = (
            f"M{818 + r_in * math.cos(a1):.1f},{148 + r_in * math.sin(a1):.1f} "
            f"L{818 + r_out * math.cos(a1):.1f},{148 + r_out * math.sin(a1):.1f} "
            f"L{818 + r_out * math.cos(a2):.1f},{148 + r_out * math.sin(a2):.1f} "
            f"L{818 + r_in * math.cos(a2):.1f},{148 + r_in * math.sin(a2):.1f} Z"
        )
        rays.append(f'<path d="{p}" fill="{sun_core}" fill-opacity="0.065"/>')

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 370" width="1000" height="370" role="img" aria-label="{esc(login)} - clear skies, open sea">
<defs>
  <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="{sky_top}"/>
    <stop offset="0.38" stop-color="{sky_upper}"/>
    <stop offset="0.74" stop-color="{sky_mid}"/>
    <stop offset="1" stop-color="{sky_horizon}"/>
  </linearGradient>
  <linearGradient id="oceanBase" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="{sea_far}"/>
    <stop offset="0.42" stop-color="{sea_mid}"/>
    <stop offset="0.78" stop-color="{sea_near}"/>
    <stop offset="1" stop-color="{sea_deep}"/>
  </linearGradient>
  <radialGradient id="sunGlow" cx="0.5" cy="0.5" r="0.5">
    <stop offset="0" stop-color="{sun_core}" stop-opacity="0.72"/>
    <stop offset="0.28" stop-color="{sun_mid}" stop-opacity="0.42"/>
    <stop offset="0.62" stop-color="{sun_glow}" stop-opacity="0.14"/>
    <stop offset="1" stop-color="{sun_glow}" stop-opacity="0"/>
  </radialGradient>
  <linearGradient id="cloudGrad" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#ffffff" stop-opacity="0.92"/>
    <stop offset="1" stop-color="#dff5ff" stop-opacity="0.56"/>
  </linearGradient>
  <clipPath id="frame"><rect width="1000" height="370" rx="10"/></clipPath>
  <clipPath id="skyClip"><rect width="1000" height="254"/></clipPath>
  <clipPath id="seaClip"><rect y="254" width="1000" height="86"/></clipPath>
  <filter id="softGlow" x="-30%" y="-30%" width="160%" height="160%">
    <feGaussianBlur stdDeviation="3.2" result="b"/>
    <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
  </filter>
  <filter id="sunDiscGlow" x="-50%" y="-50%" width="200%" height="200%">
    <feGaussianBlur stdDeviation="6" result="b"/>
    <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
  </filter>
</defs>
<style>
  text{{font-family:{FONT_STACK}}}
  .shimmer{{animation:shim 6s ease-in-out infinite}}
  @keyframes shim{{0%,100%{{transform:translate(0,0);opacity:0.55}}50%{{transform:translate(2px,-1px);opacity:0.85}}}}
</style>

<g clip-path="url(#frame)">
  <!-- Daylight sky -->
  <rect width="1000" height="256" fill="url(#sky)"/>

  <!-- Subtle sunlit rays + radial glow clipped to sky -->
  <g clip-path="url(#skyClip)">
    <g>
      {''.join(rays)}
      <animateTransform attributeName="transform" type="rotate" from="0 818 148" to="360 818 148" dur="140s" repeatCount="indefinite"/>
    </g>
    <circle cx="818" cy="148" r="235" fill="url(#sunGlow)"/>

    <!-- Fluffy daylight clouds drifting gently in upper-mid & right sky -->
    <g fill="url(#cloudGrad)">
      <g opacity="0.78">
        <path d="M510 102h92c11 0 19-7 19-16 0-8-6-15-15-16-4-11-15-19-28-19-10 0-19 5-24 13-3-1-6-2-9-2-10 0-19 7-21 16-8 1-14 7-14 14 0 6 5 10 10 10z"/>
        <animateTransform attributeName="transform" type="translate" values="0 0;22 0;0 0" dur="18s" repeatCount="indefinite"/>
      </g>
      <g opacity="0.60">
        <path d="M350 232h136c13 0 22-8 22-18 0-10-8-18-18-19-4-13-17-22-32-22-12 0-22 6-29 15-4-2-9-3-14-3-13 0-24 8-27 19-3-1-6-1-9-1-12 0-22 8-22 17 0 7 6 12 13 12z"/>
        <animateTransform attributeName="transform" type="translate" values="0 0;-26 0;0 0" dur="22s" repeatCount="indefinite"/>
      </g>
      <g opacity="0.72">
        <path d="M876 218h96c10 0 18-6 18-14 0-7-6-13-13-14-4-10-14-17-26-17-9 0-17 4-22 11-3-1-6-2-9-2-10 0-18 6-20 14-8 1-14 6-14 12 0 6 5 10 10 10z"/>
        <animateTransform attributeName="transform" type="translate" values="0 0;18 0;0 0" dur="20s" repeatCount="indefinite"/>
      </g>
      <g opacity="0.44">
        <path d="M610 198h82c8 0 14-5 14-12 0-6-5-11-11-12-3-8-11-14-21-14-7 0-14 3-18 9-2-1-5-1-8-1-8 0-15 5-16 11-6 1-11 5-11 10 0 5 4 9 9 9z"/>
        <animateTransform attributeName="transform" type="translate" values="0 0;16 0;0 0" dur="16s" repeatCount="indefinite"/>
      </g>
    </g>

    <!-- Distant gliding seabirds -->
    <g fill="none" stroke="{sea_abyss}" stroke-opacity="0.42" stroke-width="1.6" stroke-linecap="round">
      <g transform="translate(558 134)">
        <path d="M-9,2 Q-4,-4 0,0 Q4,-4 9,2">
          <animate attributeName="d" values="M-9,2 Q-4,-4 0,0 Q4,-4 9,2;M-9,-1 Q-4,-2 0,1 Q4,-2 9,-1;M-9,2 Q-4,-4 0,0 Q4,-4 9,2" dur="2.6s" repeatCount="indefinite"/>
        </path>
        <animateTransform attributeName="transform" type="translate" values="558 134;574 128;558 134" dur="11s" repeatCount="indefinite"/>
      </g>
      <g transform="translate(604 114)">
        <path d="M-7,1.5 Q-3,-3 0,0 Q3,-3 7,1.5">
          <animate attributeName="d" values="M-7,1.5 Q-3,-3 0,0 Q3,-3 7,1.5;M-7,-1 Q-3,-1.5 0,0.8 Q3,-1.5 7,-1;M-7,1.5 Q-3,-3 0,0 Q3,-3 7,1.5" dur="2.2s" begin="0.5s" repeatCount="indefinite"/>
        </path>
        <animateTransform attributeName="transform" type="translate" values="604 114;618 119;604 114" dur="13s" repeatCount="indefinite"/>
      </g>
      <g transform="translate(648 152)">
        <path d="M-6,1 Q-3,-2.5 0,0 Q3,-2.5 6,1"/>
        <animateTransform attributeName="transform" type="translate" values="648 152;636 148;648 152" dur="15s" repeatCount="indefinite"/>
      </g>
    </g>
  </g>

  <!-- Animated turquoise & azure ocean -->
  <rect y="254" width="1000" height="86" fill="url(#oceanBase)"/>
  <g clip-path="url(#seaClip)">
    <!-- Far wave -->
    <g>
      <path d="{w_far_fill}" fill="{sea_mid}" fill-opacity="0.72"/>
      <animateTransform attributeName="transform" type="translate" from="0 0" to="-1000 0" dur="16s" repeatCount="indefinite"/>
    </g>
    <!-- Sunlit water reflections -->
    {sparkle_svg}
    <!-- Mid wave -->
    <g>
      <path d="{w_mid_fill}" fill="{sea_near}" fill-opacity="0.62"/>
      <path d="{w_mid_line}" fill="none" stroke="{foam}" stroke-opacity="0.48" stroke-width="1.6"/>
      <animateTransform attributeName="transform" type="translate" from="0 0" to="-1000 0" dur="11.5s" repeatCount="indefinite"/>
    </g>
    <!-- Near wave -->
    <g>
      <path d="{w_near_fill}" fill="{sea_deep}" fill-opacity="0.70"/>
      <path d="{w_near_line}" fill="none" stroke="#ffffff" stroke-opacity="0.52" stroke-width="1.8"/>
      <animateTransform attributeName="transform" type="translate" from="0 0" to="-1000 0" dur="8.5s" repeatCount="indefinite"/>
    </g>
    <!-- Foreground swell -->
    <g>
      <path d="{w_front_fill}" fill="#074469" fill-opacity="0.78"/>
      <animateTransform attributeName="transform" type="translate" from="0 0" to="-1000 0" dur="13s" repeatCount="indefinite"/>
    </g>
  </g>
  <line x1="0" y1="254" x2="1000" y2="254" stroke="#ffffff" stroke-opacity="0.72" stroke-width="1.4" filter="url(#softGlow)"/>

  <!-- Rotating nautical compass & sun reticle -->
  <g transform="translate(818 148)">
    <circle r="54" fill="{sun_mid}" fill-opacity="0.28" filter="url(#sunDiscGlow)"/>
    <g>
      {''.join(ticks)}
      <animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="90s" repeatCount="indefinite"/>
    </g>
    <circle r="94" fill="none" stroke="#ffffff" stroke-opacity="0.58" stroke-width="1.2" stroke-dasharray="2 8">
      <animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="55s" repeatCount="indefinite"/>
    </circle>
    <circle r="74" fill="none" stroke="{sun_mid}" stroke-opacity="0.88" stroke-width="2" stroke-dasharray="36 12 4 12">
      <animateTransform attributeName="transform" type="rotate" from="360" to="0" dur="24s" repeatCount="indefinite"/>
    </circle>
    <g>
      <circle cx="74" cy="0" r="3.6" fill="{sun_core}" filter="url(#softGlow)"/>
      <circle cx="-94" cy="0" r="2.6" fill="#e0f7ff"/>
      <animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="12s" repeatCount="indefinite"/>
    </g>
    <line x1="-116" y1="0" x2="116" y2="0" stroke="#ffffff" stroke-opacity="0.22"/>
    <line x1="0" y1="-116" x2="0" y2="116" stroke="#ffffff" stroke-opacity="0.22"/>
    <circle r="46" fill="{sea_abyss}" fill-opacity="0.72" stroke="{sky_horizon}" stroke-opacity="0.70" stroke-width="1.4"/>
    <text y="-16" text-anchor="middle" font-size="8.5" letter-spacing="2.4" fill="#bae6fd">HORIZON</text>
    <text y="15" text-anchor="middle" font-size="35" font-weight="800" fill="#ffffff">AE</text>
    <text y="31" text-anchor="middle" font-size="7.5" letter-spacing="2" fill="{sun_mid}">SKY // SEA</text>
  </g>

  <!-- Top translucent HUD bar -->
  <rect width="1000" height="44" fill="{sea_abyss}" fill-opacity="0.30"/>
  <line x1="0" y1="44" x2="1000" y2="44" stroke="#e0f2fe" stroke-opacity="0.28"/>
  <text x="36" y="28" font-size="11.5" letter-spacing="2" fill="#e0f2fe">HORIZON://{esc(login.upper())}  <tspan fill="#bae6fd" fill-opacity="0.88">::  SKY &amp; SEA</tspan></text>
  <text x="844" y="28" text-anchor="end" font-size="11.5" letter-spacing="2" fill="#e0f2fe">CLEAR SKIES</text>
  <circle cx="860" cy="24" r="4" fill="{sun_mid}" filter="url(#softGlow)">
    <animate attributeName="opacity" values="1;0.25;1" dur="1.6s" repeatCount="indefinite"/>
  </circle>
  <text x="872" y="28" font-size="11.5" letter-spacing="2" font-weight="700" fill="{sun_core}">ONLINE</text>

  <!-- Hero typography -->
  <text x="58" y="92" font-size="13.5" letter-spacing="5" font-weight="700" fill="#e0f7ff">// CLEAR SKIES · OPEN SEA</text>

  <g font-size="86" font-weight="800" letter-spacing="2">
    <text x="61" y="178" fill="{sea_abyss}" fill-opacity="0.38">{esc(login)}</text>
    <text class="shimmer" x="58" y="174" fill="{sky_horizon}" fill-opacity="0.72" filter="url(#softGlow)">{esc(login)}</text>
    <text x="58" y="174" fill="#ffffff">{esc(login)}</text>
  </g>

  <text x="59" y="209" font-size="19.5" fill="{sea_abyss}" fill-opacity="0.35" xml:space="preserve">&gt; building tools, shipping quietly.</text>
  <text x="58" y="208" font-size="19.5" fill="#ffffff" xml:space="preserve">&gt; building tools, shipping quietly.</text>
  <rect x="476" y="191" width="10" height="20" fill="{sun_mid}">
    <animate attributeName="opacity" calcMode="discrete" dur="1.1s" repeatCount="indefinite"
      keyTimes="0;0.5" values="1;0"/>
  </rect>

  <rect x="58" y="220" width="420" height="24" rx="5" fill="{sea_abyss}" fill-opacity="0.32" stroke="#e0f2fe" stroke-opacity="0.28"/>
  <text x="268" y="236" text-anchor="middle" font-size="12" fill="#e0f2fe" letter-spacing="0.6">rust · typescript · python  ·  desktop &amp; automation</text>

  <!-- Bottom scrolling ticker -->
  <rect y="338" width="1000" height="32" fill="{sea_abyss}"/>
  <line x1="0" y1="338.5" x2="1000" y2="338.5" stroke="#38bdf8" stroke-opacity="0.88"/>
  <g font-size="11" letter-spacing="1.2" fill="#bae6fd">
    <animateTransform attributeName="transform" type="translate" from="0 0" to="-1100 0" dur="34s" repeatCount="indefinite"/>
    <text x="0" y="358" textLength="1100" lengthAdjust="spacing" xml:space="preserve">CLEAR SKIES  //  TURQUOISE SEAS  //  CRAFTING FAST DESKTOP &amp; AUTOMATION TOOLS  //  RUST · TYPESCRIPT · PYTHON  //  </text>
    <text x="1100" y="358" textLength="1100" lengthAdjust="spacing" xml:space="preserve">CLEAR SKIES  //  TURQUOISE SEAS  //  CRAFTING FAST DESKTOP &amp; AUTOMATION TOOLS  //  RUST · TYPESCRIPT · PYTHON  //  </text>
  </g>
</g>
<rect x=".75" y=".75" width="998.5" height="368.5" rx="10" fill="none" stroke="{border}" stroke-opacity="0.95" stroke-width="1.5"/>
<path d="M10 30V10h20M990 30V10H970" fill="none" stroke="{sun_core}" stroke-width="2" stroke-opacity="0.88"/>
</svg>'''


def _typing_clip(clip_id: str, y: int, target_w: int, t_start: float, t_end: float, dur: float = 18.0, steps: int = 24) -> str:
    kt = ["0.0"]
    vals = ["0"]
    for s in range(steps + 1):
        frac = s / steps
        t = (t_start + (t_end - t_start) * frac) / dur
        w = int(round(target_w * frac))
        kt.append(f"{t:.4f}")
        vals.append(str(w))
    kt.append("0.985")
    vals.append(str(target_w))
    kt.append("1.0")
    vals.append("0")
    return (
        f'<clipPath id="{clip_id}"><rect x="44" y="{y}" width="0" height="26">'
        f'<animate attributeName="width" calcMode="discrete" dur="{dur:.1f}s" repeatCount="indefinite" '
        f'keyTimes="{";".join(kt)}" values="{";".join(vals)}"/></rect></clipPath>'
    )


def render_terminal_svg(stats: dict[str, Any], theme: dict[str, str]) -> str:
    tbg = theme["term_bg"]
    tbg_alt = theme["term_bg_alt"]
    tbar = theme["term_bar"]
    tpanel = theme["term_panel"]
    ttext = theme["term_text"]
    thi = theme["term_hi"]
    tmuted = theme["term_muted"]
    tacc = theme["term_accent"]
    tacc2 = theme["term_accent2"]
    sun_mid = theme["sun_mid"]
    border = theme["border"]

    top_langs = stats.get("languages") or []
    short_core = [SHORT_LANG_NAMES.get(l["name"], l["name"]) for l in top_langs[:3]]
    core_str = truncate(" · ".join(short_core) if short_core else "Rust · TS · Py", 20)

    # Subtle decorative wave silhouette inside bottom of terminal body
    deco_wave_a = wave_path(386, 6.0, 3, 408, width=1000, period=1000, phase=0.5, closed=True)
    deco_wave_b = wave_path(395, 4.5, 4, 408, width=1000, period=1000, phase=2.2, closed=True)

    clips = "\n  ".join([
        _typing_clip("tl2", 138, 560, 1.4, 2.2),
        _typing_clip("tl3", 170, 560, 2.4, 3.3),
        _typing_clip("tl4", 202, 560, 3.6, 4.3),
        _typing_clip("tl5", 234, 560, 4.5, 5.4),
        _typing_clip("tl6", 266, 560, 5.6, 6.4),
        _typing_clip("tl7", 298, 560, 6.6, 7.4),
        _typing_clip("tl8", 330, 560, 7.6, 8.6),
        _typing_clip("tl9", 362, 560, 8.9, 9.2),
    ])

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 442" width="1000" height="442" role="img" aria-label="terminal - {esc(stats['login'])}, building fast desktop and automation apps">
<defs>
  <linearGradient id="termBg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{tbg}"/>
    <stop offset="1" stop-color="{tbg_alt}"/>
  </linearGradient>
  <clipPath id="termBodyClip"><rect x="1" y="44" width="998" height="362"/></clipPath>
  {clips}
</defs>
<style>text{{font-family:{FONT_STACK}}}</style>

<rect x=".75" y=".75" width="998.5" height="440.5" rx="10" fill="url(#termBg)" stroke="{border}" stroke-opacity="0.92" stroke-width="1.5"/>
<path d="M.75 44V11.5Q.75 .75 11.5 .75H988.5Q999.25 .75 999.25 11.5V44Z" fill="{tbar}"/>
<line x1="1" y1="44" x2="999" y2="44" stroke="{border}" stroke-opacity="0.48"/>

<circle cx="28" cy="22" r="5.8" fill="{tacc}"/>
<circle cx="49" cy="22" r="5.8" fill="{tacc2}"/>
<circle cx="70" cy="22" r="5.8" fill="{sun_mid}"/>
<text x="500" y="27" text-anchor="middle" font-size="13" fill="{tmuted}" letter-spacing="1.2">{esc(stats['login'].lower())}@horizon: ~ [sky-sea]</text>
<text x="974" y="27" text-anchor="end" font-size="11" fill="{tacc2}" fill-opacity="0.9">zsh</text>

<!-- Subtle ocean wave silhouette at bottom of terminal body -->
<g clip-path="url(#termBodyClip)">
  <path d="{deco_wave_a}" fill="{border}" fill-opacity="0.09"/>
  <path d="{deco_wave_b}" fill="{tacc2}" fill-opacity="0.07"/>
</g>

<!-- Left typing session (lines 0-1 visible on frame 0) -->
<text x="44" y="92" font-size="16" xml:space="preserve"><tspan fill="{tacc}">$ </tspan><tspan fill="{thi}">whoami</tspan></text>
<text x="44" y="124" font-size="16" xml:space="preserve"><tspan fill="{tacc2}">{esc(stats['login'])} // building fast desktop &amp; automation apps.</tspan></text>
<g clip-path="url(#tl2)"><text x="44" y="156" font-size="16" xml:space="preserve"><tspan fill="{tacc}">$ </tspan><tspan fill="{thi}">cat focus.txt</tspan></text></g>
<g clip-path="url(#tl3)"><text x="44" y="188" font-size="16" xml:space="preserve"><tspan fill="{tmuted}">stack .............. </tspan><tspan fill="{thi}" font-weight="700">Rust · TypeScript · Python</tspan></text></g>
<g clip-path="url(#tl4)"><text x="44" y="220" font-size="16" xml:space="preserve"><tspan fill="{tacc}">$ </tspan><tspan fill="{thi}">./horizon --sync</tspan></text></g>
<g clip-path="url(#tl5)"><text x="44" y="252" font-size="16" xml:space="preserve"><tspan fill="{tmuted}">&gt; sky &amp; sea link .............. </tspan><tspan fill="{tacc2}" font-weight="700">[ OK ]</tspan></text></g>
<g clip-path="url(#tl6)"><text x="44" y="284" font-size="16" xml:space="preserve"><tspan fill="{tmuted}">&gt; identity .................... </tspan><tspan fill="{ttext}">verified</tspan></text></g>
<g clip-path="url(#tl7)"><text x="44" y="316" font-size="16" xml:space="preserve"><tspan fill="{tmuted}">&gt; telemetry sync .............. </tspan><tspan fill="{ttext}">auto (12h)</tspan></text></g>
<g clip-path="url(#tl8)"><text x="44" y="348" font-size="16" xml:space="preserve"><tspan fill="{thi}">clear skies. calm seas. clean code.</tspan></text></g>
<g clip-path="url(#tl9)"><text x="44" y="380" font-size="16" xml:space="preserve"><tspan fill="{tacc}">$ </tspan></text></g>
<rect x="66" y="364" width="10" height="19" fill="{tacc}" opacity="0">
  <animate attributeName="opacity" calcMode="discrete" dur="18s" repeatCount="indefinite"
    keyTimes="0;0.52;0.55;0.58;0.61;0.64;0.67;0.70;0.73;0.76;0.79;0.82;0.85;0.88;0.91;0.94;0.97"
    values="0;1;0;1;0;1;0;1;0;1;0;1;0;1;0;1;0"/>
</rect>

<!-- Right Horizon Neofetch panel -->
<g transform="translate(648 76)">
  <rect width="316" height="308" rx="8" fill="{tpanel}" fill-opacity="0.72" stroke="{tacc}" stroke-opacity="0.45"/>
  <text x="16" y="26" font-size="11" letter-spacing="2" fill="{tacc2}">// HORIZON NEOFETCH</text>
  <line x1="16" y1="36" x2="300" y2="36" stroke="{tmuted}" stroke-opacity="0.28"/>
  <g font-size="12.5" font-weight="700" xml:space="preserve">
    <text x="158" y="66" text-anchor="middle" fill="{sun_mid}">   \\  |  /   </text>
    <text x="158" y="82" text-anchor="middle" fill="{sun_mid}"> -- .---. -- </text>
    <text x="158" y="98" text-anchor="middle" fill="#fffef0">   ( ~~~ )   </text>
    <text x="158" y="114" text-anchor="middle" fill="{tacc}">~^~^~^~^~^~^~</text>
    <text x="158" y="130" text-anchor="middle" fill="{tacc2}"> ^~^~^~^~^~^ </text>
    <text x="158" y="146" text-anchor="middle" fill="{border}">~^~^~^~^~^~^~</text>
  </g>
  <line x1="16" y1="164" x2="300" y2="164" stroke="{tmuted}" stroke-opacity="0.25"/>
  <g font-size="12">
    <text x="20" y="191" fill="{tmuted}">os</text>
    <text x="112" y="191" fill="{thi}" font-weight="700">horizon-os</text>
    <text x="20" y="215" fill="{tmuted}">host</text>
    <text x="112" y="215" fill="{thi}" font-weight="700">{esc(stats['login'])}</text>
    <text x="20" y="239" fill="{tmuted}">uptime</text>
    <text x="112" y="239" fill="{tacc2}" font-weight="700">since {esc(stats['created_year'])}</text>
    <text x="20" y="263" fill="{tmuted}">contribs</text>
    <text x="112" y="263" fill="{sun_mid}" font-weight="700">{stats['total_contribs']} (1y)</text>
    <text x="20" y="287" fill="{tmuted}">core</text>
    <text x="112" y="287" fill="{ttext}">{esc(core_str)}</text>
  </g>
</g>

<!-- Bottom TTY status bar -->
<line x1="1" y1="406" x2="999" y2="406" stroke="{border}" stroke-opacity="0.40"/>
<text x="24" y="428" font-size="10.5" letter-spacing="1.5" fill="{tmuted}">TTY0  //  HORIZON:0443  //  UTF-8</text>
<text x="976" y="428" text-anchor="end" font-size="10.5" letter-spacing="1.5" fill="{tacc2}">SKY: CLEAR · SEA: CALM</text>
</svg>'''


def render_divider_svg(theme: dict[str, str]) -> str:
    border = theme["border"]
    accent = theme["accent"]
    accent2 = theme["accent2"]
    sun_glow = theme["sun_glow"]
    sun_mid = theme["sun_mid"]
    muted = theme["muted"]

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 30" width="1000" height="30" role="img" aria-label="divider">
<defs>
  <linearGradient id="dg1" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0" stop-color="{border}" stop-opacity="0"/>
    <stop offset=".5" stop-color="{border}"/>
    <stop offset="1" stop-color="{border}" stop-opacity="0"/>
  </linearGradient>
  <linearGradient id="dg2" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0" stop-color="{accent2}" stop-opacity="0"/>
    <stop offset=".5" stop-color="{accent2}"/>
    <stop offset="1" stop-color="{accent2}" stop-opacity="0"/>
  </linearGradient>
  <clipPath id="dcl"><rect x="0" y="13" width="1000" height="4"/></clipPath>
</defs>
<line x1="0" y1="15" x2="446" y2="15" stroke="{muted}" stroke-opacity="0.40"/>
<line x1="554" y1="15" x2="1000" y2="15" stroke="{muted}" stroke-opacity="0.40"/>
<g stroke="{border}" stroke-opacity="0.48">
  <line x1="120" y1="12" x2="120" y2="18"/><line x1="280" y1="12" x2="280" y2="18"/>
  <line x1="720" y1="12" x2="720" y2="18"/><line x1="880" y1="12" x2="880" y2="18"/>
</g>
<g clip-path="url(#dcl)">
  <rect y="14" width="190" height="2" fill="url(#dg1)" x="-190">
    <animate attributeName="x" from="-190" to="1000" dur="4.6s" repeatCount="indefinite"/>
  </rect>
  <rect y="14" width="130" height="2" fill="url(#dg2)" x="1000">
    <animate attributeName="x" from="1000" to="-130" dur="6.2s" repeatCount="indefinite"/>
  </rect>
</g>
<path d="M460 15l11-7 11 7-11 7z" fill="none" stroke="{accent}" stroke-width="1.5"/>
<path d="M489 15l11-7 11 7-11 7z" fill="{sun_glow}" stroke="{sun_mid}" stroke-width="0.9">
  <animate attributeName="fill-opacity" values="1;0.45;1" dur="2.6s" repeatCount="indefinite"/>
</path>
<path d="M518 15l11-7 11 7-11 7z" fill="none" stroke="{accent}" stroke-width="1.5"/>
</svg>'''


def render_cards_svg(stats: dict[str, Any], theme: dict[str, str]) -> str:
    bg = theme["card_bg"]
    bg_alt = theme["card_bg_alt"]
    border = theme["border"]
    accent = theme["accent"]
    accent2 = theme["accent2"]
    accent_bright = theme["accent_bright"]
    text = theme["text"]
    text_hi = theme["text_hi"]
    muted = theme["muted"]

    ldefs, lwave = chamfer_wave_defs("idL", 488, 234, theme, 0.30, 0.18)
    rdefs, rwave = chamfer_wave_defs("idR", 488, 234, theme, 0.30, 0.18)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 242" width="1000" height="242" role="img" aria-label="Identity: {esc(stats['login'])}. Focus and stack: Rust, TypeScript, Python, Tauri, Axum, React, desktop and automation tools.">
<defs>
  <linearGradient id="cbg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{bg}"/>
    <stop offset="1" stop-color="{bg_alt}"/>
  </linearGradient>
  <filter id="cglow" x="-30%" y="-30%" width="160%" height="160%">
    <feGaussianBlur stdDeviation="2.2" result="b"/>
    <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
  </filter>
  {ldefs}
  {rdefs}
</defs>
<style>text{{font-family:{FONT_STACK}}}</style>

<!-- Left Card: Identity -->
<g transform="translate(0 0)">
  <polygon points="16,0 488,0 488,218 472,234 0,234 0,16" fill="url(#cbg)"/>
  {lwave}
  <polygon points="16,0 488,0 488,218 472,234 0,234 0,16" fill="none" stroke="{border}" stroke-width="1.5" stroke-opacity="0.88">
    <animate attributeName="stroke-opacity" values="0.60;0.98;0.60" dur="4.2s" repeatCount="indefinite"/>
  </polygon>
  <text x="28" y="40" font-size="14" letter-spacing="4" font-weight="700" fill="{accent}">// IDENTITY</text>
  <text x="460" y="40" text-anchor="end" font-size="10.5" letter-spacing="2" fill="{muted}">ID:{esc(stats['login'].upper())}</text>
  <line x1="28" y1="56" x2="460" y2="56" stroke="{border}" stroke-opacity="0.32"/>

  <text x="28" y="92" font-size="14.5" fill="{muted}">handle</text>
  <text x="166" y="92" font-size="14.5" font-weight="700" fill="{text_hi}">{esc(stats['login'])}</text>
  <text x="28" y="124" font-size="14.5" fill="{muted}">role</text>
  <text x="166" y="124" font-size="14.5" font-weight="700" fill="{text}">Software Developer</text>
  <text x="28" y="156" font-size="14.5" fill="{muted}">craft</text>
  <text x="166" y="156" font-size="14.5" font-weight="700" fill="{accent2}">Desktop &amp; Automation</text>
  <text x="28" y="188" font-size="14.5" fill="{muted}">vibe</text>
  <text x="166" y="188" font-size="14.5" font-weight="700" fill="{text}">calm seas · clear skies</text>
  <text x="28" y="216" font-size="12" fill="{muted}">since</text>
  <text x="166" y="216" font-size="12" font-weight="700" fill="{accent}">{esc(stats['created_year'])} · github</text>

  <path d="M448 222h24" stroke="{accent2}" stroke-width="2" stroke-opacity="0.75"/>
  <path d="M14 26V14h12" fill="none" stroke="{accent}" stroke-width="1.6" stroke-opacity="0.8"/>
</g>

<!-- Right Card: Focus & Stack -->
<g transform="translate(512 0)">
  <polygon points="16,0 488,0 488,218 472,234 0,234 0,16" fill="url(#cbg)"/>
  {rwave}
  <polygon points="16,0 488,0 488,218 472,234 0,234 0,16" fill="none" stroke="{border}" stroke-width="1.5" stroke-opacity="0.88">
    <animate attributeName="stroke-opacity" values="0.60;0.98;0.60" dur="4.2s" begin="1.2s" repeatCount="indefinite"/>
  </polygon>
  <text x="28" y="40" font-size="14" letter-spacing="4" font-weight="700" fill="{accent}">// FOCUS &amp; STACK</text>
  <text x="460" y="40" text-anchor="end" font-size="10.5" letter-spacing="2" fill="{muted}">STACK:CORE</text>
  <line x1="28" y1="56" x2="460" y2="56" stroke="{border}" stroke-opacity="0.32"/>

  <text x="28" y="92" font-size="14.5" fill="{muted}">status</text>
  <circle cx="172" cy="87" r="4.6" fill="{accent_bright}" filter="url(#cglow)">
    <animate attributeName="opacity" values="1;0.3;1" dur="1.6s" repeatCount="indefinite"/>
  </circle>
  <text x="186" y="92" font-size="14.5" font-weight="800" fill="{accent}">BUILDING</text>

  <text x="28" y="124" font-size="14.5" fill="{muted}">languages</text>
  <text x="166" y="124" font-size="13.5" font-weight="700" fill="{text_hi}">Rust · TypeScript · Python</text>

  <text x="28" y="156" font-size="14.5" fill="{muted}">tooling</text>
  <text x="166" y="156" font-size="14" font-weight="700" fill="{text}">Tauri · Axum · React</text>

  <text x="28" y="188" font-size="14.5" fill="{muted}">domain</text>
  <rect x="164" y="170" width="228" height="25" rx="5" fill="{accent_bright}" fill-opacity="0.14" stroke="{accent_bright}" stroke-opacity="0.65"/>
  <text x="278" y="187" text-anchor="middle" font-size="12" font-weight="800" letter-spacing="0.8" fill="{text_hi}">DESKTOP &amp; AUTOMATION</text>

  <text x="28" y="216" font-size="12" fill="{muted}">oss</text>
  <text x="166" y="216" font-size="12" font-weight="700" fill="{accent2}">open-source contributor</text>

  <path d="M448 222h24" stroke="{accent2}" stroke-width="2" stroke-opacity="0.75"/>
  <path d="M14 26V14h12" fill="none" stroke="{accent}" stroke-width="1.6" stroke-opacity="0.8"/>
</g>
</svg>'''


def render_languages_svg(stats: dict[str, Any], theme: dict[str, str]) -> str:
    bg = theme["card_bg"]
    bg_alt = theme["card_bg_alt"]
    track = theme["bar_track"]
    border = theme["border"]
    accent = theme["accent"]
    accent2 = theme["accent2"]
    accent_bright = theme["accent_bright"]
    text = theme["text"]
    text_hi = theme["text_hi"]
    muted = theme["muted"]

    wdefs, wlayer = chamfer_wave_defs("lng", 1000, 384, theme, 0.28, 0.16)

    langs = stats["languages"]
    top = langs[:8]
    others = langs[8:]
    total_lang_count = len(langs)

    rows_svg = []
    bar_x = 222
    bar_w = 294
    bar_h = 12
    for idx, lang in enumerate(top):
        y = 88 + idx * 30
        pct = lang["pct"]
        fill_w = max(6.0, (pct / max(top[0]["pct"], 1.0)) * bar_w) if top else 0
        col = lang["color"]
        name_txt = truncate(lang["name"], 15)
        pct_txt = f"{pct:4.1f}%"
        scan_dur = f"{3.4 + idx * 0.25:.2f}s"
        scan_begin = f"{idx * 0.18:.2f}s"
        rows_svg.append(
            f'<text x="28" y="{y}" font-size="12" fill="{muted}">[{idx + 1:02d}]</text>'
            f'<circle cx="70" cy="{y - 4}" r="4.5" fill="{col}"/>'
            f'<text x="84" y="{y}" font-size="14" font-weight="700" fill="{text_hi}">{esc(name_txt)}</text>'
            f'<rect x="{bar_x}" y="{y - 10}" width="{bar_w}" height="{bar_h}" rx="2" fill="{track}" clip-path="url(#seg)"/>'
            f'<rect x="{bar_x}" y="{y - 10}" width="{fill_w:.1f}" height="{bar_h}" rx="2" fill="{col}" clip-path="url(#seg)"/>'
            f'<rect x="{bar_x}" y="{y - 10}" width="{fill_w:.1f}" height="2.4" fill="#ffffff" fill-opacity="0.38" clip-path="url(#seg)"/>'
            f'<rect x="{bar_x}" y="{y - 10}" width="26" height="{bar_h}" fill="#ffffff" fill-opacity="0.36" clip-path="url(#bclip{idx})">'
            f'<animate attributeName="x" from="{bar_x - 30}" to="{bar_x + fill_w + 10:.1f}" dur="{scan_dur}" begin="{scan_begin}" repeatCount="indefinite"/>'
            f'</rect>'
            f'<text x="588" y="{y}" text-anchor="end" font-size="13" font-weight="700" fill="{text}">{esc(pct_txt)}</text>'
        )

    bar_clips = "".join(
        f'<clipPath id="bclip{idx}"><rect x="{bar_x}" y="{88 + idx * 30 - 10}" '
        f'width="{max(6.0, (lang["pct"] / max(top[0]["pct"], 1.0)) * bar_w):.1f}" height="{bar_h}"/></clipPath>'
        for idx, lang in enumerate(top)
    )

    if not top:
        rows_svg.append(
            f'<text x="28" y="180" font-size="13.5" fill="{muted}">No public language data detected yet. '
            f'Add GH_STATS_TOKEN for full private+public aggregation.</text>'
        )

    other_names = [l["name"].replace("Objective-C++", "Obj-C++") for l in others]
    if not other_names:
        other_str = "all detected languages shown above"
    elif len(other_names) <= 7:
        other_str = " · ".join(other_names)
    else:
        shown = other_names[:7]
        extra_n = len(other_names) - len(shown)
        other_str = " · ".join(shown) + f" · +{extra_n} more"

    cx, cy, r = 805, 162, 64
    circ = 2 * math.pi * r
    donut_slices = []
    dna_rects = []
    dna_x = 644
    dna_w = 322
    donut_items = list(langs[:6])
    rem_pct = max(0.0, 100.0 - sum(x["pct"] for x in donut_items))
    if rem_pct > 0.2:
        donut_items.append({"name": "Other", "pct": rem_pct, "color": muted})

    offset = 0.0
    cur_dna_x = float(dna_x)
    for i, item in enumerate(donut_items):
        seg_len = max(0.0, (item["pct"] / 100.0) * circ)
        dash_len = max(1.5, seg_len - 2.2) if seg_len > 2.8 else seg_len
        gap_len = circ - dash_len
        col = item["color"]
        donut_slices.append(
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{col}" stroke-width="18" '
            f'stroke-dasharray="{dash_len:.2f} {gap_len:.2f}" stroke-dashoffset="{-offset:.2f}" '
            f'transform="rotate(-90 {cx} {cy})"/>'
        )
        offset += seg_len

        sw = (item["pct"] / 100.0) * dna_w
        if i == len(donut_items) - 1:
            sw = (dna_x + dna_w) - cur_dna_x
        if sw > 0.5:
            dna_rects.append(
                f'<rect x="{cur_dna_x:.1f}" y="256" width="{max(0.5, sw - 1.5):.1f}" height="8" fill="{col}"/>'
            )
            cur_dna_x += sw

    seg_rects = "".join(
        f'<rect x="{bar_x + k * 14}" y="60" width="11.5" height="270"/>' for k in range(22)
    )

    center_num = str(total_lang_count)
    center_lbl = "LANGS" if total_lang_count != 1 else "LANG"

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 384" width="1000" height="384" role="img" aria-label="Programming languages used by {esc(stats['login'])}, automatically gathered from GitHub contributions">
<defs>
  <linearGradient id="lbg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{bg}"/>
    <stop offset="1" stop-color="{bg_alt}"/>
  </linearGradient>
  <clipPath id="seg">{seg_rects}</clipPath>
  {bar_clips}
  <clipPath id="dnaClip"><rect x="{dna_x}" y="256" width="{dna_w}" height="8" rx="3"/></clipPath>
  <filter id="lglow" x="-30%" y="-30%" width="160%" height="160%">
    <feGaussianBlur stdDeviation="2.2" result="b"/>
    <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
  </filter>
  {wdefs}
</defs>
<style>text{{font-family:{FONT_STACK}}}</style>

<polygon points="16,0 1000,0 1000,368 984,384 0,384 0,16" fill="url(#lbg)"/>
{wlayer}
<polygon points="16,0 1000,0 1000,368 984,384 0,384 0,16" fill="none" stroke="{border}" stroke-width="1.5" stroke-opacity="0.88">
  <animate attributeName="stroke-opacity" values="0.60;0.98;0.60" dur="4.6s" repeatCount="indefinite"/>
</polygon>

<text x="28" y="38" font-size="14" letter-spacing="4" font-weight="700" fill="{accent}">// LANGUAGE MATRIX</text>
<text x="588" y="38" text-anchor="end" font-size="11" letter-spacing="2" fill="{muted}">{esc(stats['weight_label'])}</text>
<circle cx="816" cy="34" r="3.8" fill="{accent_bright}" filter="url(#lglow)">
  <animate attributeName="opacity" values="1;0.3;1" dur="1.6s" repeatCount="indefinite"/>
</circle>
<text x="828" y="38" font-size="11" letter-spacing="2" font-weight="700" fill="{accent2}">AUTO-SYNC: 12H</text>
<line x1="28" y1="54" x2="972" y2="54" stroke="{border}" stroke-opacity="0.32"/>

{''.join(rows_svg)}

<line x1="28" y1="322" x2="588" y2="322" stroke="{border}" stroke-opacity="0.28"/>
<text x="28" y="352" font-size="11" letter-spacing="1" font-weight="700" fill="{accent2}">+ ALSO:</text>
<text x="88" y="352" font-size="11.5" fill="{muted}">{esc(other_str)}</text>

<line x1="616" y1="70" x2="616" y2="360" stroke="{border}" stroke-opacity="0.32" stroke-dasharray="3 5"/>

<text x="805" y="80" text-anchor="middle" font-size="11" letter-spacing="3" font-weight="700" fill="{muted}">DISTRIBUTION</text>
<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{track}" stroke-width="18"/>
{''.join(donut_slices)}
<circle cx="{cx}" cy="{cy}" r="48" fill="none" stroke="{accent_bright}" stroke-opacity="0.58" stroke-dasharray="3 6">
  <animateTransform attributeName="transform" type="rotate" from="0 {cx} {cy}" to="360 {cx} {cy}" dur="42s" repeatCount="indefinite"/>
</circle>
<text x="{cx}" y="{cy + 7}" text-anchor="middle" font-size="30" font-weight="800" fill="{text_hi}">{esc(center_num)}</text>
<text x="{cx}" y="{cy + 24}" text-anchor="middle" font-size="10" letter-spacing="3" font-weight="700" fill="{accent2}">{center_lbl}</text>

<g clip-path="url(#dnaClip)">
  <rect x="{dna_x}" y="256" width="{dna_w}" height="8" fill="{track}"/>
  {''.join(dna_rects)}
</g>

<text x="644" y="294" font-size="12" fill="{muted}">SCOPE</text>
<text x="966" y="294" text-anchor="end" font-size="12" font-weight="700" fill="{text_hi}">{esc(stats['mode_label'])}</text>
<text x="644" y="320" font-size="12" fill="{muted}">SCANNED</text>
<text x="966" y="320" text-anchor="end" font-size="12" font-weight="700" fill="{accent2}">{stats['repos_scanned']} repos</text>
<text x="644" y="346" font-size="12" fill="{muted}">LAST SYNC</text>
<text x="966" y="346" text-anchor="end" font-size="12" font-weight="700" fill="{text}">{esc(stats['updated_at'])} UTC</text>

<path d="M960 372h24" stroke="{accent2}" stroke-width="2" stroke-opacity="0.75"/>
<path d="M14 26V14h12" fill="none" stroke="{accent}" stroke-width="1.6" stroke-opacity="0.8"/>
</svg>'''


def render_telemetry_svg(stats: dict[str, Any], theme: dict[str, str]) -> str:
    bg = theme["card_bg"]
    bg_alt = theme["card_bg_alt"]
    tile_bg = theme["tile_bg"]
    track = theme["bar_track"]
    border = theme["border"]
    border_soft = theme["border_soft"]
    accent = theme["accent"]
    accent2 = theme["accent2"]
    accent_bright = theme["accent_bright"]
    sun_glow = theme["sun_glow"]
    text = theme["text"]
    text_hi = theme["text_hi"]
    muted = theme["muted"]

    wdefs, wlayer = chamfer_wave_defs("tel", 1000, 280, theme, 0.28, 0.16)

    cards = [
        (28, 72, "TOTAL (1Y)", str(stats["total_contribs"]), f"{stats['active_days']} active days", accent),
        (192, 72, "CUR STREAK", f"{stats['current_streak']}d", "live window", accent2),
        (28, 154, "MAX STREAK", f"{stats['longest_streak']}d", "best run (1y)", text_hi),
        (192, 154, "PEAK DAY", str(stats["peak_day_count"]), stats["peak_day_date"], "#d97706"),
    ]
    cards_svg = []
    for x, y, lbl, val, sub, val_col in cards:
        cards_svg.append(
            f'<rect x="{x}" y="{y}" width="152" height="70" rx="6" fill="{tile_bg}" fill-opacity="0.80" stroke="{border_soft}" stroke-opacity="0.88"/>'
            f'<text x="{x + 14}" y="{y + 21}" font-size="10.5" letter-spacing="1.5" font-weight="700" fill="{muted}">{esc(lbl)}</text>'
            f'<text x="{x + 14}" y="{y + 49}" font-size="25" font-weight="800" fill="{val_col}">{esc(val)}</text>'
            f'<text x="{x + 14}" y="{y + 62}" font-size="9.5" fill="{muted}">{esc(sub)}</text>'
        )

    breakdown = (
        f"COMMITS {stats['public_commits']}  ·  PRs {stats['prs']}  ·  "
        f"ISSUES {stats['issues']}"
    )
    if stats["private_contribs"] > 0:
        breakdown += f"  ·  PRIV {stats['private_contribs']}"

    wd_names = ["S", "M", "T", "W", "T", "F", "S"]
    wd_full = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]
    wd_vals = stats["weekday_totals"]
    wd_max = max(wd_vals) if any(wd_vals) else 1
    peak_idx = wd_vals.index(wd_max) if any(wd_vals) else 0
    bars_svg = []
    bar_bottom = 224
    bar_max_h = 108
    for i, val in enumerate(wd_vals):
        bx = 392 + i * 38
        bh = max(4.0, (val / wd_max) * bar_max_h) if val > 0 else 4.0
        by = bar_bottom - bh
        is_peak = i == peak_idx and val > 0
        col = "#0284c7" if is_peak else "#38bdf8"
        op = "1.0" if is_peak else "0.72"
        bars_svg.append(
            f'<rect x="{bx}" y="{bar_bottom - bar_max_h}" width="22" height="{bar_max_h}" rx="3" fill="{track}" fill-opacity="0.72"/>'
            f'<rect x="{bx}" y="{by:.1f}" width="22" height="{bh:.1f}" rx="3" fill="{col}" fill-opacity="{op}">'
            + (
                f'<animate attributeName="fill-opacity" values="0.78;1.0;0.78" dur="2.4s" repeatCount="indefinite"/>'
                if is_peak
                else ""
            )
            + f'</rect>'
            f'<text x="{bx + 11}" y="{by - 6:.1f}" text-anchor="middle" font-size="9.5" font-weight="{"700" if is_peak else "400"}" fill="{accent if is_peak else muted}">{val if val > 0 else ""}</text>'
            f'<text x="{bx + 11}" y="242" text-anchor="middle" font-size="11" font-weight="{"700" if is_peak else "400"}" fill="{accent if is_peak else muted}">{wd_names[i]}</text>'
        )

    weekly = stats["weekly_totals"][-52:] or [0] * 52
    wk_max = max(weekly) if any(weekly) else 1
    wx0, wx1 = 696.0, 970.0
    wy_top, wy_bot = 108.0, 224.0
    step_x = (wx1 - wx0) / max(1, len(weekly) - 1)
    pts = []
    peak_pt = (wx0, wy_bot)
    peak_wk = -1
    for i, v in enumerate(weekly):
        px = wx0 + i * step_x
        py = wy_bot - (v / wk_max) * (wy_bot - wy_top)
        pts.append((px, py))
        if v >= peak_wk:
            peak_wk = v
            peak_pt = (px, py)
    line_d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area_d = f"M{wx0:.1f},{wy_bot:.1f} L" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + f" L{wx1:.1f},{wy_bot:.1f} Z"

    guides = []
    for gfrac in (0.25, 0.5, 0.75, 1.0):
        gy = wy_bot - gfrac * (wy_bot - wy_top)
        guides.append(f'<line x1="{wx0:.0f}" y1="{gy:.1f}" x2="{wx1:.0f}" y2="{gy:.1f}" stroke="{border}" stroke-opacity="0.22" stroke-dasharray="2 4"/>')

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 280" width="1000" height="280" role="img" aria-label="Contribution telemetry: {stats['total_contribs']} contributions in the past year, longest streak {stats['longest_streak']} days">
<defs>
  <linearGradient id="tbg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{bg}"/>
    <stop offset="1" stop-color="{bg_alt}"/>
  </linearGradient>
  <linearGradient id="waveFill" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="{accent_bright}" stop-opacity="0.38"/>
    <stop offset="1" stop-color="#38bdf8" stop-opacity="0.04"/>
  </linearGradient>
  <filter id="tglow" x="-30%" y="-30%" width="160%" height="160%">
    <feGaussianBlur stdDeviation="2.2" result="b"/>
    <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
  </filter>
  {wdefs}
</defs>
<style>text{{font-family:{FONT_STACK}}}</style>

<polygon points="16,0 1000,0 1000,264 984,280 0,280 0,16" fill="url(#tbg)"/>
{wlayer}
<polygon points="16,0 1000,0 1000,264 984,280 0,280 0,16" fill="none" stroke="{border}" stroke-width="1.5" stroke-opacity="0.88">
  <animate attributeName="stroke-opacity" values="0.60;0.98;0.60" dur="4.8s" repeatCount="indefinite"/>
</polygon>

<text x="28" y="38" font-size="14" letter-spacing="4" font-weight="700" fill="{accent}">// SIGNAL TELEMETRY</text>
<text x="860" y="38" text-anchor="end" font-size="11" letter-spacing="2" fill="{muted}">WINDOW: 365D</text>
<circle cx="892" cy="34" r="3.8" fill="{accent_bright}" filter="url(#tglow)">
  <animate attributeName="opacity" values="1;0.3;1" dur="1.5s" repeatCount="indefinite"/>
</circle>
<text x="904" y="38" font-size="11" letter-spacing="2" font-weight="700" fill="{accent2}">LIVE</text>
<line x1="28" y1="54" x2="972" y2="54" stroke="{border}" stroke-opacity="0.32"/>

{''.join(cards_svg)}
<text x="28" y="253" font-size="10.5" font-weight="700" fill="{text}" xml:space="preserve">{esc(breakdown)}</text>

<line x1="366" y1="70" x2="366" y2="254" stroke="{border}" stroke-opacity="0.32" stroke-dasharray="3 5"/>

<text x="392" y="84" font-size="11" letter-spacing="2" font-weight="700" fill="{muted}">CADENCE</text>
<text x="646" y="84" text-anchor="end" font-size="11" letter-spacing="1.5" font-weight="700" fill="{accent2}">PEAK: {wd_full[peak_idx]}</text>
{''.join(bars_svg)}

<line x1="674" y1="70" x2="674" y2="254" stroke="{border}" stroke-opacity="0.32" stroke-dasharray="3 5"/>

<text x="696" y="84" font-size="11" letter-spacing="2" font-weight="700" fill="{muted}">52W WAVEFORM</text>
<text x="970" y="84" text-anchor="end" font-size="11" letter-spacing="1.5" font-weight="700" fill="{accent2}">MAX: {peak_wk}/W</text>
{''.join(guides)}
<line x1="{wx0:.0f}" y1="{wy_bot:.1f}" x2="{wx1:.0f}" y2="{wy_bot:.1f}" stroke="{border}" stroke-opacity="0.40"/>
<path d="{area_d}" fill="url(#waveFill)"/>
<path d="{line_d}" fill="none" stroke="#0284c7" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>
<path d="{line_d}" pathLength="1000" fill="none" stroke="#ffffff" stroke-width="2.2" stroke-opacity="0.90" stroke-dasharray="70 1000" stroke-linecap="round">
  <animate attributeName="stroke-dashoffset" from="70" to="-1000" dur="4.2s" repeatCount="indefinite"/>
</path>
<circle cx="{peak_pt[0]:.1f}" cy="{peak_pt[1]:.1f}" r="4.5" fill="{sun_glow}" stroke="#ffffff" stroke-width="1.2" filter="url(#tglow)">
  <animate attributeName="r" values="3.8;6.2;3.8" dur="1.8s" repeatCount="indefinite"/>
</circle>
<text x="696" y="242" font-size="10" fill="{muted}">1Y AGO</text>
<text x="970" y="242" text-anchor="end" font-size="10" fill="{muted}">NOW</text>

<path d="M960 268h24" stroke="{accent2}" stroke-width="2" stroke-opacity="0.75"/>
<path d="M14 26V14h12" fill="none" stroke="{accent}" stroke-width="1.6" stroke-opacity="0.8"/>
</svg>'''


def render_about_svg(theme: dict[str, str]) -> str:
    bg = theme["card_bg"]
    bg_alt = theme["card_bg_alt"]
    border = theme["border"]
    accent = theme["accent"]
    accent2 = theme["accent2"]
    text = theme["text"]
    text_hi = theme["text_hi"]
    muted = theme["muted"]

    wdefs, wlayer = chamfer_wave_defs("abt", 1000, 222, theme, 0.28, 0.16)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 226" width="1000" height="226" role="img" aria-label="How I work: practical tools, lean self-contained software, careful review, and open-source exploration.">
<defs>
  <linearGradient id="abg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{bg}"/>
    <stop offset="1" stop-color="{bg_alt}"/>
  </linearGradient>
  {wdefs}
</defs>
<style>text{{font-family:{FONT_STACK}}}</style>

<polygon points="16,0 1000,0 1000,206 984,222 0,222 0,16" fill="url(#abg)"/>
{wlayer}
<polygon points="16,0 1000,0 1000,206 984,222 0,222 0,16" fill="none" stroke="{border}" stroke-width="1.5" stroke-opacity="0.88">
  <animate attributeName="stroke-opacity" values="0.60;0.98;0.60" dur="4.4s" repeatCount="indefinite"/>
</polygon>

<text x="28" y="40" font-size="14" letter-spacing="4" font-weight="700" fill="{accent}">// HOW I WORK</text>
<text x="972" y="40" text-anchor="end" font-size="10.5" letter-spacing="2" fill="{muted}">PROTOCOLS: 04</text>
<line x1="28" y1="56" x2="972" y2="56" stroke="{border}" stroke-opacity="0.32"/>

<text x="28" y="96" font-size="12" font-weight="700" fill="{muted}">01</text>
<text x="64" y="96" font-size="15" xml:space="preserve"><tspan fill="{accent}" font-weight="700">&gt; </tspan><tspan fill="{text}">I build </tspan><tspan fill="{text_hi}" font-weight="700">practical tools</tspan><tspan fill="{text}"> that turn repetitive workflows into fast, clean apps.</tspan></text>

<text x="28" y="128" font-size="12" font-weight="700" fill="{muted}">02</text>
<text x="64" y="128" font-size="15" xml:space="preserve"><tspan fill="{accent}" font-weight="700">&gt; </tspan><tspan fill="{text}">I prefer </tspan><tspan fill="{text_hi}" font-weight="700">lean, self-contained software</tspan><tspan fill="{text}"> — native speed, clear UI, zero bloat.</tspan></text>

<text x="28" y="160" font-size="12" font-weight="700" fill="{muted}">03</text>
<text x="64" y="160" font-size="15" xml:space="preserve"><tspan fill="{accent}" font-weight="700">&gt; </tspan><tspan fill="{text}">I </tspan><tspan fill="{text_hi}" font-weight="700">read, run and refine</tspan><tspan fill="{text}"> every detail before anything ships.</tspan></text>

<text x="28" y="192" font-size="12" font-weight="700" fill="{muted}">04</text>
<text x="64" y="192" font-size="15" xml:space="preserve"><tspan fill="{accent}" font-weight="700">&gt; </tspan><tspan fill="{text}">I enjoy </tspan><tspan fill="{text_hi}" font-weight="700">contributing to open source</tspan><tspan fill="{text}"> and exploring across systems &amp; web stacks.</tspan></text>

<path d="M960 210h24" stroke="{accent2}" stroke-width="2" stroke-opacity="0.75"/>
<path d="M14 26V14h12" fill="none" stroke="{accent}" stroke-width="1.6" stroke-opacity="0.8"/>
</svg>'''


def render_oss_svg(stats: dict[str, Any], theme: dict[str, str]) -> str:
    bg = theme["card_bg"]
    bg_alt = theme["card_bg_alt"]
    tile_bg = theme["tile_bg"]
    border = theme["border"]
    border_soft = theme["border_soft"]
    accent = theme["accent"]
    accent2 = theme["accent2"]
    text = theme["text"]
    text_hi = theme["text_hi"]
    muted = theme["muted"]

    wdefs, wlayer = chamfer_wave_defs("oss", 1000, 188, theme, 0.28, 0.16)

    items = stats.get("oss") or []
    card_w = 304
    gap = 16
    start_x = 28
    cards_svg = []
    for i, item in enumerate(items[:3]):
        x = start_x + i * (card_w + gap)
        y = 70
        lcol = item["lang_color"] or accent2
        tag_col = accent if item["tag"] == "CONTRIB" else accent2
        stars_str = f"★ {fmt_num(item['stars'])}" if item["stars"] > 0 else "PUBLIC"
        star_col = "#b45309" if item["stars"] > 0 else muted
        cards_svg.append(
            f'<g transform="translate({x} {y})">'
            f'<polygon points="10,0 {card_w},0 {card_w},86 {card_w - 10},96 0,96 0,10" '
            f'fill="{tile_bg}" fill-opacity="0.84" stroke="{border_soft}" stroke-opacity="0.95" stroke-width="1.2"/>'
            f'<text x="14" y="24" font-size="10" letter-spacing="2" font-weight="700" fill="{tag_col}">[{esc(item["tag"])}]</text>'
            f'<text x="{card_w - 14}" y="24" text-anchor="end" font-size="10.5" font-weight="700" fill="{star_col}">{esc(stars_str)}</text>'
            f'<text x="14" y="47" font-size="14" font-weight="800" fill="{text_hi}">{esc(truncate(item["name"], 26))}</text>'
            f'<text x="14" y="65" font-size="10" fill="{muted}">{esc(truncate(item["desc"], 43))}</text>'
            f'<circle cx="19" cy="81" r="3.8" fill="{lcol}"/>'
            f'<text x="29" y="85" font-size="10.5" font-weight="700" fill="{text}">{esc(item["lang"])}</text>'
            f'<text x="{card_w - 14}" y="85" text-anchor="end" font-size="10" fill="{muted}">{esc(truncate(item["meta"], 20))}</text>'
            f'</g>'
        )

    if not cards_svg:
        cards_svg.append(
            f'<text x="500" y="122" text-anchor="middle" font-size="13" fill="{muted}">'
            f'Public repositories and open-source contributions sync automatically.</text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 188" width="1000" height="188" role="img" aria-label="Featured public repositories and open-source contributions">
<defs>
  <linearGradient id="obg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{bg}"/>
    <stop offset="1" stop-color="{bg_alt}"/>
  </linearGradient>
  {wdefs}
</defs>
<style>text{{font-family:{FONT_STACK}}}</style>

<polygon points="16,0 1000,0 1000,172 984,188 0,188 0,16" fill="url(#obg)"/>
{wlayer}
<polygon points="16,0 1000,0 1000,172 984,188 0,188 0,16" fill="none" stroke="{border}" stroke-width="1.5" stroke-opacity="0.88">
  <animate attributeName="stroke-opacity" values="0.60;0.98;0.60" dur="5s" repeatCount="indefinite"/>
</polygon>

<text x="28" y="38" font-size="14" letter-spacing="4" font-weight="700" fill="{accent}">// OPEN-SOURCE SIGNAL</text>
<text x="972" y="38" text-anchor="end" font-size="11" letter-spacing="2" fill="{muted}">PUBLIC REPOS &amp; PRs ONLY</text>
<line x1="28" y1="54" x2="972" y2="54" stroke="{border}" stroke-opacity="0.32"/>

{''.join(cards_svg)}

<path d="M960 176h24" stroke="{accent2}" stroke-width="2" stroke-opacity="0.75"/>
<path d="M14 26V14h12" fill="none" stroke="{accent}" stroke-width="1.6" stroke-opacity="0.8"/>
</svg>'''


def render_footer_svg(theme: dict[str, str]) -> str:
    sky_mid = theme["sky_mid"]
    sky_horizon = theme["sky_horizon"]
    sky_mist = theme["sky_mist"]
    sun_core = theme["sun_core"]
    sun_mid = theme["sun_mid"]
    sea_far = theme["sea_far"]
    sea_mid = theme["sea_mid"]
    sea_near = theme["sea_near"]
    sea_deep = theme["sea_deep"]
    sea_abyss = theme["sea_abyss"]
    border = theme["border"]

    w1 = wave_path(74, 5.5, 3, 162, width=2000, period=1000, phase=0.2, closed=True)
    w2 = wave_path(90, 6.0, 2, 162, width=2000, period=1000, phase=1.8, closed=True)
    w2_line = wave_path(90, 6.0, 2, 162, width=2000, period=1000, phase=1.8, closed=False)
    w3 = wave_path(109, 5.0, 4, 162, width=2000, period=1000, phase=0.9, closed=True)
    crest_static = wave_path(92, 4.5, 3, 162, width=1000, period=1000, phase=1.1, closed=False)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 160" width="1000" height="160" role="img" aria-label="smooth seas - clear skies ahead">
<defs>
  <linearGradient id="fsky" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="{sky_mid}"/>
    <stop offset="0.58" stop-color="{sky_horizon}"/>
    <stop offset="1" stop-color="{sky_mist}"/>
  </linearGradient>
  <radialGradient id="fsun" cx="0.5" cy="0.5" r="0.5">
    <stop offset="0" stop-color="{sun_core}" stop-opacity="0.95"/>
    <stop offset="0.32" stop-color="{sun_mid}" stop-opacity="0.55"/>
    <stop offset="1" stop-color="{sun_mid}" stop-opacity="0"/>
  </radialGradient>
  <linearGradient id="fdeep" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="{sea_deep}" stop-opacity="0.90"/>
    <stop offset="1" stop-color="{sea_abyss}"/>
  </linearGradient>
  <filter id="fglow" x="-5%" y="-50%" width="110%" height="200%">
    <feGaussianBlur stdDeviation="2.6" result="b"/>
    <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
  </filter>
  <clipPath id="fframe"><rect width="1000" height="160" rx="10"/></clipPath>
</defs>
<style>text{{font-family:{FONT_STACK}}}</style>

<g clip-path="url(#fframe)">
  <!-- Daylight sky top -->
  <rect width="1000" height="86" fill="url(#fsky)"/>
  <circle cx="500" cy="68" r="120" fill="url(#fsun)"/>
  <circle cx="500" cy="68" r="24" fill="{sun_core}" fill-opacity="0.88"/>

  <!-- Soft wispy clouds -->
  <g fill="#ffffff" fill-opacity="0.62">
    <path d="M128 52h92c8 0 14-5 14-11 0-6-5-11-11-11-3-8-11-13-20-13-8 0-14 3-18 9-2-1-5-1-8-1-8 0-15 5-16 11-6 1-11 4-11 9 0 4 4 7 8 7z"/>
    <path d="M776 48h88c8 0 14-5 14-11 0-5-5-10-11-10-3-7-10-12-19-12-7 0-13 3-17 8-2-1-5-1-7-1-8 0-14 5-15 10-6 1-11 4-11 9 0 4 3 7 8 7z"/>
  </g>

  <!-- Animated turquoise ocean layers -->
  <g>
    <path d="{w1}" fill="{sea_mid}" fill-opacity="0.88"/>
    <animateTransform attributeName="transform" type="translate" from="0 0" to="-1000 0" dur="14s" repeatCount="indefinite"/>
  </g>
  <g>
    <path d="{w2}" fill="{sea_near}" fill-opacity="0.84"/>
    <path d="{w2_line}" fill="none" stroke="#ffffff" stroke-opacity="0.48" stroke-width="1.5"/>
    <animateTransform attributeName="transform" type="translate" from="0 0" to="-1000 0" dur="9.5s" repeatCount="indefinite"/>
  </g>
  <g>
    <path d="{w3}" fill="{sea_deep}" fill-opacity="0.90"/>
    <animateTransform attributeName="transform" type="translate" from="0 0" to="-1000 0" dur="12s" repeatCount="indefinite"/>
  </g>

  <!-- Luminous traveling shimmer across wave crest -->
  <path d="{crest_static}" pathLength="1000" fill="none" stroke="#ffffff" stroke-width="2.0" stroke-opacity="0.82" stroke-dasharray="180 1000" stroke-linecap="round" filter="url(#fglow)">
    <animate attributeName="stroke-dashoffset" from="180" to="-1000" dur="4.6s" repeatCount="indefinite"/>
  </path>

  <!-- Deep ocean base band for crisp footer text -->
  <rect y="114" width="1000" height="46" fill="url(#fdeep)"/>
  <line x1="0" y1="114" x2="1000" y2="114" stroke="{sea_far}" stroke-opacity="0.35"/>

  <text x="26" y="140" font-size="10" letter-spacing="2" fill="#bae6fd">ZONE: SKY // SEA</text>
  <text x="500" y="140" text-anchor="middle" font-size="12" letter-spacing="3.5" font-weight="700" fill="#ffffff">SMOOTH SEAS  //  CLEAR SKIES AHEAD</text>
  <text x="974" y="140" text-anchor="end" font-size="10" letter-spacing="2" font-weight="700" fill="{sun_mid}">TIDE: CALM</text>
</g>
<rect x=".75" y=".75" width="998.5" height="158.5" rx="10" fill="none" stroke="{border}" stroke-opacity="0.95" stroke-width="1.5"/>
<path d="M16 146h22M962 146h22" stroke="{sun_core}" stroke-opacity="0.55" stroke-width="1.2"/>
</svg>'''


def render_snake_svg(stats: dict[str, Any], theme: dict[str, str], dark: bool = False) -> str:
    """Render a Platane/snk-compatible connected contribution-eating snake SVG.

    Uses transparent background, exact Platane/snk viewBox and connected 4-segment
    body geometry, BFS pathfinding that eats active cells lowest-level first,
    CSS keyframes for cell disappearance, and the bottom eaten-contribution bar.
    """
    dots_key = "snake_dots_dark" if dark else "snake_dots"
    color_key = "snake_color_dark" if dark else "snake_color"
    dots_raw = theme.get(dots_key) or theme["snake_dots"]
    dots = [d.strip() for d in dots_raw.split(",")]
    while len(dots) < 5:
        dots.append(dots[-1])
    snake_col = theme.get(color_key) or theme["snake_color"]
    cell_border = "#ffffff0a" if dark else "#1b1f230a"

    weeks = (stats.get("calendar_weeks") or [])[-53:]
    if not weeks:
        weeks = [{"contributionDays": [{"contributionCount": 0, "weekday": r} for r in range(7)]} for _ in range(53)]
    num_cols = len(weeks)
    pitch = 16

    max_cnt = max(
        (int(d.get("contributionCount") or 0) for w in weeks for d in w.get("contributionDays") or []),
        default=0,
    )

    def level(c: int) -> int:
        if c <= 0 or max_cnt <= 0:
            return 0
        ratio = c / max_cnt
        if ratio <= 0.25:
            return 1
        if ratio <= 0.50:
            return 2
        if ratio <= 0.75:
            return 3
        return 4

    cell_levels: dict[tuple[int, int], int] = {}
    grid_order: list[tuple[int, int]] = []
    for col, w in enumerate(weeks):
        for d in w.get("contributionDays") or []:
            row = int(d.get("weekday") or 0)
            c = int(d.get("contributionCount") or 0)
            pos = (col, row)
            cell_levels[pos] = level(c)
            grid_order.append(pos)

    remaining: dict[tuple[int, int], int] = {p: lv for p, lv in cell_levels.items() if lv > 0}

    min_col, max_col = -1, max(num_cols, 5)
    min_row, max_row = -1, 7
    dirs = ((0, 1), (1, 0), (-1, 0), (0, -1))

    def bfs_path(
        start: tuple[int, int],
        targets: set[tuple[int, int]],
        blocked_first: set[tuple[int, int]],
        blocked_all: set[tuple[int, int]] | None = None,
    ) -> list[tuple[int, int]] | None:
        if start in targets:
            return []
        ba = blocked_all or set()
        q: deque[tuple[int, int]] = deque([start])
        parent: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
        while q:
            cur = q.popleft()
            cx, cy = cur
            is_start = cur == start
            for dx, dy in dirs:
                nx, ny = cx + dx, cy + dy
                if not (min_col <= nx <= max_col and min_row <= ny <= max_row):
                    continue
                nxt = (nx, ny)
                if nxt in parent or nxt in ba:
                    continue
                if is_start and nxt in blocked_first:
                    continue
                parent[nxt] = cur
                if nxt in targets:
                    path: list[tuple[int, int]] = []
                    node: tuple[int, int] | None = nxt
                    while node is not None and node != start:
                        path.append(node)
                        node = parent[node]
                    path.reverse()
                    return path
                q.append(nxt)
        return None

    def step_along(path: list[tuple[int, int]]) -> None:
        nonlocal snake
        for nxt in path:
            snake = [nxt, snake[0], snake[1], snake[2]]
            history.append(list(snake))
            if nxt in remaining:
                lv = remaining.pop(nxt)
                eaten_events.append((len(history) - 1, nxt, lv))

    # Start pose: 4 contiguous horizontal cells in the top staging lane (row -1)
    start_pose = [(0, -1), (1, -1), (2, -1), (3, -1)]
    snake = list(start_pose)
    history: list[list[tuple[int, int]]] = [list(snake)]
    eaten_events: list[tuple[int, tuple[int, int], int]] = []

    if remaining:
        while remaining:
            min_lv = min(remaining.values())
            pref_targets = {p for p, lv in remaining.items() if lv == min_lv}
            all_targets = set(remaining.keys())
            path = (
                bfs_path(snake[0], pref_targets, {snake[1], snake[2]})
                or bfs_path(snake[0], all_targets, {snake[1], snake[2]})
                or bfs_path(snake[0], all_targets, {snake[1]})
                or bfs_path(snake[0], all_targets, set())
            )
            if not path:
                break
            step_along(path)
    else:
        # Empty calendar fallback: brief scenic lap across the middle row
        lap_x = min(max(num_cols - 1, 8), 51)
        for goal in ((0, 3), (lap_x, 3), (lap_x, 1)):
            path = bfs_path(snake[0], {goal}, {snake[1], snake[2]}) or bfs_path(snake[0], {goal}, set())
            if path:
                step_along(path)

    # Seamless loop return to (4, -1) -> (3, -1) -> (2, -1) -> (1, -1) -> (0, -1)
    entry_lane = set(start_pose)
    ret_path = (
        bfs_path(snake[0], {(4, -1)}, {snake[1], snake[2]}, blocked_all=entry_lane)
        or bfs_path(snake[0], {(4, -1)}, {snake[1]}, blocked_all=entry_lane)
        or bfs_path(snake[0], {(4, -1)}, set(), blocked_all=entry_lane)
        or bfs_path(snake[0], {(4, -1)}, set())
    )
    if ret_path:
        step_along(ret_path)
    step_along([(3, -1), (2, -1), (1, -1), (0, -1)])

    num_steps = len(history) - 1
    if num_steps <= 0:
        num_steps = 1
    dur_ms = max(12000, num_steps * 100)

    css_parts: list[str] = [
        f":root{{--cb:{cell_border};--cs:{snake_col};--ce:{dots[0]};--c0:{dots[0]};--c1:{dots[1]};--c2:{dots[2]};--c3:{dots[3]};--c4:{dots[4]}}}",
        f".c{{shape-rendering:geometricPrecision;fill:var(--ce);stroke-width:1px;stroke:var(--cb);animation:none {dur_ms}ms linear infinite;width:12px;height:12px}}",
    ]

    # Eaten cell CSS rules & keyframes
    eaten_class_by_pos: dict[tuple[int, int], str] = {}
    for idx, (step_t, pos, lv) in enumerate(eaten_events):
        cname = f"c{idx}"
        eaten_class_by_pos[pos] = cname
        p = (step_t / num_steps) * 100.0
        p2 = min(99.98, p + 0.02)
        css_parts.append(
            f"@keyframes {cname}{{0%,{p:.2f}%{{fill:var(--c{lv})}}{p2:.2f}%,100%{{fill:var(--ce)}}}}"
            f".c.{cname}{{fill:var(--c{lv});animation-name:{cname}}}"
        )

    # Bottom eaten-contribution progress bar (.u)
    css_parts.append(f".u{{transform-origin:0 0;transform:scale(0,1);animation:none {dur_ms}ms linear infinite}}")
    u_rects: list[str] = []
    if eaten_events:
        runs: list[tuple[int, list[int]]] = []
        for step_t, _pos, lv in eaten_events:
            if runs and runs[-1][0] == lv:
                runs[-1][1].append(step_t)
            else:
                runs.append((lv, [step_t]))
        total_bar_w = 848.0
        unit_w = total_bar_w / len(eaten_events)
        cur_x = 0.0
        for j, (lv, steps_list) in enumerate(runs):
            run_len = len(steps_list)
            raw_w = run_len * unit_w
            rect_w = raw_w + (0.6 if j < len(runs) - 1 else 0.0)
            frames: list[str] = []
            first_p = (steps_list[0] / num_steps) * 100.0
            frames.append(f"0%,{first_p:.2f}%{{transform:scale(0.000,1)}}")
            for m, st in enumerate(steps_list):
                p_next = min(99.98, (st / num_steps) * 100.0 + 0.02)
                scale = (m + 1) / run_len
                if m + 1 < run_len:
                    p_end = (steps_list[m + 1] / num_steps) * 100.0
                    if p_end <= p_next:
                        frames.append(f"{p_next:.2f}%{{transform:scale({scale:.3f},1)}}")
                    else:
                        frames.append(f"{p_next:.2f}%,{p_end:.2f}%{{transform:scale({scale:.3f},1)}}")
                else:
                    frames.append(f"{p_next:.2f}%,100%{{transform:scale(1.000,1)}}")
            css_parts.append(
                f"@keyframes u{j}{{{''.join(frames)}}}"
                f".u.u{j}{{fill:var(--c{lv});animation-name:u{j};transform-origin:{cur_x:.1f}px 0}}"
            )
            u_rects.append(f'<rect class="u u{j}" height="12" width="{rect_w:.1f}" x="{cur_x:.1f}" y="144"/>')
            cur_x += raw_w

    # Connected 4-segment snake CSS keyframes matching Platane/snk geometry
    css_parts.append(f".s{{shape-rendering:geometricPrecision;fill:var(--cs);animation:none linear {dur_ms}ms infinite}}")
    for k in range(4):
        pts = [history[t][k] for t in range(num_steps + 1)]
        x0, y0 = pts[0][0] * pitch, pts[0][1] * pitch
        frames_s: list[str] = [f"0%,100%{{transform:translate({x0}px,{y0}px)}}"]
        last_pct = "0.00"
        for t in range(1, num_steps):
            d1 = (pts[t][0] - pts[t - 1][0], pts[t][1] - pts[t - 1][1])
            d2 = (pts[t + 1][0] - pts[t][0], pts[t + 1][1] - pts[t][1])
            if d1 != d2:
                pct = f"{(t / num_steps) * 100.0:.2f}"
                if pct != last_pct and pct != "100.00":
                    tx, ty = pts[t][0] * pitch, pts[t][1] * pitch
                    frames_s.append(f"{pct}%{{transform:translate({tx}px,{ty}px)}}")
                    last_pct = pct
        css_parts.append(
            f"@keyframes s{k}{{{''.join(frames_s)}}}"
            f".s.s{k}{{transform:translate({x0}px,{y0}px);animation-name:s{k}}}"
        )

    cell_rects = []
    for pos in grid_order:
        col, row = pos
        x = col * pitch + 2
        y = row * pitch + 2
        cls = eaten_class_by_pos.get(pos)
        if cls:
            cell_rects.append(f'<rect class="c {cls}" x="{x}" y="{y}" rx="2" ry="2"/>')
        else:
            cell_rects.append(f'<rect class="c" x="{x}" y="{y}" rx="2" ry="2"/>')

    # Render tail-to-head so the larger head sits cleanly on top during tight turns
    snake_rects = (
        '<rect class="s s3" x="3.0" y="3.0" width="9.9" height="9.9" rx="3.3" ry="3.3"/>'
        '<rect class="s s2" x="2.6" y="2.6" width="10.8" height="10.8" rx="3.6" ry="3.6"/>'
        '<rect class="s s1" x="1.8" y="1.8" width="12.3" height="12.3" rx="4.1" ry="4.1"/>'
        '<rect class="s s0" x="0.8" y="0.8" width="14.4" height="14.4" rx="4.5" ry="4.5"/>'
    )

    return (
        f'<svg viewBox="-16 -32 880 192" width="880" height="192" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="contribution snake">'
        f'<desc>Generated in Platane/snk format from GitHub contributions</desc>'
        f'<style>{"".join(css_parts)}</style>'
        f'{"".join(cell_rects)}'
        f'{"".join(u_rects)}'
        f'{snake_rects}'
        f'</svg>'
    )


def write_svgs(
    base_dir: Path,
    stats: dict[str, Any],
    theme: dict[str, str],
    write_all: bool = False,
    init_snake: bool = False,
    keep_existing_langs: bool = False,
) -> None:
    assets_dir = base_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    if write_all:
        (assets_dir / "header.svg").write_text(render_header_svg(theme, stats["login"]), encoding="utf-8")
        (assets_dir / "divider.svg").write_text(render_divider_svg(theme), encoding="utf-8")
        (assets_dir / "cards.svg").write_text(render_cards_svg(stats, theme), encoding="utf-8")
        (assets_dir / "about.svg").write_text(render_about_svg(theme), encoding="utf-8")
        (assets_dir / "footer.svg").write_text(render_footer_svg(theme), encoding="utf-8")

    (assets_dir / "terminal.svg").write_text(render_terminal_svg(stats, theme), encoding="utf-8")
    if not keep_existing_langs:
        (assets_dir / "languages.svg").write_text(render_languages_svg(stats, theme), encoding="utf-8")
    (assets_dir / "telemetry.svg").write_text(render_telemetry_svg(stats, theme), encoding="utf-8")
    (assets_dir / "oss.svg").write_text(render_oss_svg(stats, theme), encoding="utf-8")
    if init_snake:
        (assets_dir / "snake.svg").write_text(render_snake_svg(stats, theme, dark=False), encoding="utf-8")
        (assets_dir / "snake-dark.svg").write_text(render_snake_svg(stats, theme, dark=True), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate sky & sea GitHub profile SVGs.")
    parser.add_argument("--all", action="store_true", help="Also regenerate static/themed SVGs.")
    parser.add_argument("--init-snake", action="store_true", help="Generate animated snake.svg and snake-dark.svg from real contribution calendar.")
    args = parser.parse_args()

    root = Path(os.environ.get("PROFILE_ROOT", Path(__file__).resolve().parent.parent))
    theme_path = root / "theme.json"
    if not theme_path.exists():
        print(f"ERROR: theme.json not found at {theme_path}", file=sys.stderr)
        return 1
    theme = json.loads(theme_path.read_text(encoding="utf-8"))

    login = os.environ.get("GITHUB_USERNAME") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "AeNzs"
    stats_token = os.environ.get("GH_STATS_TOKEN", "").strip()
    github_token = os.environ.get("GITHUB_TOKEN", "").strip()
    token = stats_token or github_token
    include_private = bool(stats_token)
    mode = os.environ.get("LANG_MODE", "commit-weighted").strip().lower()
    if mode not in {"commit-weighted", "bytes"}:
        mode = "commit-weighted"

    try:
        if token:
            raw = graphql_request(GRAPHQL_QUERY, {"login": login, "includeViewer": include_private}, token)
        else:
            raw = graphql_request_via_gh(GRAPHQL_QUERY, login)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(f"ERROR: GitHub API HTTP {e.code}: {body[:400]}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as e:
        print(f"ERROR: gh api graphql failed: {(e.stderr or '').strip()[:400]}", file=sys.stderr)
        return 1

    stats = compute_stats(raw, include_private=include_private, mode=mode)
    assets_dir = root / "assets"
    lang_svg_path = assets_dir / "languages.svg"
    existing_has_priv = (
        lang_svg_path.exists()
        and "PUB + PRIV" in lang_svg_path.read_text(encoding="utf-8", errors="ignore")
    )
    keep_existing_langs = (
        (not stats["languages"] and lang_svg_path.exists())
        or (not include_private and existing_has_priv)
    )
    if keep_existing_langs:
        reason = (
            "existing languages.svg includes private stats and GH_STATS_TOKEN is not set"
            if (not include_private and existing_has_priv)
            else "no public languages found"
        )
        print(f"INFO: Keeping existing assets/languages.svg ({reason}).")

    write_svgs(
        root,
        stats,
        theme,
        write_all=args.all,
        init_snake=args.init_snake,
        keep_existing_langs=keep_existing_langs,
    )

    print(
        f"Updated sky & sea profile SVGs for {stats['login']} "
        f"(mode={stats['mode_label']}, weight={stats['weight_label']}, "
        f"langs={len(stats['languages'])}, repos={stats['repos_scanned']}, "
        f"contribs={stats['total_contribs']}, all={args.all}, init_snake={args.init_snake})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
