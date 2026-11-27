# quiz — plan

Teaching software: textual material organized as a tree, with a set of
multiple-choice questions for each section at the bottom of the tree. The user
interface is in Hebrew, right to left.

## What it does

- The student sees the whole course: its levels (two to four deep, and not
  necessarily the same depth everywhere) and the sections at the bottom.
- In a section the student can **learn** (read the material) or take the
  **quiz**.
- A quiz asks every question of the section once, one at a time, in random
  order, with the answers in random order too. After each answer the student
  is told at once whether it was right, and if not, which answer was right
  (and an explanation, if the question has one). At the end: the score, and
  the list of mistakes.
- Every quiz and every answer is kept. The section page shows the earlier
  scores; the course page shows the last score of each section.
- A quiz left in the middle is continued from where it stopped, from any
  browser. The student can also start a new quiz from scratch at any time,
  which abandons the unfinished one.

## Technology

Same as greetings and harelphotos, so the server already has everything:

- **Python ≥ 3.11 + Flask**, run by **gunicorn** under **systemd**, behind the
  existing **Apache**. Locally, `quiz serve` on `127.0.0.1:5080` with no login.
- **SQLite** for the students' quizzes and answers.
- **Google sign-in** copied from greetings (authorization-code flow, scopes
  `openid email` only), with an allowlist, `students`, in the config.
- **Markdown** (Python-Markdown) for the learning material.
- **No JavaScript.** Each answer is a button in a plain form; the feedback is a
  page of its own. A quiz's state is on the server, not in the browser.

### Under a path on a shared host

The site lives at `https://<host>/quiz`, beside another site at the root of
the same host, so it shares its host name, certificate and Google client.
`base_url` in the config includes the path; a small WSGI middleware moves the
`/quiz` prefix into `SCRIPT_NAME`, so every link Flask makes includes it.
Apache needs only a `ProxyPassMatch` line above the other site's `ProxyPass /`.
The session cookie has its own name and `Path=/quiz/`, so the two sites never
see each other's cookies. The Google client gets one more redirect URI.

## Content

Plain files in a directory (`content_dir`), in the repository for now:
directories are levels (`index.toml` holds the title, `index.md` an optional
introduction), and each other `.toml` file is a section with its questions,
with its learning material in the `.md` file of the same name. See "Writing
content" in README.md.

- A question has `question`, `answer` (the right one), `wrong` (a list) and an
  optional `explain`. Naming the right answer, rather than numbering choices,
  is the least error-prone to write, and the order is random anyway.
- Identities are names, not numbers: `01-adding.toml` is the section `adding`,
  so reordering never loses scores. A question's identity is a hash of its
  text.
- Formulas in backticks read left to right, in questions and answers as in the
  Markdown; otherwise the browser's bidi algorithm reverses `10 - 3` on a
  right-to-left page.
- The content is reread whenever a file changes, so writing it is: edit, reload
  the page.

## Data

```sql
attempts(id, student, section, seed, questions, started_at, finished_at, abandoned_at)
answers(attempt_id, pos, question_id, question, chosen, answer, correct, answered_at)
```

`questions` is the order chosen at the start (JSON); `seed` fixes the order of
each question's choices, so a reload shows the same page. Each answer keeps a
copy of the question and of the right answer as they were, so the history stays
readable after the content changes.

## Decisions (2026-11-27)

- A separate project and public repository, hosted under `/quiz` on the host of
  greetings, sharing its Google client.
- Students sign in with Google; only addresses in `students` may.
- The tree may have any depth; quizzes are only on the sections at the bottom.
- The repository holds no host names or personal details: placeholders
  (`example.org`) only, the real values in the server's config.

## Still open

1. The content itself, and with it its subject: will it need images, math
   notation beyond backticks, or audio?
2. How to show and use the history of scores and mistakes: for example a quiz
   of only the questions answered wrong before, or a page of the questions
   that are wrong most often.
3. Whether some content should be visible without signing in.
4. Whether someone other than the students (a parent, a teacher) should see
   their progress.
