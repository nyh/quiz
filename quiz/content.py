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


def _markdown(path: Path, root: Path) -> str:
    if not path.is_file():
        return ""
    # The content is ours, so HTML in it is allowed.
    html = markdown.markdown(path.read_text(encoding="utf-8"),
                             extensions=["extra", "sane_lists"])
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
LEVEL_FILES = ("index.toml", "index.md")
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
                 tuple(summaries))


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
