#!/usr/bin/env python3
"""Refresh the profile, pixel cat and all project cards from public GitHub data.
Uses Python 3.10+, curl and gh. The scheduled workflow provides GH_TOKEN.
"""

import datetime as dt
import json
import os
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlencode

OWNER = "caigg188"
ROOT = Path(__file__).resolve().parents[1]


# Original card order breaks ties. The shop lives in LDStatusPro/ld-store.
PROJECTS = {
    "ldstatuspro": "LDStatusPro",
    "store": "LDStatusPro",
    "harbor": "batteryharbor",
    "signal": "signalloft",
    "pavilo": "Pavilo",
    "usage": "magpie-page-usage-plus",
    "book": "littleLBook",
    "vback": "vback",
}
MODES = ("AGENT", "SHIPPED", "ON FIRE", "CHILL", "NIGHT OWL", "STARSTRUCK", "CELEBRATE")
LOCAL = dt.timezone(dt.timedelta(hours=8))


def star_level(count):
    """Report milestones at 10, 25, 50, 100, 250, 500 and then every 500 stars."""
    if count >= 500:
        return count // 500 * 500
    return max(n for n in (0, 10, 25, 50, 100, 250) if n <= count)


def milestones(now, badges, total, previous):
    """Only public thresholds and the expiration of the current scene are stored."""
    ranked(badges)
    levels = {k: star_level(number(v)) for k, v in badges.items() if k != "store"}
    current = number(total) // 250 * 250
    # A missing project has no previous sample. Seed its baseline silently.
    past = previous.get("stars", {})
    peaks = {k: max(v, number(past.get(k, v))) for k, v in levels.items()}
    prev_total = number(previous.get("contributions", current))
    result = {"stars": peaks, "contributions": max(current, prev_total)}
    mode = None
    if any(lvl > past.get(k, lvl) for k, lvl in levels.items()):
        mode = "STARSTRUCK"
    elif current > prev_total:
        mode = "CELEBRATE"
    if mode:
        result["scene"] = {
            "mode": mode,
            "until": (now + dt.timedelta(hours=24)).isoformat(timespec="seconds"),
        }
    elif "scene" in previous:
        scene = previous["scene"]
        if scene["mode"] not in ("STARSTRUCK", "CELEBRATE"):
            raise ValueError("Invalid milestone")
        end = dt.datetime.fromisoformat(scene["until"])
        if now < end:
            result["scene"] = {"mode": scene["mode"], "until": end.isoformat(timespec="seconds")}
    return result


def night_push(now, events):
    """Only consider the owner's own public pushes, excluding the profile updater."""
    for event in events:
        if (
            event.get("type") != "PushEvent"
            or event.get("public") is not True
            or event.get("actor", {}).get("login", "").casefold() != OWNER.casefold()
            or not event.get("repo", {}).get("name")
            or event.get("repo", {}).get("name", "").casefold() == f"{OWNER}/{OWNER}".casefold()
        ):
            continue
        stamp = dt.datetime.fromisoformat(event["created_at"].replace("Z", "+00:00"))
        if (
            dt.timedelta(0) <= now - stamp < dt.timedelta(hours=6)
            and stamp.astimezone(LOCAL).hour < 6
        ):
            return True
    return False


def active_at_night(now):
    if now.astimezone(LOCAL).hour >= 12:
        return False
    try:
        return night_push(now, api(f"users/{OWNER}/events/public?per_page=100"))
    except (subprocess.SubprocessError, KeyError, AttributeError, TypeError, ValueError):
        print("Public event feed unavailable. Skipping night scene.")
        return False


def cat_mode(now, latest, current_run, scene=None, late=False):
    """Use real public activity. Milestone scenes take precedence for one day."""
    if now.tzinfo is None:
        raise ValueError("Expected timezone-aware clock")
    if scene:
        return scene["mode"]
    if latest is not None and dt.timedelta(0) <= now - latest < dt.timedelta(hours=48):
        return "SHIPPED"
    if late:
        return "NIGHT OWL"
    if current_run > 7:
        return "ON FIRE"
    if now.astimezone(LOCAL).weekday() >= 5:
        return "CHILL"
    return "AGENT"


def project_stars(repos):
    values = {repo["name"].casefold(): number(repo["stargazers_count"]) for repo in repos}
    if any(repo.casefold() not in values for repo in PROJECTS.values()):
        raise ValueError("Missing public project. Keeping previous cards.")
    return {key: values[repo.casefold()] for key, repo in PROJECTS.items()}


def ranked(badges):
    if set(badges) != set(PROJECTS):
        raise ValueError("Missing or extra star count")
    if badges["store"] != badges["ldstatuspro"]:
        raise ValueError("Shared repository counts must match")
    return sorted(PROJECTS, key=lambda key: -number(badges[key]))


def line_total():
    total = (ROOT / "tools/code-lines.txt").read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9]{1,3}(?:[.][0-9]{1,2})?[KMB]?", total):
        raise ValueError("Expected a compact line count")
    return total


def merged_prs():
    query = urlencode({"q": f"is:pr is:merged is:public author:{OWNER}", "per_page": 1})
    found = api("search/issues?" + query)
    if found.get("incomplete_results") is not False:
        raise ValueError("Incomplete pull request search")
    return number(found["total_count"])


def get(url):
    return subprocess.check_output(
        [
            "curl",
            "-q",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--proto",
            "=https",
            "--retry",
            "1",
            "--max-time",
            "25",
            "-H",
            "Accept-Language: en-US",
            "-A",
            "JackyCC-Profile/1.0",
            url,
        ]
    ).decode("utf-8")


def calendar(raw, today):
    """Use the 364 complete dates ending yesterday, with no partial week."""
    counts = {}
    for day, value in re.findall(
        r'<td\b[^>]*\bdata-date="([0-9-]+)"[^>]*>\s*</td>\s*<tool-tip\b[^>]*>\s*(No|[\d,]+) contributions? on ',
        raw,
    ):
        counts[dt.date.fromisoformat(day)] = 0 if value == "No" else int(value.replace(",", ""))
    return window(counts, today)


def window(counts, today):
    start = today - dt.timedelta(days=364)
    dates = [start + dt.timedelta(days=i) for i in range(364)]
    if any(day not in counts for day in dates):
        raise ValueError("Incomplete public calendar. Retaining the previous snapshot.")
    daily = [counts[d] for d in dates]
    by_weekday = [0] * 7
    run = longest = 0
    for day, value in zip(dates, daily):
        by_weekday[day.weekday()] += value
        run = run + 1 if value else 0
        longest = max(longest, run)
    # A weekday with an equal total is not a unique winner.
    peak = by_weekday.index(max(by_weekday)) if by_weekday.count(max(by_weekday)) == 1 else None
    return {
        "weeks": [sum(daily[i : i + 7]) for i in range(0, 364, 7)],
        "active": sum(v > 0 for v in daily),
        "streak": longest,
        "current_run": run,
        "weekday": peak,
        "end": dates[-1].isoformat(),
    }


def api(endpoint, paginate=False):
    args = ["gh", "api", "--hostname", "github.com", "--method", "GET"]
    if paginate:
        args.extend(["--paginate", "--slurp"])
    response = json.loads(
        subprocess.check_output([*args, endpoint], timeout=60, stderr=subprocess.DEVNULL)
    )
    if paginate:
        if not isinstance(response, list) or any(not isinstance(page, list) for page in response):
            raise ValueError("Invalid API page")
        return [row for page in response for row in page]
    return response


def number(value):
    if type(value) is not int or value < 0:
        raise ValueError("Missing or invalid count")
    return value


def public_metrics(now):
    account = api(f"users/{OWNER}")
    if account["login"].casefold() != OWNER.casefold():
        raise ValueError("Unexpected account")
    all_repos = api(f"users/{OWNER}/repos?type=owner&per_page=100&sort=full_name", True)
    public = [
        repo
        for repo in all_repos
        if not repo["private"] and repo["owner"]["login"].casefold() == OWNER.casefold()
    ]
    if (
        not public
        or len(public) != number(account["public_repos"])
        or len({r["id"] for r in public}) != len(public)
    ):
        raise ValueError("Unexpected public repository list")
    originals = [repo for repo in public if not repo["fork"]]
    stars = forks = releases = downloads = 0
    released_at = None
    latest_name = None
    for repo in originals:
        if not re.fullmatch("[A-Za-z0-9_.-]+", repo["name"]) or repo["name"] in (".", ".."):
            raise ValueError("Invalid repository name")
        stars += number(repo["stargazers_count"])
        forks += number(repo["forks_count"])
        rows = api(f"repos/{OWNER}/{repo['name']}/releases?per_page=100", True)
        if len(rows) != len({r["id"] for r in rows}):
            raise ValueError("Repeated releases")
        for release in rows:
            if release["draft"]:
                continue
            releases += 1
            if not release["prerelease"]:
                stamp = dt.datetime.fromisoformat(release["published_at"].replace("Z", "+00:00"))
                if stamp <= now and (released_at is None or stamp > released_at):
                    released_at = stamp
                    latest_name = repo["name"]
            # Explicit product files only. Excludes checksums and auto-generated source archives.
            for asset in release["assets"]:
                if asset["state"] == "uploaded" and asset["name"].lower().endswith(
                    (".user.js", ".zip", ".dmg")
                ):
                    downloads += number(asset["download_count"])
    if not originals:
        raise ValueError("No original public repositories")
    return {
        "stars": stars,
        "forks": forks,
        "releases": releases,
        "merged": merged_prs(),
        "badges": project_stars(originals),
        "release_at": released_at.isoformat() if released_at else None,
        "latest_project": latest_name,
        "downloads": downloads,
    }


def runner_calendar(today):
    """Use the workflow bot to request daily aggregate counts, never repository activity."""
    query = """query($login:String!, $from:DateTime!, $to:DateTime!) {
      user(login:$login) {
        contributionsCollection(from:$from, to:$to) {
          contributionCalendar { weeks { contributionDays {date contributionCount} } }
        }
      }
    }"""
    start = today - dt.timedelta(days=364)
    end = today - dt.timedelta(days=1)
    args = [
        "gh",
        "api",
        "--hostname",
        "github.com",
        "graphql",
        "-f",
        "query=" + query,
        "-f",
        "login=" + OWNER,
        "-f",
        f"from={start}T00:00:00Z",
        "-f",
        f"to={end}T23:59:59Z",
    ]
    response = json.loads(subprocess.check_output(args, timeout=40))
    if response.get("errors"):
        raise ValueError("Incomplete GraphQL response")
    weeks = response["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    counts = {
        dt.date.fromisoformat(d["date"]): number(d["contributionCount"])
        for w in weeks
        for d in w["contributionDays"]
    }
    return window(counts, today)


def choose_scene(now, grid, projects):
    previous = json.loads((ROOT / "tools/milestones.json").read_text(encoding="utf-8"))
    record = milestones(now, projects["badges"], sum(grid["weeks"]), previous)
    stamp = projects["release_at"]
    latest = dt.datetime.fromisoformat(stamp) if stamp else None
    mode = cat_mode(now, latest, grid["current_run"], record.get("scene"), active_at_night(now))
    return {**grid, **projects, "mode": mode, "milestones": record, "lines": line_total()}


def collect():
    now = dt.datetime.now(dt.timezone.utc)
    today = now.date()
    # Local gh credentials may read private projects. Keep the primary calendar anonymous.
    try:
        grid = calendar(get(f"https://github.com/users/{OWNER}/contributions"), today)
    except (subprocess.SubprocessError, ValueError):
        if (
            os.getenv("GITHUB_ACTIONS") != "true"
            or os.getenv("GITHUB_REPOSITORY", "").lower() != f"{OWNER}/{OWNER}".lower()
        ):
            raise
        print("Public calendar unavailable. Trying the built-in workflow token.")
        grid = runner_calendar(today)
    return choose_scene(now, grid, public_metrics(now))


SYMBOLS = {
    "Stars": (
        "#ffc477",
        '<path d="m12 2 3.17 6.48 7.2 1.06-5.16 5.06 1.21 7.1L12 18.36l-6.42 3.35 1.21-7.11-5.16-5.06 7.2-1.06Z"/>',
    ),
    "Forks": (
        "#76f2cd",
        '<circle cx="5" cy="5" r="3"/><circle cx="19" cy="5" r="3"/><circle cx="12" cy="19" r="3"/><path d="M5 8v1q0 3 3.5 3H12v4m7-8v1q0 3-3.5 3H12"/>',
    ),
    "Releases": (
        "#bbaeff",
        '<path d="M3 4q0-1 1-1h8l9 9q1 1 0 2l-7 7q-1 1-2 0l-9-9Z"/><circle cx="8.2" cy="8.2" r="1.22"/>',
    ),
    "Merged PRs": (
        "#85c7ff",
        '<circle cx="6" cy="5" r="3"/><circle cx="6" cy="19" r="3"/><circle cx="18" cy="17" r="3"/><path d="M6 8v8M6 8c0 5 4.5 9 9 9"/>',
    ),
    "Lines of code": (
        "#78e5d4",
        '<path d="m7 6-5.5 6L7 18m10-12 5.5 6-5.5 6m-3-15-4 18"/>',
    ),
}


def label(x, y, t, size, color="#f3fcf9", weight=500, anchor="start", extra=""):
    return f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" {extra}>{t}</text>'


def stats(v, mobile):
    weeks = v["weeks"]
    if len(weeks) != 52 or min(weeks) < 0:
        raise ValueError("Expected 52 weekly totals")
    top = 222 if mobile else 258
    width = 398 if mobile else 846
    height = 166 if mobile else 100
    s = [
        '<g font-family="system-ui,-apple-system,Segoe UI,Arial,sans-serif" style="font-variant-numeric:tabular-nums">',
        f'<rect x="0" y="{top}" width="{width}" height="{height}" fill="#08171d" opacity=".79"/>',
        f'<path d="M0 {top}h{width}" fill="none" stroke="#b3dad3" opacity=".19"/>',
    ]
    centers = (64, 191, 326) if mobile else (91, 235, 391)
    metrics = (
        ("Stars", f"{v['stars']:,}"),
        ("Merged PRs", f"{v['merged']:,}"),
        ("Lines of code", v["lines"]),
    )
    for center, (title, value) in zip(centers, metrics):
        color, icon = SYMBOLS[title]
        size = (20.8 if mobile else 23.8) if len(value) <= 5 else (16.5 if mobile else 19)
        scale = 0.76 if mobile else 0.88
        y = top + (33 if mobile else 45)
        advance = sum(0.29 if c in ",." else 0.88 if c == "M" else 0.62 for c in value) * size
        gap = 7.5
        x = center - (advance + scale * 24 + gap) / 2
        s.append(
            f'<g transform="translate({x:.2f} {y - 12 * scale - 0.365 * size:.2f}) scale({scale})" fill="none" '
            f'stroke="{color}" stroke-linecap="round" stroke-linejoin="round" stroke-width="2">{icon}</g>'
        )
        s.append(
            label(
                round(x + scale * 24 + gap, 2),
                y,
                value,
                size,
                weight=635,
                extra='letter-spacing="-.46"',
            )
        )
        s.append(label(center, y + 22, title, 13.7, "#afc7c9", 480, "middle"))
    if mobile:
        x, w, baseline = 24, 350, top + 147
        s.append(f'<path d="M24 {top + 72}h350" stroke="#afd9d6" opacity=".14"/>')
    else:
        x, w, baseline = 517, 284, top + 79
        s.append(f'<path d="M484 {top + 22}v56" stroke="#afd9d6" opacity=".18"/>')
    y = baseline - 43
    s.append(
        label(
            x,
            y,
            f'{sum(weeks):,}<tspan dx="6" font-size="13.6" font-weight="475" fill="#b9d8d4">contributions</tspan>',
            17,
            weight=625,
        )
    )
    s.append(
        label(
            x + w,
            y,
            "52 WEEKS",
            11.1,
            "#92b6b8",
            550,
            "end",
            'font-family="ui-monospace,Menlo,monospace" letter-spacing="1.25"',
        )
    )
    s.append(
        f'<linearGradient id="levels" gradientUnits="userSpaceOnUse" x1="0" y1="{baseline}" x2="0" y2="{baseline - 32}">'
        '<stop stop-color="#2ba796"/><stop offset=".62" stop-color="#64e8c4"/><stop offset="1" stop-color="#c1ffe8"/></linearGradient>'
    )
    step = w / 52
    peak = max(1, max(weeks))
    for i, num in enumerate(weeks):
        h = round(max(2, num * 32 / peak), 2)
        fill = "url(#levels)" if num else "#345659"
        s.append(
            f'<rect x="{x + i * step:.2f}" y="{baseline - h:.2f}" width="{step * 0.63:.2f}" height="{h}" rx="1.5" fill="{fill}"/>'
        )
    return "".join(s) + "</g>"


DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DAYS_ZH = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def activity(v, mobile):
    w, h = (398, 144) if mobile else (846, 92)
    pad = 18 if mobile else 28
    body = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img">',
        "<title>GitHub · More stats</title><desc>" + summary(v) + "</desc>",
        (
            "<style>text{fill:#182e34;font-family:system-ui,-apple-system,Segoe UI,Arial,sans-serif}.hint{fill:#50666c}.base{fill:#f5f8f9}.zero{fill:#bececc}"
            "@media(prefers-color-scheme:dark){text{fill:#e6f2f2}.hint{fill:#adc1c0}.base{fill:#151f27}.zero{fill:#31504f}}</style>"
        ),
        f'<rect width="{w}" height="{h}" rx="15" class="base"/>',
    ]
    values = [
        (f"{v['forks']:,}", "Forks"),
        (f"{v['releases']:,}", "Releases"),
        (f"{v['downloads']:,}", "Downloads"),
        (v["active"], "Active days"),
        (str(v["streak"]) + " d", "Best streak"),
        (DAYS[v["weekday"]][:3] if v["weekday"] is not None else "—", "Peak day"),
    ]
    cols = 3 if mobile else 6
    for i, (num, caption) in enumerate(values):
        x = round(pad + (i % cols + 0.5) * (w - pad * 2) / cols, 1)
        y = 37 + 60 * (i // cols)
        body.append(
            f'<g text-anchor="middle"><text x="{x}" y="{y}" font-size="17" font-weight="610">{num}</text>'
            f'<text x="{x}" y="{y + 21}" font-size="13" class="hint">{caption}</text></g>'
        )
    return "".join(body) + "</svg>\n"


def summary(data):
    peak = (
        f" · most contributions on {DAYS[data['weekday']]}s" if data["weekday"] is not None else ""
    )
    return (
        f"{data['stars']:,} stars · {data['forks']:,} forks · "
        f"{data['releases']:,} releases · {data['merged']:,} merged public PRs · {data['lines']} lines of code · {data['downloads']:,} release downloads · "
        f"{sum(data['weeks']):,} contributions over 52 weeks through {data['end']} · {data['active']} active days · "
        f"longest streak of {data['streak']} days{peak} · Pixel cat {data['mode']}"
    )


def summary_zh(v):
    peak = f" · {DAYS_ZH[v['weekday']]}贡献最多" if v["weekday"] is not None else ""
    return (
        f"{v['stars']:,} Stars · {v['forks']:,} Forks · {v['releases']:,} 次发布 · "
        f"{v['merged']:,} 个公开 PR 已合并 · {v['lines']} 行代码 · {v['downloads']:,} 次下载 · 截至 {v['end']} 的 52 周贡献 {sum(v['weeks']):,} 次 · "
        f"活跃 {v['active']} 天 · 最长连续贡献 {v['streak']} 天{peak} · 像素猫 {v['mode']}"
    )


def short_count(stars):
    for threshold, unit in [(1000000, "m"), (1000, "k")]:
        if stars >= threshold:
            return f"{stars / threshold:.1f}".removesuffix(".0") + unit
    return str(stars)


def star_badge(stars, narrow, shared):
    count = short_count(stars)
    right = 296 if narrow else 349
    x = round(right - 8.35 * len(count) - 21, 1)
    note = (
        label(
            x - 7,
            32.5,
            shared,
            11.5,
            weight=500,
            anchor="end",
            extra='class="starNum" font-family="system-ui,sans-serif"',
        )
        if shared
        else ""
    )
    fill = ".55" if stars else "0"
    return (
        "<style>.starNum{fill:#627371}.starIcon{stroke:#A06C1A;fill:#F7D589}"
        "@media(prefers-color-scheme:dark){.starNum{fill:#b0c6c9}.starIcon{stroke:#E8BE73;fill:#E5B863}}</style>"
        f'{note}<g transform="translate({x} 20.4) scale(.67)" class="starIcon" fill-opacity="{fill}" stroke-width="1.9" stroke-linejoin="round">{SYMBOLS["Stars"][1]}</g>'
        f'<text x="{right}" y="33" class="starNum" text-anchor="end" font-family="ui-monospace,Menlo,Consolas,monospace" font-size="13.4" font-weight="550">{count}</text>'
    )


def replace_part(old, name, inside):
    start, end = f"<!-- {name} -->", f"<!-- /{name} -->"
    if old.count(start) != 1 or old.count(end) != 1 or old.index(start) >= old.index(end):
        raise ValueError(f"Missing or duplicate {name} block")
    return old.split(start)[0] + start + inside + end + old.split(end)[1]


def with_stars(original, count, key, language):
    base = re.sub(r" · ★ [0-9,]+(?: \(.*?\))?$", "", original)
    note = ""
    if key == "store":
        note = " (与 LDStatusPro 同仓)" if language == "zh" else " (shared with LDStatusPro)"
    return f"{base} · ★ {count:,}{note}"


def update_cards(badges, order, changes):
    for key in order:
        count = badges[key]
        for language in ("en", "zh"):
            note = ("同仓" if language == "zh" else "shared") if key == "store" else ""
            for suffix in ("", "-m"):
                p = ROOT / "assets" / f"{key}-{language}{suffix}.svg"
                original = p.read_text(encoding="utf-8")
                svg = replace_part(original, "stars", star_badge(count, bool(suffix), note))
                titles = re.findall(r"<title>([^<]*)</title>", svg)
                if len(titles) != 1:
                    raise ValueError(f"Expected one title in {p.name}")
                title = with_stars(titles[0], count, key, language)
                svg = svg.replace(
                    "<title>" + titles[0] + "</title>", "<title>" + title + "</title>"
                )
                ET.fromstring(svg)
                changes[p] = svg


def reorder_cards(content, language, badges, order):
    """Move entire linked pictures together, preserving their URLs and mobile sources."""
    lines = content.splitlines(keepends=True)
    cards = {}
    positions = []
    pattern = rf'<img (?:width="75%" )?src="\./assets/([a-z]+)-{language}\.svg" alt="([^"]+)">'
    for pos, line in enumerate(lines):
        match = re.search(pattern, line)
        if not match or match[1] not in PROJECTS:
            continue
        key = match[1]
        if (
            key in cards
            or line.count("<a ") != (2 if key in ("ldstatuspro", "store", "harbor") else 1)
            or not line.strip().endswith("</picture></a></kbd>")
            or f'srcset="./assets/{key}-{language}-m.svg"' not in line
        ):
            raise ValueError("Invalid or repeated project card")
        alt = with_stars(match[2], badges[key], key, language)
        cards[key] = line[: match.start(2)] + alt + line[match.end(2) :]
        positions.append(pos)
    if set(cards) != set(order):
        raise ValueError("Expected one complete group of project cards")
    for i, pos in enumerate(positions):
        if i:
            expected = "&ensp;" if i % 2 else '</p>\n\n<p align="center">'
            if "".join(lines[positions[i - 1] + 1 : pos]).strip() != expected:
                raise ValueError("Unexpected content between project cards")
        lines[pos] = cards[order[i]]
    return "".join(lines)


def update(v):
    if v["mode"] not in MODES:
        raise ValueError("Invalid pixel cat mode")
    changes = {}
    changes[ROOT / "tools/milestones.json"] = (
        json.dumps(v["milestones"], indent=2, sort_keys=True) + "\n"
    )
    order = ranked(v["badges"])
    update_cards(v["badges"], order, changes)
    for narrow in [False, True]:
        p = ROOT / "assets" / ("desk-compact.svg" if narrow else "desk.svg")
        old = p.read_text(encoding="utf-8")
        content = replace_part(old, "stats", stats(v, narrow))
        content, n = re.subn(
            r'data-cat="(?:' + "|".join(MODES) + ')"', f'data-cat="{v["mode"]}"', content
        )
        if n != 1:
            raise ValueError("Missing or duplicate pixel cat")
        content, n = re.subn("<desc>.*?</desc>", "<desc>" + summary(v) + "</desc>", content)
        if n != 1:
            raise ValueError("Description missing")
        ET.fromstring(content)
        changes[p] = content
        sheet = ROOT / "assets" / ("activity-compact.svg" if narrow else "activity.svg")
        changes[sheet] = activity(v, narrow)
        ET.fromstring(changes[sheet])
    for p in [ROOT / "README.md", ROOT / "README.zh-CN.md"]:
        old = p.read_text(encoding="utf-8")
        a = summary_zh(v) if "zh-CN" in p.name else summary(v)
        content, n = re.subn(
            r'(<img src="\./assets/desk\.svg" alt="[^"]+? — )[^"]+(">)',
            r"\g<1>" + a + r"\g<2>",
            old,
        )
        if n != 1:
            raise ValueError("Header alt text missing")
        language = "zh" if "zh-CN" in p.name else "en"
        changes[p] = reorder_cards(content, language, v["badges"], order)
    for p, content in changes.items():
        if content != p.read_text(encoding="utf-8"):
            temp = p.with_suffix(p.suffix + ".new")
            temp.write_text(content, encoding="utf-8")
            temp.replace(p)


if __name__ == "__main__":
    snapshot = collect()
    update(snapshot)
    print(summary(snapshot))
