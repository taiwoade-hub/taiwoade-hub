#!/usr/bin/env python3
"""Generate clean, matte-dark, zero-gradient GitHub telemetry SVGs.

Outputs:
  - <out_dir>/contribution-matrix.svg : 52-week obsidian contribution grid + weekly cadence chart
  - <out_dir>/github-telemetry.svg    : GitHub overview KPIs + repository language breakdown

Uses the GitHub GraphQL API via GITHUB_TOKEN (or `gh auth token` locally).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from html import escape
from pathlib import Path

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    name
    login
    followers { totalCount }
    publicRepos: repositories(ownerAffiliations: OWNER, privacy: PUBLIC) {
      totalCount
    }
    ownedRepos: repositories(
      first: 100
      ownerAffiliations: OWNER
      isFork: false
      privacy: PUBLIC
      orderBy: { field: UPDATED_AT, direction: DESC }
    ) {
      totalCount
      nodes {
        name
        stargazerCount
        languages(first: 10, orderBy: { field: SIZE, direction: DESC }) {
          edges {
            size
            node { name }
          }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            contributionLevel
          }
        }
      }
    }
  }
}
"""

MONTH_ABBR = [
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]

# Flat monochrome obsidian ramp — zero neon, zero gradients
LEVEL_STYLE = {
    "NONE": ("#161B22", "#21262D"),
    "FIRST_QUARTILE": ("#3F3F46", "#3F3F46"),
    "SECOND_QUARTILE": ("#71717A", "#71717A"),
    "THIRD_QUARTILE": ("#A1A1AA", "#A1A1AA"),
    "FOURTH_QUARTILE": ("#FAFAFA", "#FAFAFA"),
}

# Restrained flat neutral palette for language breakdown — zero neon
LANG_SHADES = [
    "#FAFAFA",
    "#B4B4BC",
    "#82828E",
    "#5A5A66",
    "#3F3F48",
    "#2A2A32",
]


def resolve_token() -> str:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    try:
        out = subprocess.check_output(["gh", "auth", "token"], text=True).strip()
        if out:
            return out
    except Exception:
        pass
    raise RuntimeError("Missing GITHUB_TOKEN environment variable (and `gh auth token` unavailable).")


def fetch_github_data(username: str, token: str) -> dict:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "taiwoade-hub-metrics-generator",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL error HTTP {exc.code}: {body}") from exc

    if "errors" in data:
        raise RuntimeError(f"GitHub GraphQL returned errors: {data['errors']}")
    return data["data"]["user"]


def compute_streaks(days: list[dict]) -> tuple[int, int, int]:
    """Return (current_streak, longest_streak, active_days)."""
    active_days = sum(1 for d in days if d["contributionCount"] > 0)
    longest = 0
    run = 0
    for d in days:
        if d["contributionCount"] > 0:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0

    # Current streak: allow today to be 0 if yesterday was active
    current = 0
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current += 1
        idx -= 1

    return current, longest, active_days


def format_number(n: int) -> str:
    return f"{n:,}"


def build_contribution_matrix_svg(user: dict) -> str:
    cal = user["contributionsCollection"]["contributionCalendar"]
    weeks = cal["weeks"][-53:]  # Keep at most 53 weeks for uniform width
    total_contributions = cal["totalContributions"]

    flat_days = [d for w in weeks for d in w["contributionDays"]]
    current_streak, longest_streak, active_days = compute_streaks(flat_days)

    width = 880
    height = 312
    grid_x = 58
    grid_y = 76
    cell = 11
    gap = 4
    stride = cell + gap  # 15px
    num_weeks = len(weeks)
    grid_w = num_weeks * stride - gap

    # Month labels across top of grid using week midpoint to avoid 1-day partial month artifacts
    month_labels: list[str] = []
    last_month = None
    last_label_col = -99
    for col, week in enumerate(weeks):
        days = week["contributionDays"]
        if not days:
            continue
        mid_date = days[len(days) // 2]["date"]
        month_num = int(mid_date.split("-")[1])
        if month_num != last_month:
            if col - last_label_col >= 3:
                x = grid_x + col * stride
                month_labels.append(
                    f'<text x="{x}" y="66" class="mono" font-size="9.5" fill="#71717A">{MONTH_ABBR[month_num]}</text>'
                )
                last_label_col = col
            last_month = month_num

    # Contribution squares + subtle architectural column wave on active cells
    cells_svg: list[str] = []
    week_totals: list[int] = []
    for col, week in enumerate(weeks):
        w_sum = 0
        delay_s = round(col * 0.13, 2)
        for row, day in enumerate(week["contributionDays"]):
            cnt = day["contributionCount"]
            w_sum += cnt
            level = day["contributionLevel"]
            fill, stroke = LEVEL_STYLE.get(level, ("#161B22", "#21262D"))
            x = grid_x + col * stride
            y = grid_y + row * stride
            if cnt > 0:
                cells_svg.append(
                    f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" '
                    f'fill="{fill}" class="active-cell" style="animation-delay:{delay_s}s">'
                    f"<title>{escape(day['date'])}: {cnt} contributions</title></rect>"
                )
            else:
                cells_svg.append(
                    f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" '
                    f'fill="{fill}" stroke="{stroke}" stroke-width="0.75">'
                    f"<title>{escape(day['date'])}: 0 contributions</title></rect>"
                )
        week_totals.append(w_sum)

    # Weekly cadence flat bar chart directly aligned under matrix columns
    max_week = max(week_totals) if week_totals else 1
    max_week_safe = max(max_week, 1)
    bar_baseline = 274
    bar_max_h = 44
    bars_svg: list[str] = []
    for col, total in enumerate(week_totals):
        x = grid_x + col * stride
        if total == 0:
            bars_svg.append(
                f'<rect x="{x}" y="{bar_baseline - 2}" width="{cell}" height="2" rx="1" fill="#1F242D" />'
            )
        else:
            ratio = total / max_week_safe
            h = max(4, round(ratio * bar_max_h))
            y = bar_baseline - h
            if ratio >= 0.75:
                bar_fill = "#FAFAFA"
            elif ratio >= 0.45:
                bar_fill = "#A1A1AA"
            else:
                bar_fill = "#52525B"
            bars_svg.append(
                f'<rect x="{x}" y="{y}" width="{cell}" height="{h}" rx="1.5" fill="{bar_fill}">'
                f"<title>Week {col + 1}: {total} contributions</title></rect>"
            )

    updated_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    scan_end_x = grid_x + grid_w - 2

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="GitHub Contribution Activity for {escape(user['login'])}">
  <style>
    .mono {{ font-family: ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace; }}
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
    @keyframes pulseDot {{
      0%, 100% {{ opacity: 1; }}
      50% {{ opacity: 0.28; }}
    }}
    @keyframes cellSweep {{
      0%, 100% {{ opacity: 0.78; }}
      14% {{ opacity: 1; }}
      28% {{ opacity: 0.78; }}
    }}
    @keyframes scanLine {{
      0% {{ transform: translateX(0px); opacity: 0; }}
      6% {{ opacity: 0.22; }}
      94% {{ opacity: 0.22; }}
      100% {{ transform: translateX({scan_end_x - grid_x}px); opacity: 0; }}
    }}
    .live-dot {{ animation: pulseDot 3s ease-in-out infinite; }}
    .active-cell {{ animation: cellSweep 7.2s ease-in-out infinite; }}
    .scan-bar {{ animation: scanLine 7.2s linear infinite; }}
  </style>

  <!-- Flat matte obsidian panel (zero gradients, zero neon) -->
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="10" fill="#0D1117" stroke="#27272A" stroke-width="1" />

  <!-- Header row -->
  <circle cx="32" cy="27" r="3" fill="#FAFAFA" class="live-dot" />
  <text x="43" y="30.5" class="mono" font-size="10.5" font-weight="600" letter-spacing="1.2" fill="#FAFAFA">CONTRIBUTION MATRIX</text>
  <text x="206" y="30.5" class="mono" font-size="10" fill="#52525B">// 52 WEEKS</text>

  <text x="848" y="30.5" text-anchor="end" class="mono" font-size="10.5" fill="#A1A1AA">
    <tspan fill="#FAFAFA" font-weight="600">{format_number(total_contributions)}</tspan> contributions  ·  <tspan fill="#FAFAFA" font-weight="600">{active_days}</tspan> active days  ·  <tspan fill="#FAFAFA" font-weight="600">{current_streak}d</tspan> streak  ·  <tspan fill="#FAFAFA" font-weight="600">{longest_streak}d</tspan> best
  </text>

  <line x1="28" y1="45" x2="852" y2="45" stroke="#1F242D" stroke-width="1" />

  <!-- Month labels -->
  {"".join(month_labels)}

  <!-- Weekday labels -->
  <text x="28" y="{grid_y + 1 * stride + 9}" class="mono" font-size="9.5" fill="#52525B">Mon</text>
  <text x="28" y="{grid_y + 3 * stride + 9}" class="mono" font-size="9.5" fill="#52525B">Wed</text>
  <text x="28" y="{grid_y + 5 * stride + 9}" class="mono" font-size="9.5" fill="#52525B">Fri</text>

  <!-- 52-week contribution cells -->
  <g>
    {"".join(cells_svg)}
  </g>

  <!-- Subtle architectural scanline replacing cartoon snake -->
  <rect x="{grid_x}" y="{grid_y - 2}" width="2" height="{7 * stride}" rx="1" fill="#FAFAFA" class="scan-bar" />

  <!-- Section divider -->
  <line x1="28" y1="194" x2="852" y2="194" stroke="#1F242D" stroke-width="1" />

  <!-- Weekly commit cadence -->
  <text x="28" y="213" class="mono" font-size="9.5" font-weight="600" letter-spacing="1" fill="#71717A">WEEKLY CADENCE</text>
  <text x="848" y="213" text-anchor="end" class="mono" font-size="9.5" fill="#71717A">PEAK {max_week} / WK</text>

  <line x1="{grid_x}" y1="{bar_baseline + 1}" x2="{grid_x + grid_w}" y2="{bar_baseline + 1}" stroke="#1F242D" stroke-width="1" />
  <g>
    {"".join(bars_svg)}
  </g>

  <!-- Footer legend -->
  <text x="28" y="297" class="mono" font-size="9.5" fill="#52525B">SYNCED {updated_date} UTC · GITHUB GRAPHQL</text>

  <text x="746" y="297" text-anchor="end" class="mono" font-size="9.5" fill="#71717A">Less</text>
  <rect x="754" y="288.5" width="9" height="9" rx="1.5" fill="#161B22" stroke="#21262D" stroke-width="0.75" />
  <rect x="767" y="288.5" width="9" height="9" rx="1.5" fill="#3F3F46" />
  <rect x="780" y="288.5" width="9" height="9" rx="1.5" fill="#71717A" />
  <rect x="793" y="288.5" width="9" height="9" rx="1.5" fill="#A1A1AA" />
  <rect x="806" y="288.5" width="9" height="9" rx="1.5" fill="#FAFAFA" />
  <text x="822" y="297" class="mono" font-size="9.5" fill="#71717A">More</text>
</svg>
"""


def build_telemetry_svg(user: dict) -> str:
    cc = user["contributionsCollection"]
    cal = cc["contributionCalendar"]
    flat_days = [d for w in cal["weeks"] for d in w["contributionDays"]]
    _, longest_streak, _ = compute_streaks(flat_days)

    total_contributions = cal["totalContributions"]
    total_commits = cc["totalCommitContributions"] + cc["restrictedContributionsCount"]
    public_repos = user["publicRepos"]["totalCount"]
    followers = user["followers"]["totalCount"]
    total_stars = sum(r["stargazerCount"] for r in user["ownedRepos"]["nodes"])

    # Aggregate language bytes across owned non-fork public repositories
    lang_bytes: dict[str, int] = {}
    for repo in user["ownedRepos"]["nodes"]:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            lang_bytes[name] = lang_bytes.get(name, 0) + edge["size"]

    total_bytes = sum(lang_bytes.values()) or 1
    sorted_langs = sorted(lang_bytes.items(), key=lambda kv: -kv[1])

    top_langs = sorted_langs[:5]
    other_bytes = sum(size for _, size in sorted_langs[5:])
    if other_bytes > 0:
        top_langs.append(("Other", other_bytes))

    # Build flat segmented progress bar that always spans exact [bar_x, bar_x + bar_w]
    bar_x = 468
    bar_y = 60
    bar_w = 384.0
    bar_h = 10
    gap = 2.0
    usable_w = bar_w - gap * max(len(top_langs) - 1, 0)

    raw_widths = [max(3.0, usable_w * (size / total_bytes)) for _, size in top_langs]
    scale = usable_w / sum(raw_widths) if raw_widths else 1.0
    norm_widths = [w * scale for w in raw_widths]

    segments_svg: list[str] = []
    cursor_x = float(bar_x)
    for idx, ((lang_name, size), seg_w) in enumerate(zip(top_langs, norm_widths)):
        pct = size / total_bytes
        if idx == len(top_langs) - 1:
            seg_w = max(1.0, (bar_x + bar_w) - cursor_x)
        color = LANG_SHADES[idx % len(LANG_SHADES)]
        segments_svg.append(
            f'<rect x="{cursor_x:.1f}" y="{bar_y}" width="{seg_w:.1f}" height="{bar_h}" rx="1.5" fill="{color}">'
            f"<title>{escape(lang_name)}: {pct * 100:.1f}%</title></rect>"
        )
        cursor_x += seg_w + gap

    # 2-column × 3-row language breakdown legend
    legend_svg: list[str] = []
    for idx, (lang_name, size) in enumerate(top_langs[:6]):
        pct = (size / total_bytes) * 100
        col = idx % 2
        row = idx // 2
        lx = 468 + col * 200
        ly = 98 + row * 31
        color = LANG_SHADES[idx % len(LANG_SHADES)]
        legend_svg.append(
            f'<rect x="{lx}" y="{ly - 8}" width="8" height="8" rx="1.5" fill="{color}" />'
            f'<text x="{lx + 15}" y="{ly}" class="sans" font-size="12" font-weight="500" fill="#E4E4E7">{escape(lang_name)}</text>'
            f'<text x="{lx + 184}" y="{ly}" text-anchor="end" class="mono" font-size="11" fill="#71717A">{pct:.1f}%</text>'
        )

    width = 880
    height = 196

    kpis = [
        (format_number(total_contributions), "CONTRIBUTIONS (1Y)", 28, 82),
        (format_number(total_commits), "COMMITS (1Y)", 164, 82),
        (format_number(public_repos), "PUBLIC REPOS", 300, 82),
        (format_number(followers), "FOLLOWERS", 28, 152),
        (format_number(total_stars), "REPO STARS", 164, 152),
        (f"{longest_streak}d", "LONGEST STREAK", 300, 152),
    ]

    kpi_svg = "".join(
        f'<text x="{x}" y="{y}" class="sans" font-size="22" font-weight="700" fill="#FAFAFA">{val}</text>'
        f'<text x="{x}" y="{y + 18}" class="mono" font-size="9" letter-spacing="0.8" fill="#71717A">{label}</text>'
        for val, label, x, y in kpis
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="GitHub Overview and Language Distribution for {escape(user['login'])}">
  <style>
    .mono {{ font-family: ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace; }}
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
  </style>

  <!-- Flat matte obsidian container -->
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="10" fill="#0D1117" stroke="#27272A" stroke-width="1" />

  <!-- Vertical split divider -->
  <line x1="440" y1="20" x2="440" y2="{height - 20}" stroke="#1F242D" stroke-width="1" />

  <!-- Left panel: GitHub Overview -->
  <text x="28" y="30" class="mono" font-size="10.5" font-weight="600" letter-spacing="1.2" fill="#FAFAFA">GITHUB OVERVIEW</text>
  <text x="412" y="30" text-anchor="end" class="mono" font-size="9.5" fill="#52525B">@{escape(user['login']).upper()}</text>
  <line x1="28" y1="43" x2="412" y2="43" stroke="#1F242D" stroke-width="1" />

  {kpi_svg}

  <line x1="28" y1="117" x2="412" y2="117" stroke="#1F242D" stroke-width="1" />

  <!-- Right panel: Language Distribution -->
  <text x="468" y="30" class="mono" font-size="10.5" font-weight="600" letter-spacing="1.2" fill="#FAFAFA">LANGUAGE DISTRIBUTION</text>
  <text x="852" y="30" text-anchor="end" class="mono" font-size="9.5" fill="#52525B">OWNED REPOS</text>
  <line x1="468" y1="43" x2="852" y2="43" stroke="#1F242D" stroke-width="1" />

  <!-- Segmented flat bar -->
  <g>
    {"".join(segments_svg)}
  </g>

  <!-- Language breakdown legend -->
  <g>
    {"".join(legend_svg)}
  </g>
</svg>
"""


def main() -> int:
    username = os.environ.get("GITHUB_USERNAME", "taiwoade-hub")
    out_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "dist")
    out_dir.mkdir(parents=True, exist_ok=True)

    token = resolve_token()
    user = fetch_github_data(username, token)

    matrix_svg = build_contribution_matrix_svg(user)
    telemetry_svg = build_telemetry_svg(user)

    (out_dir / "contribution-matrix.svg").write_text(matrix_svg, encoding="utf-8")
    (out_dir / "github-telemetry.svg").write_text(telemetry_svg, encoding="utf-8")

    print(f"Generated SVGs in {out_dir.resolve()} for @{username}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
