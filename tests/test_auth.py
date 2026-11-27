# Copyright (C) 2026 Nadav Har'El
# SPDX-License-Identifier: AGPL-3.0-or-later

import re

import pytest
from conftest import make_cfg

from quiz import auth, google_auth
from quiz.config import ConfigError
from quiz.google_auth import Identity
from quiz.web import create_app

SITE = 'https://example.org/quiz'


@pytest.fixture
def site(tmp_path):
    cfg = make_cfg(tmp_path, base_url=SITE,
                   google={'enabled': True, 'client_id': 'id', 'client_secret': 's'})
    app = create_app(cfg, require_login=True)
    app.testing = True
    return app


def sign_in(monkeypatch, client, email):
    monkeypatch.setattr(google_auth, 'complete',
                        lambda cfg, session, code, state: (Identity(email, '1'), ''))
    return client.get('/quiz/auth/google/callback?code=c&state=s')


def test_everything_needs_sign_in(site):
    c = site.test_client()
    for path in ('/quiz/', '/quiz/s/numbers/adding', '/quiz/a/1', '/quiz/media/x.png'):
        r = c.get(path)
        assert r.status_code == 302
        assert r.headers['Location'].startswith('/quiz/login?next=/quiz/')
    assert c.get('/quiz/healthz').status_code == 200


def test_login_page_and_google_redirect(site):
    c = site.test_client()
    assert 'כניסה עם Google' in c.get('/quiz/login').get_data(as_text=True)
    r = c.get('/quiz/auth/google?next=/quiz/s/numbers/adding')
    assert 'redirect_uri=https%3A%2F%2Fexample.org%2Fquiz%2Fauth%2Fgoogle%2Fcallback' \
        in r.headers['Location']


def test_student_signs_in(site, monkeypatch):
    c = site.test_client()
    r = sign_in(monkeypatch, c, 'Kid@Example.com')
    assert r.headers['Location'] == '/quiz/'
    html = c.get('/quiz/').get_data(as_text=True)
    assert 'kid@example.com' in html and 'href="/quiz/s/numbers/adding"' in html
    c.post('/quiz/logout')
    assert c.get('/quiz/').status_code == 302


def test_stranger_is_refused(site, monkeypatch):
    c = site.test_client()
    r = sign_in(monkeypatch, c, 'other@example.com')
    assert '/quiz/login?error=' in r.headers['Location']
    assert c.get('/quiz/').status_code == 302


def test_quiz_belongs_to_its_student(tmp_path, monkeypatch):
    cfg = make_cfg(tmp_path, base_url=SITE, students=['a@x.org', 'b@x.org'],
                   google={'enabled': True, 'client_id': 'id', 'client_secret': 's'})
    app = create_app(cfg, require_login=True)
    a, b = app.test_client(), app.test_client()
    sign_in(monkeypatch, a, 'a@x.org')
    sign_in(monkeypatch, b, 'b@x.org')
    html = a.get('/quiz/s/numbers/adding').get_data(as_text=True)
    tok = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
    loc = a.post('/quiz/start/numbers/adding', data={'csrf': tok}).headers['Location']
    assert a.get(loc).status_code == 200
    assert b.get(loc).status_code == 404


def test_site_under_a_path(site):
    c = site.test_client()
    r = c.get('/quiz?x=1')
    assert r.status_code == 308 and r.headers['Location'] == '/quiz/?x=1'
    assert c.get('/other').status_code == 404
    assert c.get('/quizzes').status_code == 404
    # Starting a sign-in is the first thing that puts something in the session.
    r = c.get('/quiz/auth/google')
    cookie = r.headers['Set-Cookie']
    assert 'quiz_session=' in cookie and 'Path=/quiz/' in cookie and 'Secure' in cookie


def test_safe_next():
    assert auth.safe_next('/quiz/s/a', '/d') == '/quiz/s/a'
    for bad in ('https://evil.org/', '//evil.org/', '/\\evil.org', None, ''):
        assert auth.safe_next(bad, '/d') == '/d'


@pytest.mark.parametrize('url', ['example.org', 'https://example.org/', 'https://example.org/quiz/',
                                 'ftp://example.org', 'https://example.org/q?x=1'])
def test_bad_base_url(tmp_path, url):
    with pytest.raises(ConfigError):
        make_cfg(tmp_path, base_url=url)
