"""Command line: ``quiz init``, ``quiz serve``, ``quiz check``."""

# Copyright (C) 2026 Nadav Har'El
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from . import config, content, db


def _load(args) -> config.Config:
    path = config.find_config(args.config)
    if path is None:
        sys.exit("quiz: no config.toml found. Run `quiz init` first, "
                 "or set QUIZ_CONFIG.")
    try:
        return config.load(path)
    except config.ConfigError as e:
        sys.exit(f"quiz: {e}")


def cmd_init(args) -> None:
    path = Path(args.config or "config.toml")
    if path.exists():
        sys.exit(f"quiz: {path} already exists; not overwriting it")
    state_dir = Path(args.state_dir).expanduser().resolve()
    content_dir = Path(args.content_dir).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(config.TEMPLATE.format(state_dir=state_dir, content_dir=content_dir),
                    encoding="utf-8")
    cfg = config.load(path)
    db.init(cfg.db_path)
    print(f"wrote {path}; database in {cfg.db_path}; content from {cfg.content_dir}")


def cmd_serve(args) -> None:
    from .web import create_app

    cfg = _load(args)
    host = args.bind
    loopback = host in ("127.0.0.1", "localhost", "::1")
    if not loopback and not args.login and not args.insecure:
        sys.exit(f"quiz: refusing to serve without a login on {host}; anyone on "
                 f"the network could reach it. Add --login, or --insecure if this "
                 f"network is yours alone (e.g. to try it from a phone at home).")
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    app = create_app(cfg, require_login=args.login)
    print(f"http://{host}:{args.port}{cfg.prefix}/"
          + ("" if args.login else "   (no login)"))
    app.run(host=host, port=args.port, debug=args.debug, threaded=True)


def cmd_check(args) -> None:
    cfg = _load(args)
    try:
        course = content.load(cfg.content_dir)
    except content.ContentError as e:
        sys.exit(f"quiz: {e}")
    sections = course.sections()
    print(f"{course.title}: {len(sections)} sections, "
          f"{sum(len(s.questions) for s in sections)} questions")
    _print_level(course.root, "  ")


def _print_level(level: content.Level, indent: str) -> None:
    for c in level.children:
        if isinstance(c, content.Level):
            print(f"{indent}{c.path[-1]}/  {c.title}")
            _print_level(c, indent + "  ")
        else:
            learn = "learning material + " if c.learn_html else ""
            print(f"{indent}{c.path[-1]}  {c.title}  ({learn}{len(c.questions)} questions)")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="quiz")
    p.add_argument("--config", help="config.toml (default: search, see README)")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("init", help="write a config.toml and create the database")
    pi.add_argument("--state-dir", default="state",
                    help="where the database and secret key go (default: ./state)")
    pi.add_argument("--content-dir", default="content",
                    help="the chapters and questions (default: ./content)")
    pi.set_defaults(fn=cmd_init)

    ps = sub.add_parser("serve", help="development server")
    ps.add_argument("--bind", default="127.0.0.1")
    ps.add_argument("--port", type=int, default=5080)
    ps.add_argument("--login", action="store_true", help="require Google sign-in")
    ps.add_argument("--insecure", action="store_true",
                    help="allow serving beyond loopback with no login")
    ps.add_argument("--debug", action="store_true")
    ps.set_defaults(fn=cmd_serve)

    pc = sub.add_parser("check", help="read the content and list it, or say what is wrong")
    pc.set_defaults(fn=cmd_check)

    args = p.parse_args(argv)
    try:
        args.fn(args)
        sys.stdout.flush()          # here, not at exit, where it cannot be caught
    except BrokenPipeError:
        # The output went to a pipe that closed early, as `quiz check | head`
        # does: not an error. Point stdout at nothing, so that Python's own
        # flush at exit does not complain again.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


if __name__ == "__main__":
    main()
