# Copyright (C) 2026 Nadav Har'El
# SPDX-License-Identifier: AGPL-3.0-or-later

import os
from pathlib import Path

import pytest
from conftest import make_content, write

from quiz import content

REPO_CONTENT = Path(__file__).parent.parent / 'content'


def test_repository_content_is_valid():
    assert content.load(REPO_CONTENT).sections()


def test_tree_of_mixed_depth(tmp_path):
    c = content.load(make_content(tmp_path))
    assert c.title == 'קורס'
    assert [x.path for x in c.root.children] == [('numbers',), ('world',)]
    world = c.root.children[1]
    assert [x.path for x in world.children] == [('world', 'capitals'), ('world', 'empty')]
    s = c.section('world/capitals/europe')
    assert s.title == 'אירופה'
    assert [lv.title for lv in c.trail(s)] == ['העולם', 'בירות']
    assert [x.key for x in c.sections()] == [
        'numbers/adding', 'world/capitals/europe', 'world/empty']
    assert c.section('world/capitals') is None


def test_learning_material_is_markdown(tmp_path):
    c = content.load(make_content(tmp_path))
    assert '<strong>מודגשת</strong>' in c.section('numbers/adding').learn_html
    assert c.section('world/empty').learn_html == ''


def test_order_is_by_number_not_name(tmp_path):
    write(tmp_path, 'index.toml', 'title = "x"\n')
    for name in ('10-ten', '2-two', 'last', '1-one'):
        write(tmp_path, f'{name}.toml', f'title = "{name}"\n')
    c = content.load(tmp_path)
    assert [x.key for x in c.root.children] == ['one', 'two', 'ten', 'last']


def test_choices_keep_their_order_for_one_quiz(tmp_path):
    q = content.load(make_content(tmp_path)).section('numbers/adding').questions[0]
    assert sorted(q.choices('seed')) == sorted(['4', '3', '5'])
    assert q.choices('seed') == q.choices('seed')
    assert len({tuple(q.choices(str(i))) for i in range(30)}) > 1


def test_question_id_ignores_spacing():
    assert content.question_id('a  b\n') == content.question_id('a b')


@pytest.mark.parametrize('rel, text, message', [
    ('01-Bad.toml', 'title = "x"\n', 'lowercase'),
    ('01-a.toml', 'name = "x"\n', 'unknown keys'),
    ('01-a.toml', 'title = ""\n', 'title is missing'),
    ('01-a.toml', 'title = "x"\n[[questions]]\nquestion = "q"\nanswer = "a"\nwrong = []\n',
     'wrong must be'),
    ('01-a.toml', 'title = "x"\n[[questions]]\nquestion = "q"\nanswer = "a"\nwrong = ["a"]\n',
     'same answer appears twice'),
    ('01-a.toml', 'title = "x"\n[[questions]]\nquestion = "q"\nanswer = "a"\nwrong = ["b"]\n'
                  '[[questions]]\nquestion = "q"\nanswer = "c"\nwrong = ["d"]\n',
     'questions 1 and 2 are the same'),
    ('01-a.toml', 'title = "x"\n[[questions]]\nquestion = "q"\nwrong = ["b"]\n',
     'answer is missing'),
    ('01-a.md', 'text', 'no 01-a.toml beside it'),
    ('notes.txt', 'text', 'not a directory'),
    ('01-a.toml', 'title = [', 'index'),
])
def test_mistakes_are_reported(tmp_path, rel, text, message):
    write(tmp_path, 'index.toml', 'title = "x"\n')
    if message == 'index':
        rel, message = 'index.toml', 'index.toml'
    write(tmp_path, rel, text)
    with pytest.raises(content.ContentError, match=message):
        content.load(tmp_path)


def test_two_entries_with_one_name(tmp_path):
    write(tmp_path, 'index.toml', 'title = "x"\n')
    write(tmp_path, '01-a.toml', 'title = "x"\n')
    write(tmp_path, '02-a/index.toml', 'title = "x"\n')
    with pytest.raises(content.ContentError, match='two entries named a'):
        content.load(tmp_path)


def test_level_needs_index(tmp_path):
    write(tmp_path, 'index.toml', 'title = "x"\n')
    write(tmp_path, '01-a/01-b.toml', 'title = "x"\n')
    with pytest.raises(content.ContentError, match='index.toml: missing'):
        content.load(tmp_path)


def test_loader_reads_changes(tmp_path):
    root = make_content(tmp_path)
    loader = content.Loader(root)
    assert loader.get().section('world/empty').title == 'ריק'
    p = root / '02-world' / '02-empty.toml'
    p.write_text('title = "חדש"\n', encoding='utf-8')
    os.utime(p, ns=(1, 1))      # a different mtime even on a coarse clock
    assert loader.get().section('world/empty').title == 'חדש'
    p.write_text('title = [', encoding='utf-8')
    with pytest.raises(content.ContentError):
        loader.get()


def test_number_ranges_are_not_split(tmp_path):
    write(tmp_path, 'index.toml', 'title = "x"\n')
    write(tmp_path, '01-a.toml', 'title = "x"\n')
    write(tmp_path, '01-a.md', 'אימבר (1856-1909) נכתב ב-1878. [קישור](#x-1)\n')
    html = content.load(tmp_path).section('a').learn_html
    assert '(<span class="nowrap">1856-1909</span>)' in html
    assert 'ב-1878' in html and 'href="#x-1"' in html


def test_images_relative_to_their_file(tmp_path):
    write(tmp_path, 'index.toml', 'title = "x"\n')
    write(tmp_path, '01-ch/index.toml', 'title = "x"\n')
    write(tmp_path, '01-ch/01-a.toml', 'title = "x"\n')
    write(tmp_path, '01-ch/01-a.md', '![רובה](_media/r.png)\n\n![](https://example.org/x.png)\n\n'
                                     '![](_media/p.png){: .left}\n')
    html = content.load(tmp_path).section('ch/a').learn_html
    assert '<a class="figure" href="media:01-ch/_media/r.png"' in html
    assert '<a class="figure left" href="media:01-ch/_media/p.png"' in html
    assert 'src="media:01-ch/_media/r.png"' in html
    assert 'src="https://example.org/x.png"' in html
    write(tmp_path, '01-ch/01-a.md', '![](../../outside.png)\n')
    with pytest.raises(content.ContentError, match='outside the content directory'):
        content.load(tmp_path)


def test_questions_about_images(tmp_path):
    write(tmp_path, 'index.toml', 'title = "x"\n')
    write(tmp_path, '01-a/index.toml', 'title = "x"\n')
    write(tmp_path, '01-a/_media/one.svg', '<svg/>')
    write(tmp_path, '01-a/_media/two.svg', '<svg/>')
    write(tmp_path, '01-a/01-b.toml', '''\
        title = "x"
        [[questions]]
        question = "איזה מקום?"
        answer = "אחד"
        wrong = ["שתיים"]
        image = "_media/one.svg"
        [[questions]]
        question = "איזה מקום?"
        answer = "שתיים"
        wrong = ["אחד"]
        image = "_media/two.svg"
    ''')
    q1, q2 = content.load(tmp_path).section('a/b').questions
    # Check that the image is relative to the content directory.
    assert (q1.image, q2.image) == ('01-a/_media/one.svg', '01-a/_media/two.svg')
    # Check that the same text about different images is two questions.
    assert q1.id != q2.id


@pytest.mark.parametrize('image, message', [
    ('_media/none.svg', 'no image'),
    ('../../x.svg', 'outside the content directory'),
])
def test_bad_question_image(tmp_path, image, message):
    write(tmp_path, 'index.toml', 'title = "x"\n')
    write(tmp_path, '01-a.toml', 'title = "x"\n[[questions]]\nquestion = "q"\nanswer = "a"\n'
                                 f'wrong = ["b"]\nimage = "{image}"\n')
    with pytest.raises(content.ContentError, match=message):
        content.load(tmp_path)


def test_timelines_gather_the_events_below(tmp_path):
    write(tmp_path, 'index.toml', 'title = "x"\n')
    write(tmp_path, '01-a/index.toml', 'title = "x"\n')
    write(tmp_path, '01-a/01-s.toml', 'title = "x"\n')
    write(tmp_path, '01-a/timeline.toml', '''\
        [[events]]
        date = "1967-06-05"
        end = "1967-06-10"
        title = "six days"
        text = "**six**"
        link = "s"
        [[events]]
        date = "-586"
        title = "destruction"
    ''')
    write(tmp_path, 'timeline.toml', '''\
        title = "my timeline"
        [[events]]
        date = "1948-05"
        title = "state"
        link = "/a"
    ''')
    c = content.load(tmp_path)
    # Check that a level's timeline has the events of the levels below it, by date.
    assert [e.title for e in c.timeline(c.root)] == ['destruction', 'state', 'six days']
    assert [e.title for e in c.timeline(c.level('a'))] == ['destruction', 'six days']
    # Check the links: from the level of the timeline, or from the top.
    assert [e.link for e in c.timeline(c.root)] == ['', 'a', 'a/s']
    # Check how dates are written (a range of days isolated left to right).
    assert [e.when for e in c.timeline(c.root)] == [
        '586 לפנה"ס', 'מאי 1948', '⁦5–10⁩ ביוני 1967']
    assert c.timeline(c.root)[2].html == '<p><strong>six</strong></p>'
    assert c.timeline_title(c.root) == 'my timeline'
    assert c.timeline_title(c.level('a')) == 'ציר זמן'
    # Check that timeline.toml is not taken for a section.
    assert [s.key for s in c.sections()] == ['a/s']


@pytest.mark.parametrize('event, message', [
    ('date = "1967-6"\ntitle = "x"', 'a date is written like'),
    ('date = "1967-06"\nend = "1966"\ntitle = "x"', 'ends before it begins'),
    ('date = "1967"\ntitle = "x"\nlink = "none"', 'no section or level none'),
    ('date = "1967"\ntitle = "x"\nwhen = "x"', 'unknown keys'),
])
def test_bad_timeline(tmp_path, event, message):
    write(tmp_path, 'index.toml', 'title = "x"\n')
    write(tmp_path, 'timeline.toml', f'[[events]]\n{event}\n')
    with pytest.raises(content.ContentError, match=message):
        content.load(tmp_path)
