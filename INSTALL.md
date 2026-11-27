# Installing on a server

For putting quiz on a public server, under a path such as `/quiz` on a host
name that Apache already serves with TLS and that may run other sites at its
root. To run it on your own machine, ignore all of this and see
[README.md](README.md).

Assumed here: Rocky Linux 9 with python3.12, and an Apache `httpd` already
serving `example.org` over TLS with a certbot certificate, as set up by
[greetings' INSTALL.md](https://github.com/nyh/greetings/blob/main/INSTALL.md)
or [harelphotos' INSTALL.md](https://github.com/nyh/harelphotos/blob/main/INSTALL.md).
`example.org` stands for that host name throughout. No new DNS record or
certificate is needed: the site lives on that host, at `/quiz`.

| what | where |
|---|---|
| the code | `~/quiz`, a git clone plus a venv |
| the course | `~/quiz/course`, uploaded from your own computer (not in git) |
| the config | `/etc/quiz/config.toml` |
| the database, the secret key | `/var/lib/quiz` |
| the service | gunicorn on `127.0.0.1:8097` |


## 1. Code and configuration

```sh
cd ~ && git clone https://github.com/nyh/quiz.git && cd quiz
python3.12 -m venv .venv
.venv/bin/pip install -e .

sudo mkdir -p /etc/quiz /var/lib/quiz
sudo chown $USER: /etc/quiz /var/lib/quiz
.venv/bin/quiz --config /etc/quiz/config.toml init \
    --state-dir /var/lib/quiz --content-dir ~/quiz/course
```

Then edit `/etc/quiz/config.toml`:

```toml
base_url     = "https://example.org/quiz"     # exactly, no trailing slash
behind_proxy = true
students     = ["someone@gmail.com", "..."]   # who may sign in

[google]
enabled       = true
client_id     = "....apps.googleusercontent.com"
client_secret = "..."
```

The course itself (the chapters, sections, learning material and questions)
is not in this repository; `content/` here is only a small example. Copy it
from your own computer, where it is in `~/quiz/course`, leaving out the tools
that made it:

```sh
# on your computer, with SERVER the server's ssh name:
rsync -a --delete --exclude _tools ~/quiz/course/ SERVER:quiz/course/
```

Then, on the server, `.venv/bin/quiz --config /etc/quiz/config.toml check`
lists the course, or says what is wrong with it.

The path in `base_url` is where the site lives on the host; the application
takes its links from it. `behind_proxy = true` makes it believe Apache about
the student's address and that the connection is https.


## 2. Google sign-in

Reuse the Google OAuth client of the site that already runs on this host: the
same `client_id` and `client_secret` as in its config. In
<https://console.cloud.google.com/> → **APIs & Services → Credentials** → that
OAuth client, add one more:

- Authorized redirect URI: `https://example.org/quiz/auth/google/callback`

and save. (The JavaScript origin, `https://example.org`, is already there.) It
can take a few minutes for Google to accept the new address; until then
sign-in fails with `redirect_uri_mismatch`.

The two sites' sign-ins stay separate: each has its own cookie, its own list
of who may sign in, and its own secret key.


## 3. The service

Edit `User=`, `Group=` and the path in `ExecStart=` in `contrib/quiz.service`
to match your account, then:

```sh
sudo cp contrib/quiz.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now quiz
curl -s http://127.0.0.1:8097/quiz/healthz        # expect: ok
```

If it does not say `ok`, `journalctl -u quiz -n 30` says why.


## 4. Apache

Paste the two proxy lines from `contrib/quiz-apache.conf` into the host's
existing `<VirtualHost *:443>` (for a host set up by greetings,
`/etc/httpd/conf.d/greetings.conf`), **above** its `ProxyPass /` line, then:

```sh
sudo apachectl configtest && sudo systemctl reload httpd
```

Check from anywhere:

```sh
curl -sI https://example.org/quiz/ | grep -i ^location     # .../quiz/login?next=...
curl -sI https://example.org/ | head -1                    # the other site, unchanged
```

Then sign in at `https://example.org/quiz/` with a Google address from
`students`.


## Updating

```sh
cd ~/quiz && git pull
.venv/bin/pip install -e .          # only needed if pyproject.toml changed
sudo systemctl restart quiz         # only needed if the code changed
```

A changed course: the same `rsync` as in step 1, from your computer. Changes
to the course alone show up without a restart: the site notices the changed
files at the next page load. A restart loses nothing; quizzes in
progress and sign-ins survive it.


## Backup

Everything the students did is in `/var/lib/quiz/quiz.sqlite`. To copy it
safely while the site is running:

```sh
python3 -c 'import sqlite3; sqlite3.connect("/var/lib/quiz/quiz.sqlite").backup(sqlite3.connect("quiz-backup.sqlite"))'
```
