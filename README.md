# quiz

A small web site for studying: teaching material organized as a tree (parts,
chapters, sub-chapters, ...) with **sections** at the bottom. In each section
the student can **learn** (read the material) or take a **quiz**: the
section's multiple-choice questions one at a time, in random order, with the
right answer shown after every mistake, and a score at the end. Every quiz and
every answer is kept, so earlier scores are shown, and a quiz left in the
middle can be continued or started again from scratch.

The user interface is in Hebrew, right to left. Students sign in with Google
on the server; locally there is no sign-in.

See [INSTALL.md](INSTALL.md) to put it on a server, and [PLAN.md](PLAN.md)
for the design, the decisions behind it, and what is still open.


## Running it locally

Once, to set up:

```sh
cd ~/quiz
python3 -m venv .venv && .venv/bin/pip install -e '.[test]'
.venv/bin/quiz init
```

`init` writes `./config.toml`, which says to take the content from
`./content/`, and creates the database in `./state/`. Both are ignored by git.

Then, each time:

```sh
.venv/bin/quiz serve           # http://127.0.0.1:5080/
```

Locally there is **no login**: everything opens directly, and all quizzes
belong to one student, "local". That is safe because the server listens only
on this machine (127.0.0.1). Stop it with Ctrl-C. `--port N` picks another
port. To forget all scores, stop the server and delete `state/`.

To try it from a phone on the same Wi-Fi, `quiz serve --bind 0.0.0.0
--insecure`, and open `http://<this computer's address>:5080/` on the phone.
`--insecure` is required because anyone on the network could then use it; do
that at home only.


## Writing content

Everything the student sees is in plain files under `content/` (or wherever
`content_dir` in `config.toml` points). Changes show up at the next reload of
the page, without restarting anything, and a mistake in a file shows its name
and what is wrong, in the browser and with `quiz check`. `quiz check` also
lists the whole tree.

```
content/
  index.toml                  title = "..."           the course's title
  index.md                    optional: a few words under the title
  01-numbers/                 a level (a chapter)
    index.toml                title = "..."
    index.md                  optional
    01-adding.toml            a section: its title and questions
    01-adding.md              optional: the section's learning material
    02-fractions/             a deeper level, as deep as needed
      index.toml
      01-halves.toml
      01-halves.md
  02-world/
    ...
```

- Every **directory** is a level, and needs an `index.toml` with its `title`.
  A directory may hold sections and deeper directories side by side, so one
  chapter can have sub-chapters while the next goes straight to its sections.
- Every other **`.toml` file** is a section, the lowest level, where the
  learning material and the quiz are. The `.md` file with the same name, if
  any, is its learning material, in
  [Markdown](https://www.markdownguide.org/basic-syntax/) (tables work too).
- The **number** at the front of a name only sets the order (by its value, so
  `10-` comes after `2-`). The rest of the name — lowercase English letters,
  digits and dashes — is the permanent identity under which the students'
  scores are kept, and appears in the address bar. Renumber freely, but do not
  rename once students have used a section.

A section's `.toml`:

```toml
title = "חיבור"

[[questions]]
question = "כמה זה `7 + 8`?"
answer   = "15"                       # the right answer
wrong    = ["14", "16", "78"]         # one or more wrong ones
explain  = "`7 + 3 = 10`, ועוד 5."    # optional: shown after answering

[[questions]]
question = "..."
answer   = "..."
wrong    = ["...", "..."]
```

The answers are shown in a random order, so the right one is simply the one
called `answer`.

**Formulas go in backticks**, `` `10 - 3` ``, in questions, answers,
explanations and the Markdown alike. On a right-to-left page the browser shows
a bare `10 - 3` as `3 - 10`; in backticks it reads left to right.

A question is identified by its text: fixing a typo in a question makes it a
new question as far as the history of mistakes goes. A question deleted in the
middle of someone's quiz is skipped.

The content in this repository is a small example, to be replaced by the real
material. This repository is public, and so is anything put in `content/`.


## The URLs

All relative to where the site lives (`/quiz/...` on the server).

| URL | what |
|---|---|
| `/` | the whole course, with the score of the last quiz in each section |
| `/s/<path>` | a section, such as `/s/numbers/adding`: learn, quiz (or continue the unfinished one, or start again), earlier scores |
| `/learn/<path>` | the section's learning material |
| `/start/<path>` | (POST) a new quiz, from the beginning |
| `/a/<n>` | quiz number n: its current question, or its score and mistakes once finished |
| `/a/<n>/<k>` | after answering question k: right or wrong, the right answer, the explanation |
| `/login`, `/auth/google`, `/auth/google/callback`, `/logout` | Google sign-in |
| `/healthz` | answers "ok"; for checking the service is up |


## Tests

```sh
.venv/bin/python -m pytest -q
```

They also check that the content in `content/` is valid.
