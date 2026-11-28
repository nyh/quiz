"""The course: a tree of levels, with sections at the bottom.

All of it is read from plain files in ``content_dir``. Every directory is a
level (a part, a chapter, a unit...), and every ``.toml`` file in it other than
``index.toml`` is a section, the lowest level, where the learning material and
the quiz are::

    index.toml                  title = "..." (the course's)
    01-numbers/                 a chapter
        index.toml              title = "..."
        index.md                optional: a few words shown under the title
        01-adding.toml          a section: title = "...", and the questions
        01-adding.md            optional: the section's learning material
        02-fractions/           a sub-chapter, to any depth
            index.toml
            01-halves.toml
            01-halves.md
    02-words/
        ...

A directory may hold sections and sub-directories side by side, so one chapter
can have sub-chapters while the next goes straight to its sections.

The number at the front of a name only sets the order. What follows it is the
level's or section's permanent identity, the one under which students' scores
are kept, so it may be renumbered but should not be renamed.

A section's questions, in its ``.toml``::

    title = "..."

    [[questions]]
    question = "..."
    answer   = "the right answer"
    wrong    = ["a wrong answer", "another"]
    explain  = "optional: shown after answering"
    image    = "optional: _media/where.svg, a picture the question asks about"

Write a formula in backticks, `10 - 3`, in a question, an answer or an
explanation, and in the learning material too: on a right-to-left page it then
reads left to right, instead of being shown as 3 - 10.

A level may also have summaries of all of it, each behind a button on its
page: ``summary.md``, and others as ``summary-<name>.md``, each with the
title of its button in the .toml of the same name (``title = "..."``;
"סיכום" if there is none).

A level may also have a timeline, ``timeline.toml``, behind a button "ציר
זמן" on its page and on the pages of the levels above it, whose timelines
gather all the events below them::

    title = "optional: the button's title"

    [[events]]
    date  = "1967-06-05"        # or "1967-06", "1967", "-586" (before the era)
    end   = "1967-06-10"        # optional
    title = "מלחמת ששת הימים"
    text  = "Markdown: what to know about it"
    link  = "six-day-war"       # optional: a section or level, from this level
                                # (or from the top: "/history/six-day-war")

Images go in a directory whose name starts with an underscore, such as
``_media/``, which is otherwise ignored; Markdown refers to them relative to
its own file: ``![](_media/rifle.png)``. A picture is as wide as the text, or,
with ``{: .right}`` or ``{: .left}`` after it, beside the text on that side.

The choices are shown in a random order. A question is identified by its text
(and its image, if it has one), so fixing a typo in a question starts its
history afresh, and that is all.
"""

# Copyright (C) 2026 Nadav Har'El
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import hashlib
import os
import random
import re
import threading
import tomllib
from dataclasses import dataclass
from pathlib import Path

import markdown

_NUMBER = re.compile(r"^\d+[-_]")
_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


class ContentError(Exception):
    """Something in the content files is missing or malformed."""


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    answer: str
    wrong: tuple[str, ...]
    explain: str = ""
    image: str = ""                 # relative to the content directory

    def choices(self, seed: str) -> list[str]:
        """All the answers, in an order fixed by ``seed`` (one per quiz), so a
        reload shows the same order. String seeds do not depend on Python's
        hash randomization."""
        opts = [self.answer, *self.wrong]
        random.Random(f"{seed}:{self.id}").shuffle(opts)
        return opts


@dataclass(frozen=True)
class Section:
    """The lowest level: learning material and a quiz."""
    path: tuple[str, ...]           # identities from the top, e.g. ("numbers", "adding")
    title: str
    learn_html: str
    questions: tuple[Question, ...]

    @property
    def key(self) -> str:
        """How URLs and the database refer to this section."""
        return "/".join(self.path)

    def question(self, qid: str) -> Question | None:
        for q in self.questions:
            if q.id == qid:
                return q
        return None


MONTHS = ("ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט",
          "ספטמבר", "אוקטובר", "נובמבר", "דצמבר")


@dataclass(frozen=True)
class Event:
    """An event in a level's timeline."""
    start: tuple[int, int, int]     # (year, month, day); 0 for an unknown part
    end: tuple[int, int, int] | None
    title: str
    html: str
    link: str = ""                  # the key of a section or a level

    @property
    def year(self) -> int:
        return self.start[0]

    @property
    def when(self) -> str:
        """In Hebrew: 14 במאי 1948, 5–10 ביוני 1967, 586 לפנה"ס..."""
        a, b = self.start, self.end
        if b is None or b == a:
            return _date(a)
        if a[0] == b[0] and a[1] == b[1] and a[2] and b[2]:
            # (isolated left to right, or right-to-left text shows 18–9)
            return f"\u2066{a[2]}–{b[2]}\u2069 ב{MONTHS[a[1] - 1]} {_year(a[0])}"
        return f"{_date(a, a[0] != b[0])} – {_date(b)}"


def _year(y: int) -> str:
    return f'{-y} לפנה"ס' if y < 0 else str(y)


def _date(d: tuple[int, int, int], year: bool = True) -> str:
    y, m, day = d
    out = (f"{day} ב{MONTHS[m - 1]}" if day else MONTHS[m - 1]) if m else ""
    if year:
        out = f"{out} {_year(y)}".strip()
    return out


@dataclass(frozen=True)
class Level:
    """A directory: the course itself, a chapter, a sub-chapter..."""
    path: tuple[str, ...]           # () for the course
    title: str
    intro_html: str
    children: tuple[Level | Section, ...]
    # Summaries of the whole level, each behind a button: (name, button, html);
    # name is "" for summary.md, "x" for summary-x.md.
    summaries: tuple[tuple[str, str, str], ...] = ()
    timeline: tuple[Event, ...] = ()        # its own events, without those below it
    timeline_title: str = ""

    def summary(self, name: str) -> tuple[str, str, str] | None:
        return next((s for s in self.summaries if s[0] == name), None)

    @property
    def key(self) -> str:
        return "/".join(self.path)


class Course:
    def __init__(self, root: Level) -> None:
        self.root = root
        self.title = root.title
        self._sections: dict[str, Section] = {}
        self._levels: dict[str, Level] = {}
        self._numbers: dict[str, str] = {}      # key -> "1.2.3"
        self._counts: dict[str, int] = {}       # level key -> sections in it
        self._index(root, "")
        for lv in self._levels.values():
            for e in lv.timeline:
                if e.link and self.item(e.link) is None:
                    raise ContentError(f"timeline of {lv.key or 'the course'}: "
                                       f"{e.title}: no section or level {e.link}")

    def _index(self, level: Level, number: str) -> int:
        self._levels[level.key] = level
        count = 0
        for i, c in enumerate(level.children, 1):
            self._numbers[c.key] = f"{number}{i}"
            if isinstance(c, Level):
                count += self._index(c, f"{number}{i}.")
            else:
                self._sections[c.key] = c
                count += 1
        self._counts[level.key] = count
        return count

    def level(self, key: str) -> Level | None:
        return self._levels.get(key)

    def number(self, key: str) -> str:
        """Where a level or section is in the course, like 1.2.3."""
        return self._numbers.get(key, "")

    def sections_in(self, level: Level) -> list[Section]:
        """The sections in a level, at any depth."""
        prefix = level.key + "/" if level.key else ""
        return [s for k, s in self._sections.items() if k.startswith(prefix)]

    def count(self, level: Level) -> int:
        """How many sections there are in a level, at any depth."""
        return self._counts[level.key]

    def section(self, key: str) -> Section | None:
        return self._sections.get(key)

    def item(self, key: str) -> Section | Level | None:
        return self._sections.get(key) or self._levels.get(key)

    def timeline(self, level: Level) -> list[Event]:
        """The events of a level's timeline and of all those below it, in
        order of time (events of the same time, in the order written)."""
        prefix = level.key + "/" if level.key else ""
        events = [e for k, lv in self._levels.items()
                  if k == level.key or k.startswith(prefix) for e in lv.timeline]
        return sorted(events, key=lambda e: e.start)

    def timeline_title(self, level: Level) -> str:
        return level.timeline_title or "ציר זמן"

    def sections(self) -> list[Section]:
        return list(self._sections.values())

    def levels(self) -> list[Level]:
        """All levels below the course itself."""
        return [lv for k, lv in self._levels.items() if k]

    def trail(self, item: Section | Level) -> list[Level]:
        """The levels above a section or a level, from the top, without the
        course."""
        return [self._levels["/".join(item.path[:i])]
                for i in range(1, len(item.path))]


def question_id(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()[:12]


def _order(path: Path):
    """By the number in front, as a number, so 10-x comes after 2-x; names
    without a number come last."""
    m = _NUMBER.match(path.name)
    return (int(m.group()[:-1]) if m else float("inf"), path.name)


def _ident(path: Path) -> str:
    name = path.name if path.is_dir() else path.stem
    ident = _NUMBER.sub("", name)
    if not _ID.fullmatch(ident):
        raise ContentError(
            f"{path}: after the number, a name may have only lowercase English "
            f"letters, digits and dashes, like 01-fractions")
    return ident


def _toml(path: Path, allowed: set[str]) -> dict:
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except FileNotFoundError as e:
        raise ContentError(f"{path}: missing") from e
    except tomllib.TOMLDecodeError as e:
        raise ContentError(f"{path}: {e}") from e
    unknown = set(raw) - allowed
    if unknown:
        raise ContentError(f"{path}: unknown keys: {', '.join(sorted(unknown))}")
    return raw


def _text(path: Path, raw: dict, key: str, *, required: bool = True) -> str:
    value = raw.get(key, "")
    if not isinstance(value, str):
        raise ContentError(f"{path}: {key} must be a string")
    value = value.strip()
    if required and not value:
        raise ContentError(f"{path}: {key} is missing or empty")
    return value


# Numbers joined by hyphens, like the years 1856-1909: in right-to-left text
# a browser would happily break the line after the hyphen, leaving "(-1856"
# on one line and "1909)" on the next.
_RANGE = re.compile(r"(?<![\w#:])\d+(?:-\d+)+(?![\w\"])")


_IMG = re.compile(r'<img\b[^>]*\bsrc="([^"]*)"[^>]*>')
MEDIA = "media:"


def _images(html: str, path: Path, root: Path) -> str:
    """An image's src is relative to its Markdown file; make it "media:" and
    relative to the content directory, for the web layer to turn into a URL,
    and let a click open it full size (on a phone, to zoom in)."""
    def one(m):
        src = m.group(1)
        if ":" in src or src.startswith("/"):
            return m.group()                # a URL elsewhere: leave it
        rel = (path.parent / src).resolve()
        try:
            rel = rel.relative_to(root.resolve())
        except ValueError:
            raise ContentError(f"{path}: image {src} is outside the content directory")
        url = MEDIA + rel.as_posix()
        tag = m.group().replace(f'src="{src}"', f'src="{url}"')
        # {: .right} or {: .left} after the image: beside the text, on that side.
        side = re.search(r'\bclass="(right|left)"', tag)
        cls = f"figure {side.group(1)}" if side else "figure"
        return f'<a class="{cls}" href="{url}" target="_blank">{tag}</a>'
    return _IMG.sub(one, html)


def _markdown(path: Path, root: Path, text: str | None = None) -> str:
    """The Markdown file at path, or text, written in it, as HTML."""
    if text is None:
        if not path.is_file():
            return ""
        text = path.read_text(encoding="utf-8")
    # The content is ours, so HTML in it is allowed.
    html = markdown.markdown(text, extensions=["extra", "sane_lists"])
    html = _images(html, path, root)
    return _RANGE.sub(lambda m: f'<span class="nowrap">{m.group()}</span>', html)


def _question(path: Path, n: int, raw, root: Path) -> Question:
    where = f"{path}: question {n}"
    if not isinstance(raw, dict):
        raise ContentError(f"{where}: must be a [[questions]] table")
    unknown = set(raw) - {"question", "answer", "wrong", "explain", "image"}
    if unknown:
        raise ContentError(f"{where}: unknown keys: {', '.join(sorted(unknown))}")
    text = _text(Path(where), raw, "question")
    answer = _text(Path(where), raw, "answer")
    wrong = raw.get("wrong")
    if (not isinstance(wrong, list) or not wrong
            or not all(isinstance(w, str) and w.strip() for w in wrong)):
        raise ContentError(f"{where}: wrong must be a list of one or more answers")
    wrong = tuple(w.strip() for w in wrong)
    if len({answer, *wrong}) != 1 + len(wrong):
        raise ContentError(f"{where}: the same answer appears twice")
    explain = _text(Path(where), raw, "explain", required=False)
    image = _text(Path(where), raw, "image", required=False)
    if image:
        # Relative to the .toml, like the images of the Markdown.
        full = (path.parent / image).resolve()
        try:
            image = full.relative_to(root.resolve()).as_posix()
        except ValueError:
            raise ContentError(f"{where}: image {image} is outside the content directory")
        if not full.is_file():
            raise ContentError(f"{where}: no image {image}")
    # Questions about different images may have the same text.
    qid = question_id(f"{text}\n{image}" if image else text)
    return Question(qid, text, answer, wrong, explain, image)


def _section(parent: tuple[str, ...], path: Path, root: Path) -> Section:
    raw = _toml(path, {"title", "questions"})
    title = _text(path, raw, "title")
    qs = raw.get("questions", [])
    if not isinstance(qs, list):
        raise ContentError(f"{path}: questions must be written as [[questions]]")
    questions = tuple(_question(path, i, q, root) for i, q in enumerate(qs, 1))
    seen: dict[str, int] = {}
    for i, q in enumerate(questions, 1):
        if q.id in seen:
            raise ContentError(f"{path}: questions {seen[q.id]} and {i} are the same")
        seen[q.id] = i
    return Section((*parent, _ident(path)), title,
                   _markdown(path.with_suffix(".md"), root), questions)


# A level's own files, beside its levels and sections.
LEVEL_FILES = ("index.toml", "index.md", "timeline.toml")
_DATE = re.compile(r"(-?\d{1,4})(?:-(\d\d)(?:-(\d\d))?)?")


def _parse_date(where: str, value) -> tuple[int, int, int]:
    m = _DATE.fullmatch(value) if isinstance(value, str) else None
    y, mo, d = (int(g) if g else 0 for g in m.groups()) if m else (0, 0, 0)
    if not m or not y or mo > 12 or d > 31 or (d and not mo):
        raise ContentError(f"{where}: a date is written like 1967-06-05, 1967-06, 1967 or -586")
    return (y, mo, d)


def _timeline(path: Path, ids: tuple[str, ...], root: Path) -> tuple[tuple[Event, ...], str]:
    if not path.is_file():
        return (), ""
    raw = _toml(path, {"title", "events"})
    events = raw.get("events", [])
    if not isinstance(events, list) or not all(isinstance(e, dict) for e in events):
        raise ContentError(f"{path}: events must be written as [[events]]")
    out = []
    for n, e in enumerate(events, 1):
        where = f"{path}: event {n}"
        unknown = set(e) - {"date", "end", "title", "text", "link"}
        if unknown:
            raise ContentError(f"{where}: unknown keys: {', '.join(sorted(unknown))}")
        start = _parse_date(where, e.get("date"))
        end = _parse_date(where, e["end"]) if "end" in e else None
        if end is not None and end < start:
            raise ContentError(f"{where}: it ends before it begins")
        link = _text(Path(where), e, "link", required=False)
        out.append(Event(start, end, _text(Path(where), e, "title"),
                         _markdown(path, root, _text(Path(where), e, "text", required=False)),
                         link[1:] if link.startswith("/") else "/".join((*ids, link)) if link else ""))
    return tuple(out), _text(path, raw, "title", required=False)
SUMMARY = re.compile(r"summary(?:-([a-z0-9]+(?:-[a-z0-9]+)*))?\.(?:md|toml)")


def _level(path: Path, ids: tuple[str, ...], root: Path) -> Level:
    raw = _toml(path / "index.toml", {"title"})
    title = _text(path / "index.toml", raw, "title")
    children: list[Level | Section] = []
    for p in sorted(path.iterdir(), key=_order):
        if p.name.startswith((".", "_")) or p.name in LEVEL_FILES or SUMMARY.fullmatch(p.name):
            continue
        if p.is_dir():
            children.append(_level(p, (*ids, _ident(p)), root))
        elif p.suffix == ".toml":
            children.append(_section(ids, p, root))
        elif p.suffix == ".md":
            if not p.with_suffix(".toml").is_file():
                raise ContentError(f"{p}: no {p.with_suffix('.toml').name} beside it, "
                                   f"with the section's title")
        else:
            raise ContentError(f"{p}: not a directory, a section's .toml or its .md")
    names = [c.path[-1] for c in children]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise ContentError(f"{path}: two entries named {', '.join(sorted(dup))}")
    summaries = []
    for md in sorted(path.glob("summary*.md")):
        m = SUMMARY.fullmatch(md.name)
        if not m:
            continue
        label, toml = "סיכום", md.with_suffix(".toml")
        if toml.is_file():
            label = _text(toml, _toml(toml, {"title"}), "title")
        summaries.append((m.group(1) or "", label, _markdown(md, root)))
    return Level(ids, title, _markdown(path / "index.md", root), tuple(children),
                 tuple(summaries), *_timeline(path / "timeline.toml", ids, root))


def load(root: Path) -> Course:
    if not root.is_dir():
        raise ContentError(f"{root}: content_dir is not a directory")
    return Course(_level(root, (), root))


class Loader:
    """The course, read again whenever a file in it changes, so that while
    writing content a reload in the browser shows the change."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._signature: tuple | None = None
        self._course: Course | None = None
        self._lock = threading.Lock()

    def _scan(self) -> tuple:
        out = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames.sort()
            for f in sorted(filenames):
                st = os.stat(os.path.join(dirpath, f))
                out.append((dirpath, f, st.st_mtime_ns, st.st_size))
        return tuple(out)

    def get(self) -> Course:
        sig = self._scan()
        with self._lock:
            if sig != self._signature or self._course is None:
                # On an error nothing is remembered, so the next request tries
                # again (presumably after the mistake was fixed).
                self._course = load(self.root)
                self._signature = sig
            return self._course
