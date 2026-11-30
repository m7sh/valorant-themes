#!/usr/bin/env python3
"""
Fetch and encode official VALORANT signature-ability intro videos for Omarchy.

Scrapes each agent's official ability showcase MP4 from playvalorant.com,
encodes a silent 1080p H.264 clip (up to 6s, yuv420p, +faststart), and places
it at:

    themes/valorant-<slug>/backgrounds/intros/0-<slug>-signature.mp4

Omarchy automatically plays that clip once on theme switch and session start
before revealing 0-<slug>-signature.webp.

Usage:
    python3 tools/fetch_intros.py              # download + encode all 30
    python3 tools/fetch_intros.py --only jett  # one agent
    python3 tools/fetch_intros.py --probe      # download + print durations only
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
THEMES = ROOT / "themes"
CACHE = Path("/tmp/opencode/raw_intros")

WEB_SLUG_OVERRIDES = {
    "kayo": "kay-o",
}

# Optional per-agent (start_sec, duration_sec) so the signature VFX lands inside the intro.
CLIP_OFFSETS: dict[str, tuple[float, float]] = {
    "chamber": (5.0, 6.0),
    "hush": (3.5, 6.0),
    "miks": (1.5, 6.0),
    "waylay": (2.5, 6.0),
}

MAX_DURATION = 6.0


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def fetch_ability_video_url(slug: str, signature: str) -> tuple[str, str]:
    web_slug = WEB_SLUG_OVERRIDES.get(slug, slug)
    url = f"https://playvalorant.com/en-us/agents/{web_slug}/"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore")
    match = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html)
    if not match:
        raise RuntimeError(f"missing __NEXT_DATA__ on {url}")
    data = json.loads(match.group(1))

    abilities: list[tuple[str, str]] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "title" in node and isinstance(node.get("media"), dict):
                sources = node["media"].get("sources") or []
                mp4s = [s.get("src") for s in sources if s.get("src")]
                if mp4s:
                    abilities.append((str(node["title"]), str(mp4s[0])))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(data)
    target = norm(signature)
    for title, src in abilities:
        if norm(title) == target:
            return title, src
    for title, src in abilities:
        if target in norm(title) or norm(title) in target:
            return title, src
    raise RuntimeError(f"signature '{signature}' not found in {[t for t, _ in abilities]}")


def probe_video(path: Path) -> tuple[float, int, int]:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "format=duration:stream=width,height",
            "-of", "json", str(path),
        ],
        text=True,
    )
    info = json.loads(out)
    dur = float(info["format"]["duration"])
    st = info["streams"][0]
    return dur, int(st["width"]), int(st["height"])


def encode_intro(src: Path, dst: Path, slug: str, raw_dur: float) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    start, limit = CLIP_OFFSETS.get(slug, (0.0, MAX_DURATION))
    dur = min(limit, max(1.0, raw_dur - start))
    cmd = ["ffmpeg", "-y"]
    if start > 0:
        cmd += ["-ss", f"{start:.2f}"]
    cmd += [
        "-i", str(src),
        "-t", f"{dur:.2f}",
        "-vf", "scale=1920:1080:flags=lanczos:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1,fps=30",
        "-c:v", "libx264", "-preset", "slow", "-crf", "24",
        "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart",
        str(dst),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="process one agent slug")
    parser.add_argument("--probe", action="store_true", help="download and print metadata without encoding")
    args = parser.parse_args()

    CACHE.mkdir(parents=True, exist_ok=True)
    agents = json.loads((ROOT / "agents.json").read_text(encoding="utf-8"))
    if args.only:
        agents = [a for a in agents if a["slug"] == args.only]
        if not agents:
            raise SystemExit(f"unknown agent: {args.only}")

    total_bytes = 0
    for agent in agents:
        slug = agent["slug"]
        raw = CACHE / f"{slug}.mp4"
        if not raw.exists():
            title, url = fetch_ability_video_url(slug, agent["signature"])
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            raw.write_bytes(urllib.request.urlopen(req, timeout=30).read())
            matched = title
        else:
            matched = agent["signature"]

        dur, w, h = probe_video(raw)
        if args.probe:
            print(f"{slug:<11} {w}x{h} {dur:5.2f}s  {raw.stat().st_size / 1e6:5.2f}MB  ({matched})")
            continue

        dst = THEMES / agent["theme"] / "backgrounds" / "intros" / f"0-{slug}-signature.mp4"
        encode_intro(raw, dst, slug, dur)
        size = dst.stat().st_size
        total_bytes += size
        print(f"intro  {slug:<11} {dur:5.2f}s -> {min(dur, MAX_DURATION):4.2f}s  {size / 1e6:4.2f}MB  ({matched})")

    if not args.probe:
        print(f"\nencoded {len(agents)} intro(s), total {total_bytes / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
