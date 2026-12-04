# Copyright (C) 2026 Nadav Har'El
# SPDX-License-Identifier: AGPL-3.0-or-later

import os
import re

from conftest import csrf

from quiz import content, db


def start(client, key='numbers/adding'):
    r = client.post(f'/start/{key}', data={'csrf': csrf(client)})
    assert r.status_code == 302
    return int(re.search(r'/a/(\d+)$', r.headers['Location']).group(1))


def current(client, aid):
    """The question on screen, and its choices in the order shown."""
    html = client.get(f'/a/{aid}').get_data(as_text=True)
    q = re.search(r'<h1 class="question"><bdi>(.*?)</bdi></h1>', html).group(1)
    choices = re.findall(r'value="(\d+)"><bdi>(.*?)</bdi></button>', html)
    pos = int(re.search(r'name="pos" value="(\d+)"', html).group(1))
    return q, [c for _, c in choices], pos


RIGHT = {'2 + 2?': '4', '1 + 1?': '2', '3 + 3?': '6'}


def answer(client, aid, right: bool):
    q, choices, pos = current(client, aid)
    pick = next(i for i, c in enumerate(choices) if (c == RIGHT[q]) == right)
    r = client.post(f'/a/{aid}', data={'csrf': csrf(client), 'pos': pos, 'choice': pick})
    assert r.status_code == 302 and r.headers['Location'].endswith(f'/a/{aid}/{pos}')
    return q, pos


def test_home_shows_only_the_top_level(client):
    html = client.get('/').get_data(as_text=True)
    assert 'קורס' in html
    assert '1</span> מספרים' in html and 'href="/c/numbers"' in html
    assert '2</span> העולם' in html and 'href="/c/world"' in html
    assert '1 סעיף' in html and '2 סעיפים' in html
    assert 'חיבור' not in html and 'אירופה' not in html


def test_level_page_shows_one_level_down(client):
    html = client.get('/c/world').get_data(as_text=True)
    assert '2.1</span> בירות' in html and 'href="/c/world/capitals"' in html
    assert '2.2</span> ריק' in html and 'href="/s/world/empty"' in html
    assert 'אירופה' not in html
    html = client.get('/c/world/capitals').get_data(as_text=True)
    assert '2.1.1</span> אירופה' in html and 'href="/s/world/capitals/europe"' in html
    # The way back up: every level above is a link.
    assert 'href="/c/world">העולם</a>' in html
    assert client.get('/c/nothing').status_code == 404
    assert client.get('/c/numbers/adding').status_code == 404      # a section


def test_section_crumbs_link_to_levels(client):
    html = client.get('/s/world/capitals/europe').get_data(as_text=True)
    assert 'href="/c/world">העולם</a>' in html
    assert 'href="/c/world/capitals">בירות</a>' in html


def test_section_page(client):
    html = client.get('/s/numbers/adding').get_data(as_text=True)
    assert 'ללמוד את החומר' in html and '3 שאלות' in html
    assert client.get('/s/numbers/nothing').status_code == 404
    assert client.get('/s/numbers').status_code == 404


def test_learn_page(client):
    html = client.get('/learn/numbers/adding').get_data(as_text=True)
    assert '<strong>מודגשת</strong>' in html and 'מספרים' in html
    # A section with no material sends you back to the section page.
    assert client.get('/learn/world/empty').status_code == 302


def test_a_whole_quiz(client, cfg):
    aid = start(client)
    asked = set()
    q, pos = answer(client, aid, right=True)
    asked.add(q)
    html = client.get(f'/a/{aid}/{pos}').get_data(as_text=True)
    assert 'נכון!' in html and 'לשאלה הבאה' in html

    q, pos = answer(client, aid, right=False)
    asked.add(q)
    html = client.get(f'/a/{aid}/{pos}').get_data(as_text=True)
    assert 'טעות. התשובה הנכונה: <bdi>' + RIGHT[q] in html
    assert 'התשובה שנבחרה' in html

    q, pos = answer(client, aid, right=True)
    asked.add(q)
    assert asked == set(RIGHT)              # each question once
    html = client.get(f'/a/{aid}/{pos}').get_data(as_text=True)
    assert 'לציון' in html

    html = client.get(f'/a/{aid}').get_data(as_text=True)
    assert 'הציון: 2 מתוך 3' in html and '67%' in html
    assert 'הטעויות במבחן הזה' in html

    a = db.get(db.connect(cfg.db_path), aid)
    assert a.finished_at and a.right == 2 and a.answered == 3
    assert '2/3' in client.get('/c/numbers').get_data(as_text=True)
    assert 'מבחנים קודמים' in client.get('/s/numbers/adding').get_data(as_text=True)


def test_answer_sent_twice_counts_once(client, cfg):
    aid = start(client)
    _, choices, pos = current(client, aid)
    data = {'csrf': csrf(client), 'pos': pos, 'choice': 0}
    client.post(f'/a/{aid}', data=data)
    r = client.post(f'/a/{aid}', data={**data, 'choice': 1})
    assert r.headers['Location'].endswith(f'/a/{aid}/0')
    assert db.get(db.connect(cfg.db_path), aid).answered == 1


def test_bad_choice(client):
    aid = start(client)
    assert client.post(f'/a/{aid}', data={'csrf': csrf(client), 'pos': 0,
                                          'choice': 9}).status_code == 400


def test_answer_needs_csrf(client, cfg):
    aid = start(client)
    assert client.post(f'/a/{aid}', data={'csrf': 'x', 'pos': 0,
                                          'choice': 0}).status_code == 400
    assert client.post('/start/numbers/adding', data={'csrf': 'x'}).status_code == 400
    assert db.get(db.connect(cfg.db_path), aid).answered == 0


def test_continue_or_start_from_scratch(client, cfg):
    aid = start(client)
    answer(client, aid, right=True)
    html = client.get('/s/numbers/adding').get_data(as_text=True)
    assert 'להמשיך את המבחן' in html and 'שאלה 2 מתוך 3' in html
    assert f'/a/{aid}"' in html
    new = start(client)
    assert new != aid
    conn = db.connect(cfg.db_path)
    assert db.get(conn, aid).abandoned_at
    assert db.open_attempt(conn, 'local', 'numbers/adding').id == new
    # The abandoned quiz cannot be answered any more.
    r = client.get(f'/a/{aid}')
    assert r.headers['Location'].endswith('/s/numbers/adding')


def test_section_without_questions(client):
    html = client.get('/s/world/empty').get_data(as_text=True)
    assert 'עוד אין חומר ואין שאלות' in html
    assert client.post('/start/world/empty',
                       data={'csrf': csrf(client)}).status_code == 302


def test_removed_question_is_skipped(client, cfg):
    aid = start(client)
    q, _, _ = current(client, aid)
    keep = [x for x in RIGHT if x != q]
    p = cfg.content_dir / '01-numbers' / '01-adding.toml'
    p.write_text('title = "חיבור"\n' + ''.join(
        f'[[questions]]\nquestion = "{x}"\nanswer = "{RIGHT[x]}"\nwrong = ["0"]\n'
        for x in keep), encoding='utf-8')
    os.utime(p, ns=(1, 1))
    q2, _, _ = current(client, aid)
    assert q2 in keep
    assert db.get(db.connect(cfg.db_path), aid).total == 2


def test_formulas_in_backticks_read_left_to_right():
    from quiz.web import inline
    assert inline('כמה זה `10 - 3`?') == 'כמה זה <bdi dir="ltr">10 - 3</bdi>?'
    assert inline('`<b>` & <i>') == '<bdi dir="ltr">&lt;b&gt;</bdi> &amp; &lt;i&gt;'
    assert inline('no ` pair') == 'no ` pair'


def test_media_from_the_content_directory(client, cfg):
    d = cfg.content_dir / '01-numbers' / '_media'
    d.mkdir()
    (d / 'x.png').write_bytes(b'\x89PNG fake')
    (cfg.content_dir / '01-numbers' / '01-adding.md').write_text(
        '![](_media/x.png)\n', encoding='utf-8')
    html = client.get('/learn/numbers/adding').get_data(as_text=True)
    assert 'src="/media/01-numbers/_media/x.png"' in html
    r = client.get('/media/01-numbers/_media/x.png')
    assert r.status_code == 200 and r.data == b'\x89PNG fake'
    # Only pictures, and only from inside the content directory.
    assert client.get('/media/01-numbers/01-adding.toml').status_code == 404
    assert client.get('/media/../config.png').status_code == 404
    assert client.get('/media/01-numbers/_media/none.png').status_code == 404


def test_a_quiz_can_be_left(client):
    aid = start(client)
    html = client.get(f'/a/{aid}').get_data(as_text=True)
    assert 'href="/c/numbers">מספרים</a>' in html
    assert 'href="/s/numbers/adding">' in html and 'יציאה מהמבחן' in html
    answer(client, aid, right=True)
    html = client.get(f'/a/{aid}/0').get_data(as_text=True)
    assert 'href="/s/numbers/adding">' in html and 'יציאה מהמבחן' in html


def test_scores_of_latest_quizzes(client):
    # Nothing tried yet: the number of questions.
    assert '3 שאלות' in client.get('/c/numbers').get_data(as_text=True)
    assert 'שאלה אחת' in client.get('/c/world/capitals').get_data(as_text=True)
    # Check that in the middle of a quiz the badge counts the questions
    # answered, out of all (and, on hover, how many answers were right).
    aid = start(client)
    answer(client, aid, right=False)
    html = client.get('/c/numbers').get_data(as_text=True)
    assert 'class="score partial"' in html and '1/3 · 33%' in html
    assert 'נענו (אי-פעם) 1 מתוך 3 שאלות; במבחנים האחרונים 0 תשובות נכונות' in html
    # The levels above add up their sections, quizzed or not.
    html = client.get('/').get_data(as_text=True)
    assert '1/3 · 33%' in html                  # numbers: one section
    assert '1 סעיף' in html
    # Check that starting again before finishing keeps counting the
    # questions answered before.
    aid = start(client)
    html = client.get('/c/numbers').get_data(as_text=True)
    assert 'class="score partial"' in html and '1/3 · 33%' in html
    for right in (True, False, True):
        answer(client, aid, right=right)
    # Check that a finished quiz's badge counts the right answers.
    html = client.get('/c/numbers').get_data(as_text=True)
    assert '2/3 · 67%' in html and 'partial' not in html
    # Check that a section once finished keeps that result while it is
    # quizzed again, until the new quiz is finished.
    aid = start(client)
    answer(client, aid, right=True)
    html = client.get('/c/numbers').get_data(as_text=True)
    assert '2/3 · 67%' in html and 'partial' not in html
    answer(client, aid, right=True)
    answer(client, aid, right=True)
    assert '3/3 · 100%' in client.get('/c/numbers').get_data(as_text=True)


def test_level_total_includes_sections_never_quizzed(client, cfg):
    # A course where one level has two quizzed sections.
    p = cfg.content_dir / '02-world' / '02-empty.toml'
    p.write_text('title = "ריק"\n[[questions]]\nquestion = "q?"\nanswer = "a"\nwrong = ["b"]\n',
                 encoding='utf-8')
    import os
    os.utime(p, ns=(1, 1))
    html = client.get('/').get_data(as_text=True)
    assert '2 שאלות' in html                    # world: 1 + 1, none tried
    tok = csrf(client, '/s/world/empty')
    aid = int(client.post('/start/world/empty', data={'csrf': tok}).headers['Location'].rsplit('/', 1)[1])
    page = client.get(f'/a/{aid}').get_data(as_text=True)
    right = next(i for i, c in enumerate(re.findall(r'<bdi>(.*?)</bdi></button>', page)) if c == 'a')
    client.post(f'/a/{aid}', data={'csrf': tok, 'pos': 0, 'choice': right})
    assert '1/2 · 50%' in client.get('/').get_data(as_text=True)


def test_all_questions_with_answers(client):
    html = client.get('/s/numbers/adding').get_data(as_text=True)
    assert 'href="/questions/numbers/adding"' in html
    html = client.get('/questions/numbers/adding').get_data(as_text=True)
    for q, a in RIGHT.items():
        assert q in html
        assert f'<li class="choice right"><bdi>{a}</bdi>' in html
    assert html.count('class="choice right"') == 3
    assert 'שתיים ועוד שתיים' in html                       # the explanation
    # A section without questions has no such page.
    assert client.get('/questions/world/empty').status_code == 302
    assert client.get('/questions/numbers/nothing').status_code == 404


def test_total_at_the_top_of_a_level(client):
    # Nothing tried yet: no total.
    assert 'class="total"' not in client.get('/').get_data(as_text=True)
    aid = start(client)
    answer(client, aid, right=False)
    html = client.get('/').get_data(as_text=True)
    # Check that the whole course, unfinished, counts the 1 question
    # answered out of the 4 in it, although it was answered wrong.
    assert 'בכל הקורס:' in html and '1/4 · 25%' in html
    assert 'במבחנים האחרונים 0 תשובות נכונות' in html
    html = client.get('/c/numbers').get_data(as_text=True)
    assert 'בפרק כולו:' in html and '1/3 · 33%' in html


def test_level_summary(client, cfg):
    # Without a summary: no button, no page.
    assert 'href="/summary/' not in client.get('/c/numbers').get_data(as_text=True)
    assert client.get('/summary/numbers').status_code == 404
    d = cfg.content_dir / '01-numbers'
    (d / 'summary.md').write_text('<table><tr><td>חיבור</td><td>2+2</td></tr></table>\n', encoding='utf-8')
    (d / 'summary.toml').write_text('title = "הסיכום של התלמיד"\n', encoding='utf-8')
    import os
    os.utime(d / 'summary.md', ns=(1, 1))
    html = client.get('/c/numbers').get_data(as_text=True)
    assert 'href="/summary/numbers">הסיכום של התלמיד</a>' in html
    html = client.get('/summary/numbers').get_data(as_text=True)
    assert '<td>חיבור</td>' in html and 'href="/c/numbers">' in html
    # The two files are the level's own, not sections.
    assert client.get('/s/numbers/summary').status_code == 404
    # A second one, beside the first.
    (d / 'summary-full.md').write_text('**הכול**\n', encoding='utf-8')
    (d / 'summary-full.toml').write_text('title = "סיכום כולל"\n', encoding='utf-8')
    os.utime(d / 'summary-full.md', ns=(2, 2))
    html = client.get('/c/numbers').get_data(as_text=True)
    assert 'href="/summary/numbers">הסיכום של התלמיד</a>' in html
    assert 'href="/summary/numbers?s=full">סיכום כולל</a>' in html
    assert '<strong>הכול</strong>' in client.get('/summary/numbers?s=full').get_data(as_text=True)
    assert client.get('/summary/numbers?s=nothing').status_code == 404


def test_a_question_about_an_image(client, cfg):
    d = cfg.content_dir / '01-numbers'
    (d / '_media').mkdir()
    (d / '_media' / 'm.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    (d / '03-map.toml').write_text(
        'title = "מפה"\n[[questions]]\nquestion = "1 + 1?"\nanswer = "2"\n'
        'wrong = ["3"]\nimage = "_media/m.svg"\n', encoding='utf-8')
    src = 'src="/media/01-numbers/_media/m.svg"'
    aid = start(client, 'numbers/map')
    # Check that the image is shown with the question.
    assert src in client.get(f'/a/{aid}').get_data(as_text=True)
    q, pos = answer(client, aid, right=False)
    # Check that it is shown with the right answer, and with the mistakes.
    assert src in client.get(f'/a/{aid}/{pos}').get_data(as_text=True)
    html = client.get(f'/a/{aid}').get_data(as_text=True)
    assert 'הטעויות במבחן הזה' in html and src in html
    # Check that it is shown among all the questions and answers.
    assert src in client.get('/questions/numbers/map').get_data(as_text=True)
    # Check that an SVG is served, as an image.
    r = client.get('/media/01-numbers/_media/m.svg')
    assert r.status_code == 200 and r.mimetype == 'image/svg+xml'


def test_timeline(client, cfg):
    (cfg.content_dir / '01-numbers' / 'timeline.toml').write_text(
        '[[events]]\ndate = "1967-06-05"\ntitle = "ששת הימים"\nlink = "adding"\n',
        encoding='utf-8')
    # Check that the button is on the level of the timeline and above it.
    assert 'href="/timeline/numbers"' in client.get('/c/numbers').get_data(as_text=True)
    assert 'href="/timeline/"' in client.get('/').get_data(as_text=True)
    assert '/timeline/' not in client.get('/c/world').get_data(as_text=True)
    html = client.get('/timeline/numbers').get_data(as_text=True)
    assert '5 ביוני 1967' in html and 'ששת הימים' in html
    assert 'href="/s/numbers/adding"' in html
    assert client.get('/timeline/').status_code == 200
    # Check that a level without events below it has no timeline.
    assert client.get('/timeline/world').status_code == 404


def test_review_of_answered_questions(client, cfg):
    # Check that before any answer there is no review.
    assert 'action="/review"' not in client.get('/').get_data(as_text=True)
    aid = start(client)
    asked = {answer(client, aid, right=True)[0], answer(client, aid, right=False)[0]}
    score = re.search(r'\d+/\d+ · \d+%', client.get('/c/numbers').get_data(as_text=True)).group()
    home = client.get('/').get_data(as_text=True)
    assert '2 השאלות שכבר נשאלו' in home
    r = client.post('/review', data={'csrf': csrf(client, '/')})
    rid = int(re.search(r'/a/(\d+)$', r.headers['Location']).group(1))
    html = client.get(f'/a/{rid}').get_data(as_text=True)
    # Check that the review says where each question is from, and leads out to the top.
    assert 'שאלה 1 מתוך 2' in html and 'מתוך: 1.1 חיבור' in html
    assert '<a href="/">יציאה מהחזרה</a>' in html
    reviewed = {answer(client, rid, right=False)[0]}
    # Check that the review changed no section's score.
    assert score in client.get('/c/numbers').get_data(as_text=True)
    # Check that a review left in the middle can be continued.
    home = client.get('/').get_data(as_text=True)
    assert 'להמשיך בחזרה' in home and 'שאלה 2 מתוך 2' in home and f'/a/{rid}' in home
    reviewed.add(answer(client, rid, right=True)[0])
    # Check that it asked again exactly the questions answered before.
    assert reviewed == asked
    html = client.get(f'/a/{rid}').get_data(as_text=True)
    assert 'הציון: 1 מתוך 2' in html and 'הטעויות בחזרה הזאת' in html
    assert 'חזרה חדשה' in html and 'חזרה לסעיף' not in html
    assert score in client.get('/c/numbers').get_data(as_text=True)


def test_review_tells_apart_questions_of_two_sections(client, cfg):
    (cfg.content_dir / '01-numbers' / '02-again.toml').write_text(
        'title = "שוב"\n[[questions]]\nquestion = "2 + 2?"\nanswer = "4"\nwrong = ["8"]\n',
        encoding='utf-8')
    for key in ('numbers/adding', 'numbers/again'):
        aid = start(client, key)
        while '2 + 2?' != answer(client, aid, right=True)[0]:
            pass
    # Check that the same question in two sections is two questions to review.
    r = client.post('/review', data={'csrf': csrf(client, '/')})
    rid = int(re.search(r'/a/(\d+)$', r.headers['Location']).group(1))
    qid = content.question_id('2 + 2?')
    assert {f'numbers/adding\t{qid}', f'numbers/again\t{qid}'} <= set(
        db.get(db.connect(cfg.db_path), rid).questions)
