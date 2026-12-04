"""The web application.

| URL                | what                                                   |
|--------------------|--------------------------------------------------------|
| ``/``              | the course's top level: its parts                      |
| ``/c/<path>``      | a level: the levels and sections in it, one deep       |
| ``/summary/<path>`` | a level's summary (``?s=<name>`` for another one)     |
| ``/s/<path>``      | a section: learn, or take the quiz; past scores        |
| ``/learn/<path>``  | the section's learning material                        |
| ``/start/<path>``  | POST: a new quiz on the section, from the beginning    |
| ``/questions/<path>`` | all the section's questions, with their answers     |
| ``/a/<n>``         | quiz number n: the current question, or the score      |
| ``/a/<n>/<pos>``   | after answering question pos: right or wrong           |

A section's ``<path>`` is its identities from the top, such as
``numbers/fractions/halves`` (see content.py).

All of these are relative to where the site lives: with ``base_url =
"https://example.org/quiz"``, ``/`` is ``https://example.org/quiz/``.

``create_app(cfg, require_login=False)`` turns the sign-in off entirely, for
working on the site on your own machine.
"""

# Copyright (C) 2026 Nadav Har'El
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import dataclasses
import functools
import hashlib
import logging
import random
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import (
    Flask, Response, abort, g, redirect, render_template, request,
    send_from_directory, session, url_for,
)
from markupsafe import Markup, escape

from . import auth, content, db, google_auth
from .config import Config

log = logging.getLogger("quiz")

STATIC_DIR = Path(__file__).parent / "static"

# What /media/ serves from the content directory: pictures, nothing else.
# A review ("חזרה") asks again, in a random order, every question the student
# ever answered in a section's quiz. It is an attempt like a section's, under
# REVIEW, which is no section's key: so it changes no section's score (each
# section's score is its latest quiz). Its questions are named
# "section<TAB>question id", since questions of different sections may have
# the same id.
REVIEW = ""


class Review(content.Section):
    """All the course's questions, as one section, named "section\tid"."""

    def question(self, qid: str) -> content.Question | None:
        return self.by_id.get(qid)


def review_of(c: content.Course) -> Review:
    r = getattr(c, "_review", None)
    if r is None:
        qs = tuple(dataclasses.replace(q, id=f"{s.key}\t{q.id}")
                   for s in c.sections() for q in s.questions)
        r = Review(path=(), title="חזרה", learn_html="", questions=qs)
        object.__setattr__(r, "by_id", {q.id: q for q in qs})
        c._review = r                       # until the course is read again
    return r


MEDIA_TYPES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}

_TICKS = re.compile(r"`([^`]+)`")


def inline(text: str) -> Markup:
    """A question, an answer or an explanation, as HTML. Text in backticks is
    a formula: it reads left to right, isolated from the Hebrew around it,
    which would otherwise show `10 - 3` as 3 - 10."""
    out, pos = [], 0
    for m in _TICKS.finditer(text):
        out.append(escape(text[pos:m.start()]))
        out.append(Markup('<bdi dir="ltr">%s</bdi>') % m.group(1))
        pos = m.end()
    out.append(escape(text[pos:]))
    return Markup("").join(out)


class PrefixMiddleware:
    """Serve the application under a path, such as /quiz, on a host that has
    other things at its root. Apache passes /quiz/... on unchanged; this moves
    the /quiz part from PATH_INFO to SCRIPT_NAME, where Flask's url_for() puts
    it back into every link it makes."""

    def __init__(self, app, prefix: str) -> None:
        self.app = app
        self.prefix = prefix

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        if path == self.prefix:
            qs = environ.get("QUERY_STRING", "")
            start_response("308 Permanent Redirect",
                           [("Location", self.prefix + "/" + (f"?{qs}" if qs else ""))])
            return [b""]
        if not path.startswith(self.prefix + "/"):
            start_response("404 Not Found", [("Content-Type", "text/plain")])
            return [b"not found\n"]
        environ["SCRIPT_NAME"] = environ.get("SCRIPT_NAME", "") + self.prefix
        environ["PATH_INFO"] = path[len(self.prefix):]
        return self.app(environ, start_response)


def _assets_version() -> str:
    """A digest of the static files, appended to their URLs, so a changed
    stylesheet is fetched again instead of being taken from a cache."""
    h = hashlib.sha256()
    for p in sorted(STATIC_DIR.iterdir()):
        if p.is_file():
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:12]


def create_app(cfg: Config, *, require_login: bool = True) -> Flask:
    app = Flask(__name__)
    wsgi = app.wsgi_app
    if cfg.behind_proxy:
        from werkzeug.middleware.proxy_fix import ProxyFix
        wsgi = ProxyFix(wsgi, x_for=1, x_proto=1, x_host=1)
    if cfg.prefix:
        wsgi = PrefixMiddleware(wsgi, cfg.prefix)
    app.wsgi_app = wsgi

    db.init(cfg.db_path)
    app.secret_key = auth.secret_key(cfg.secret_key_path)
    app.config.update(
        # Its own name and path: other sites on the same host have cookies too.
        SESSION_COOKIE_NAME="quiz_session",
        SESSION_COOKIE_PATH=cfg.prefix + "/",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=cfg.base_url.startswith("https://"),
        PERMANENT_SESSION_LIFETIME=timedelta(days=cfg.session_days),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    tz = ZoneInfo(cfg.timezone)
    loader = content.Loader(cfg.content_dir)
    assets_v = _assets_version()

    # ---------------------------------------------------------- plumbing

    def conn():
        if "db" not in g:
            g.db = db.connect(cfg.db_path)
        return g.db

    @app.teardown_appcontext
    def _close(exc):
        c = g.pop("db", None)
        if c is not None:
            c.close()

    def course() -> content.Course:
        if "course" not in g:
            g.course = loader.get()
        return g.course

    def student() -> str | None:
        if not require_login:
            return "local"
        email = auth.user_email()
        return email if email and email in cfg.students else None

    @app.context_processor
    def _globals():
        try:
            title = course().title
        except content.ContentError:
            title = ""
        return {
            "course_title": title,
            "csrf_token": auth.csrf_token,
            "static": lambda name: url_for("static", filename=name, v=assets_v),
            "require_login": require_login,
            "user_email": auth.user_email(),
        }

    app.add_template_filter(inline)

    @app.template_filter("media")
    def _media(html: str) -> Markup:
        """Turn the content's "media:" references into URLs of /media/."""
        return Markup(html.replace(f'"{content.MEDIA}', f'"{url_for("home")}media/'))

    @app.template_filter("localtime")
    def _localtime(iso: str | None, fmt: str = "%d/%m/%Y %H:%M") -> str:
        if not iso:
            return ""
        return datetime.fromisoformat(iso).astimezone(tz).strftime(fmt)

    @app.after_request
    def _headers(resp: Response) -> Response:
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        if request.path.startswith("/static/") and request.args.get("v"):
            # Safe because the URL changes whenever the file does.
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif request.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-cache"
        else:
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    @app.errorhandler(content.ContentError)
    def _content_error(e):
        log.error("content: %s", e)
        return render_template("content_error.html", error=str(e)), 500

    def students_only(f):
        @functools.wraps(f)
        def inner(*a, **kw):
            if student() is None:
                here = request.script_root + request.full_path.rstrip("?")
                return redirect(url_for("login", next=here))
            return f(*a, **kw)
        return inner

    def check_csrf():
        if not auth.check_csrf():
            abort(400, "The form expired; go back, reload the page and try again.")

    @app.route("/healthz")
    def healthz():
        conn().execute("SELECT 1")
        return "ok\n", 200, {"Content-Type": "text/plain"}

    # ---------------------------------------------------------- the course

    def find_section(key: str) -> content.Section:
        s = course().section(key)
        if s is None:
            abort(404)
        return s

    def level_page(level: content.Level):
        c = course()
        latest = db.latest(conn(), student())
        done_before = db.latest_finished(conn(), student())
        # The questions ever answered, in any quiz, by section.
        ever: dict[str, set[str]] = {}
        for sec, qid in db.answered_questions(conn(), student(), REVIEW):
            ever.setdefault(sec, set()).add(qid)

        def score(sections):
            """(right, answered, total, started, finished): the right answers
            in the latest finished quiz of each section (or, of a section
            never finished, in its quiz so far), and the questions ever
            answered in any quiz (still in the course), out of all
            questions, including sections never quizzed. Finished: every
            section was finished at least once, even if it is now being
            quizzed again."""
            right = answered = total = 0
            started, finished = False, True
            for s in sections:
                a = done_before.get(s.key) or latest.get(s.key)
                done = ever.get(s.key, set())
                answered += sum(1 for q in s.questions if q.id in done)
                if a:
                    right += a.right
                    total += a.total
                    started = True
                    finished = finished and a.finished_at is not None
                else:
                    total += len(s.questions)
                    finished = finished and not s.questions
            return right, min(answered, total), total, started, finished

        scores = {ch.key: score(c.sections_in(ch) if isinstance(ch, content.Level) else [ch])
                  for ch in level.children}
        review = {} if level.path else {
            "review_count": len(review_ids()),
            "review_open": db.open_attempt(conn(), student(), REVIEW)}
        return render_template("level.html", course=c, level=level, scores=scores,
                               total=score(c.sections_in(level)),
                               trail=c.trail(level) if level.path else [], **review)

    @app.get("/")
    @students_only
    def home():
        return level_page(course().root)

    @app.get("/summary/<path:key>")
    @students_only
    def summary(key: str):
        lv = course().level(key)
        found = lv.summary(request.args.get("s", "")) if lv is not None and key else None
        if found is None:
            abort(404)
        c = course()
        return render_template("summary.html", course=c, level=lv, trail=c.trail(lv),
                               title=found[1], html=found[2])

    @app.get("/timeline/", defaults={"key": ""})
    @app.get("/timeline/<path:key>")
    @students_only
    def timeline(key: str):
        c = course()
        lv = c.level(key)
        events = c.timeline(lv) if lv is not None else []
        if not events:
            abort(404)
        years = []                          # [(year, [events])], in order
        for e in events:
            if not years or years[-1][0] != e.year:
                years.append((e.year, []))
            years[-1][1].append(e)
        return render_template("timeline.html", course=c, level=lv, trail=c.trail(lv),
                               title=c.timeline_title(lv), years=years)

    @app.get("/c/<path:key>")
    @students_only
    def level(key: str):
        lv = course().level(key)
        if lv is None or not key:
            abort(404)
        return level_page(lv)

    @app.get("/s/<path:key>")
    @students_only
    def section(key: str):
        s = find_section(key)
        c = conn()
        return render_template(
            "section.html", trail=course().trail(s), section=s,
            current=db.open_attempt(c, student(), s.key),
            past=db.finished(c, student(), s.key))

    @app.get("/learn/<path:key>")
    @students_only
    def learn(key: str):
        s = find_section(key)
        if not s.learn_html:
            return redirect(url_for("section", key=key))
        return render_template(
            "learn.html", trail=course().trail(s), section=s,
            current=db.open_attempt(conn(), student(), s.key))

    @app.get("/questions/<path:key>")
    @students_only
    def questions(key: str):
        s = find_section(key)
        if not s.questions:
            return redirect(url_for("section", key=key))
        # The choices in a fixed order, the same each time, but not with the
        # right one always first.
        return render_template("questions.html", section=s, trail=course().trail(s),
                               items=[(q, q.choices("list")) for q in s.questions])

    @app.post("/start/<path:key>")
    @students_only
    def start(key: str):
        check_csrf()
        s = find_section(key)
        if not s.questions:
            return redirect(url_for("section", key=key))
        order = [q.id for q in s.questions]
        random.shuffle(order)
        aid = db.start(conn(), student(), s.key, order)
        log.info("%s started quiz %d on %s", student(), aid, s.key)
        return redirect(url_for("attempt", aid=aid))

    @app.get("/media/<path:path>")
    @students_only
    def media(path: str):
        if Path(path).suffix.lower() not in MEDIA_TYPES:
            abort(404)
        # send_from_directory refuses paths that leave the directory.
        return send_from_directory(cfg.content_dir, path, max_age=86400)

    # ---------------------------------------------------------- the review

    def review_ids() -> list[str]:
        """The questions of a new review: all those the student ever
        answered in a section's quiz, which are still in the course."""
        r = review_of(course())
        ids = (f"{sec}\t{qid}" for sec, qid in
               db.answered_questions(conn(), student(), REVIEW))
        return [i for i in ids if r.question(i)]

    @app.post("/review")
    @students_only
    def review_start():
        check_csrf()
        order = review_ids()
        if not order:
            return redirect(url_for("home"))
        random.shuffle(order)
        aid = db.start(conn(), student(), REVIEW, order)
        log.info("%s started review %d of %d questions", student(), aid, len(order))
        return redirect(url_for("attempt", aid=aid))

    def quiz_page(s: content.Section, qid: str | None) -> dict:
        """What a page of a quiz needs beyond its section: in a review, the
        way out is to the top, and each question says where it is from."""
        if s.key != REVIEW:
            return {"review": False, "exit_url": url_for("section", key=s.key), "source": ""}
        src = course().section(qid.split("\t", 1)[0]) if qid else None
        return {"review": True, "exit_url": url_for("home"),
                "source": f"{course().number(src.key)} {src.title}" if src else ""}

    # ---------------------------------------------------------- a quiz

    def my_attempt(aid: int) -> tuple[db.Attempt, content.Section]:
        a = db.get(conn(), aid)
        if a is None or a.student != student():
            abort(404)
        s = review_of(course()) if a.section == REVIEW else course().section(a.section)
        if s is None:
            abort(404)
        return a, s

    def drop_removed(a: db.Attempt, s: content.Section) -> db.Attempt:
        """If questions not yet asked were removed from the content since the
        quiz started, skip them."""
        if not a.is_open:
            return a
        rest = a.questions[a.answered:]
        keep = [q for q in rest if s.question(q)]
        if len(keep) == len(rest):
            return a
        db.replace_remaining(conn(), a.id, list(a.questions[:a.answered]) + keep)
        return db.get(conn(), a.id)

    @app.get("/a/<int:aid>")
    @students_only
    def attempt(aid: int):
        a, s = my_attempt(aid)
        a = drop_removed(a, s)
        if a.finished_at:
            answers = db.answers(conn(), aid)
            return render_template(
                "result.html", section=s, trail=course().trail(s),
                attempt=a, mistakes=[x for x in answers if not x.correct],
                images={q.id: q.image for q in s.questions if q.image},
                **quiz_page(s, None))
        if a.abandoned_at:
            return redirect(quiz_page(s, None)["exit_url"])
        q = s.question(a.questions[a.answered])
        return render_template("question.html", section=s, attempt=a, question=q,
                               trail=course().trail(s),
                               choices=q.choices(a.seed), **quiz_page(s, q.id))

    @app.post("/a/<int:aid>")
    @students_only
    def answer(aid: int):
        check_csrf()
        a, s = my_attempt(aid)
        try:
            pos = int(request.form.get("pos", ""))
            choice = int(request.form.get("choice", ""))
        except ValueError:
            abort(400)
        if a.is_open and pos == a.answered and pos < a.total:
            q = s.question(a.questions[pos])
            if q is None:                   # removed since the page was shown
                return redirect(url_for("attempt", aid=aid))
            choices = q.choices(a.seed)
            if not 0 <= choice < len(choices):
                abort(400)
            db.record(conn(), aid, pos, q.id, q.text, choices[choice], q.answer)
        # Otherwise the form was sent twice, or from an old page: show what
        # was recorded for that question, or the quiz where it now stands.
        if db.answer(conn(), aid, pos):
            return redirect(url_for("feedback", aid=aid, pos=pos))
        return redirect(url_for("attempt", aid=aid))

    @app.get("/a/<int:aid>/<int:pos>")
    @students_only
    def feedback(aid: int, pos: int):
        a, s = my_attempt(aid)
        ans = db.answer(conn(), aid, pos)
        if ans is None:
            return redirect(url_for("attempt", aid=aid))
        q = s.question(ans.question_id)
        # The choices as they were shown; if the question has since been
        # removed or changed, at least the two that matter.
        choices = q.choices(a.seed) if q else []
        if ans.answer not in choices or ans.chosen not in choices:
            choices = list(dict.fromkeys([ans.chosen, ans.answer]))
        return render_template(
            "feedback.html", section=s, attempt=a, ans=ans, choices=choices,
            trail=course().trail(s),
            explain=q.explain if q else "", image=q.image if q else "",
            last=pos + 1 >= a.total, **quiz_page(s, ans.question_id))

    # ---------------------------------------------------------- signing in

    @app.get("/login")
    def login():
        nxt = auth.safe_next(request.args.get("next"), url_for("home"))
        if student() is not None:
            return redirect(nxt)
        return render_template("login.html", next=nxt,
                               google=google_auth.enabled(cfg),
                               error=request.args.get("error"))

    @app.get("/auth/google")
    def google_start():
        if not google_auth.enabled(cfg):
            abort(404)
        nxt = auth.safe_next(request.args.get("next"), url_for("home"))
        return redirect(google_auth.begin(cfg, session, nxt))

    @app.get("/auth/google/callback")
    def google_callback():
        if not google_auth.enabled(cfg):
            abort(404)
        if request.args.get("error"):
            log.info("google sign-in declined: %s", request.args.get("error"))
            return redirect(url_for("login"))
        try:
            identity, nxt = google_auth.complete(
                cfg, session,
                code=request.args.get("code", ""),
                state=request.args.get("state", ""),
            )
        except google_auth.GoogleAuthError as e:
            log.warning("google sign-in failed: %s", e)
            return redirect(url_for("login", error="ההתחברות נכשלה. נא לנסות שוב."))
        if identity.email.lower() not in cfg.students:
            log.info("google sign-in by %s, who is not a student", identity.email)
            return redirect(url_for(
                "login", error=f"לכתובת {identity.email} אין הרשאה לאתר הזה."))
        auth.log_in(identity.email)
        log.info("login: %s from %s", identity.email, request.remote_addr)
        return redirect(auth.safe_next(nxt, url_for("home")))

    @app.post("/logout")
    def logout():
        auth.log_out()
        return redirect(url_for("login"))

    return app
