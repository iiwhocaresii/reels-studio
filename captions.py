"""The "short" caption style: what a hand-written Reel caption looks like, built from the Short's YouTube data.

Turned on by a caption.json file in the repo root (see caption.example.json); without it the caption stays
"full" = title + description + the Short's tags as hashtags (publisher.build_caption).

Hand-written captions tend to do better on Instagram than the YouTube description copied as it is. The short style:
  • optional title line (without #shorts),
  • the description text, each line as its own paragraph,
  • YouTube-only phrases removed ("… is in the playlist", "subscribe"),
  • the series line ("Part 2 of 6") gets "– Part 3 is next." (next_part) and can carry the follow line (follow_inline),
  • a "Follow …" line: one for Instagram (@handle is a link there) and one for Facebook (the Page name),
  • lines starting with drop_lines (e.g. "Sources:") removed, an optional short credit line instead,
  • only a few hashtags, taken from the description's hashtag line (not the long YouTube tags) + extra_hashtags.
No dependencies: the channel's own tools can import this file to write the same caption for manual posting.
"""

import json
import re
from pathlib import Path

YT_ONLY_TAGS = {"shorts", "short", "ytshorts", "youtubeshorts", "shortsvideo", "youtubeshort"}
_YT_ONLY_RE = re.compile(r"(?<![\w#])#(?:" + "|".join(sorted(YT_ONLY_TAGS, key=len, reverse=True)) + r")\b", re.IGNORECASE)
# A clause ("– the whole series is in the playlist.") or a sentence that only makes sense on YouTube.
_YT_CLAUSE_RE = re.compile(r"\s*[–—-]\s*[^.!?–—]*\b(?:playlist|subscribe)\b[^.!?]*[.!?]?", re.IGNORECASE)
_YT_SENTENCE_RE = re.compile(r"(?:^|(?<=[.!?]))\s*[^.!?]*\b(?:playlist|subscribe)\b[^.!?]*[.!?]?", re.IGNORECASE)
_FOLLOW_SENTENCE_RE = re.compile(r"(?:^|(?<=[.!?]))\s*Follow\b[^.!?]*[.!?]?")
_PART_RE = re.compile(r"^(.*?\bPart (\d+) of (\d+))(.*)$")

DEFAULTS = {
    "style": "short",
    "title": False,               # title as the first line
    "follow_instagram": "",       # e.g. "Follow @mychannel – a new story every day."
    "follow_facebook": "",        # e.g. "Follow My Channel – a new story every day." (empty = the Instagram line)
    "follow_inline": False,       # put the follow line after the series line instead of in its own paragraph
    "next_part": False,           # "Part 2 of 6" → "Part 2 of 6 – Part 3 is next."
    "drop_lines": [],             # description lines starting with these are left out, e.g. ["Sources:"]
    "credit": "",                 # short line added at the end, e.g. "Unofficial fan commentary · Show by Author."
    "hashtags_instagram": 5,
    "hashtags_facebook": 4,       # the first ones + the last (broadest) one
    "extra_hashtags": [],         # added after the description's own hashtags (Instagram), without "#"
}


def load_style(path: Path) -> dict | None:
    """caption.json → settings (None = no file, or "style": "full")."""
    if not path.is_file():
        return None
    style = {**DEFAULTS, **json.loads(path.read_text(encoding="utf-8"))}
    return style if style.get("style") == "short" else None


def _hashtag_line(line: str) -> bool:
    words = line.split()
    return bool(words) and all(w.startswith("#") for w in words)


def _clean(line: str, drop_follow: bool) -> str:
    line = _YT_ONLY_RE.sub("", line)
    line = _YT_CLAUSE_RE.sub(".", line)  # "Part 6 of 6 – … playlist. Next file: X." → "Part 6 of 6. Next file: X."
    line = _YT_SENTENCE_RE.sub("", line)
    if drop_follow:
        line = _FOLLOW_SENTENCE_RE.sub("", line)
    return re.sub(r"[ \t]{2,}", " ", line).strip()


def _series_line(line: str, next_part: bool) -> str:
    """"📜 Itachi · Part 4 of 6" (+ what is left of the line) → the series line ending with a full stop."""
    m = _PART_RE.match(line)
    head, n, total, rest = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4).strip(" .–—-")
    if rest:
        return f"{head} – {rest[:1].lower()}{rest[1:]}" + ("" if rest[-1] in ".!?" else ".")
    if next_part and n < total:
        return f"{head} – Part {n + 1} is next."
    return f"{head}."


def short_caption(title: str, description: str, style: dict, platform: str = "instagram") -> str:
    """The caption for one platform ("instagram" or "facebook")."""
    follow = style.get(f"follow_{platform}") or style.get("follow_instagram") or ""
    lines = [l.strip() for l in (description or "").splitlines() if l.strip()]
    tags, seen = [], set()
    for line in (l for l in lines if _hashtag_line(l)):
        for word in line.split():
            tag = word.lstrip("#")
            if tag and tag.lower() not in YT_ONLY_TAGS and tag.lower() not in seen:
                seen.add(tag.lower())
                tags.append(tag)
    body = [l for l in lines if not _hashtag_line(l) and not any(l.startswith(p) for p in style.get("drop_lines") or [])]

    paragraphs = []
    if style.get("title"):
        paragraphs.append(_clean(title or "", drop_follow=False))
    follow_placed = not follow
    for line in body:
        line = _clean(line, drop_follow=bool(follow))
        if not line:
            continue
        if _PART_RE.match(line):
            line = _series_line(line, style.get("next_part"))
            if follow and style.get("follow_inline"):
                line, follow_placed = f"{line} {follow}", True
            paragraphs.append(line)
            if not follow_placed:
                paragraphs.append(follow)
                follow_placed = True
            continue
        paragraphs.append(line)
    if not follow_placed:  # no series line: the follow line goes before the sources / disclaimer
        at = next((i for i, p in enumerate(paragraphs) if i and re.match(r"(Sources?|Unofficial|Not affiliated)\b", p)), len(paragraphs))
        paragraphs.insert(at, follow)
    if style.get("credit"):
        paragraphs.append(style["credit"])

    if platform == "facebook":
        n = int(style.get("hashtags_facebook") or 0)
        picked = tags[: max(0, n - 1)] + ([tags[-1]] if n and len(tags) >= n else [])
        picked = list(dict.fromkeys(picked))[:n] if n else []
    else:
        extra = [t.lstrip("#") for t in style.get("extra_hashtags") or []]
        picked = (tags + [t for t in extra if t.lower() not in seen])[: int(style.get("hashtags_instagram") or 0)]
    if picked:
        paragraphs.append(" ".join(f"#{t}" for t in picked))
    return "\n\n".join(p for p in paragraphs if p)
