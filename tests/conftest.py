# Copyright (C) 2026 Nadav Har'El
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
import textwrap
from pathlib import Path

import pytest

from quiz import config
from quiz.web import create_app


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text), encoding='utf-8')


def make_content(root: Path) -> Path:
    """A course three levels deep in one place and two in another."""
    write(root, 'index.toml', 'title = "קורס"\n')
    write(root, '01-numbers/index.toml', 'title = "מספרים"\n')
    write(root, '01-numbers/01-adding.toml', '''\
        title = "חיבור"

        [[questions]]
        question = "2 + 2?"
        answer = "4"
        wrong = ["3", "5"]
        explain = "שתיים ועוד שתיים"

        [[questions]]
        question = "1 + 1?"
        answer = "2"
        wrong = ["1", "3"]

        [[questions]]
        question = "3 + 3?"
        answer = "6"
        wrong = ["5", "7"]
        ''')
    write(root, '01-numbers/01-adding.md', '## חומר\n\nשורה **מודגשת**\n')
    write(root, '02-world/index.toml', 'title = "העולם"\n')
    write(root, '02-world/01-capitals/index.toml', 'title = "בירות"\n')
    write(root, '02-world/01-capitals/01-europe.toml', '''\
        title = "אירופה"

        [[questions]]
        question = "בירת צרפת?"
        answer = "פריז"
        wrong = ["ליון"]
        ''')
    write(root, '02-world/02-empty.toml', 'title = "ריק"\n')
    return root


def make_cfg(tmp_path, **kw):
    raw = {'state_dir': str(tmp_path / 'state'),
           'content_dir': str(make_content(tmp_path / 'content')),
           'students': ['kid@example.com']}
    raw.update(kw)
    return config.from_dict(raw)


@pytest.fixture
def cfg(tmp_path):
    return make_cfg(tmp_path)


@pytest.fixture
def app(cfg):
    a = create_app(cfg, require_login=False)
    a.testing = True
    return a


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client, path='/s/numbers/adding'):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)
