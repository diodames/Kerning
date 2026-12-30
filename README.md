# Kerning

A design and product digest you can read daily, weekly, or monthly. Pulls from
Hacker News, Lobsters, design and product publications, Substack, design-system
release feeds, and links shared on Bluesky. Ranks this calendar month, cuts
yesterday’s best 4 plus the weekly edition and this month, and learns from
what you rate. Weekly is last week on Monday, and this week from Tuesday.

There are two ways to run it.

## Hosted app (per-user)

Each signed-in person has their own Taste and their own Daily, Weekly, and
Monthly digest. Sign-in is a magic link (no passwords). Hosted fetch does not
scrape X.

```bash
python3 -m pip install -r requirements.txt
cp .env.example .env
# In one terminal:
uvicorn app.main:app --reload --port 8000
# In another:
python3 -m app.worker
```

Open <http://127.0.0.1:8000/>. Enter your email. With no `RESEND_API_KEY` the
landing page shows a local sign-in link (also printed in the web process log).

Or with Postgres:

```bash
docker compose up --build
```

If a personal digest cannot be built, the app falls back to live Hacker News
and offers Try again.

### Production (Fly.io)

Phone and desktop share one account once this is on HTTPS with magic-link
mail. Stay on `*.fly.dev` for now. Until you verify a sending domain, Resend
only delivers to the email on the Resend account — enough for you on two
devices.

Sign in on the Mac first. The first signed-in browser uploads localStorage
Taste if the server profile is empty. Then sign in on the phone with the same
email. If the phone goes first with an empty profile, it can overwrite Taste.

```bash
fly auth login
fly postgres create --name kerning-db --region ams
fly postgres attach kerning-db
fly secrets set \
  SECRET_KEY="$(openssl rand -hex 32)" \
  RESEND_API_KEY=re_... \
  MAIL_FROM="Kerning <beth.t@example.com>" \
  APP_ORIGIN=https://kerning.fly.dev
fly deploy
fly scale count worker=1
```

`MAIL_FROM` can stay Resend’s onboarding sender until you own a domain.
Confirm `GET https://kerning.fly.dev/health` and that worker logs show crawl
or cut, not a crash loop.

The worker crawls public sources, cuts each user’s digest in their timezone,
and enqueues a nightly pass at 00:20. Rebuilds from the app are queued; they
do not block the request.

## Local single-user (this Mac)

One `digest.json` on disk, Taste in this browser. No accounts.

```bash
pip install requests feedparser
```

**1. Build the digest (optional)**

```bash
python3 kerning_fetch.py
```

Collects public sources into `data/pool.json` (no ranking), then closes
yesterday in Europe/Prague and writes `digest.json`. Daily is the last
complete calendar day (4 stories). Weekly and Monthly are composed only
from closed days (12 each). Weekly is last week on Monday, and this
Monday–Sunday from Tuesday. Pass `--collect` or `--close` to run one
phase. Pass `--days 7` for the old one-shot rolling window. X is skipped
unless `APIFY_TOKEN` is set.

Opening the app does not recut. The nightly LaunchAgent runs
`kerning_fetch.py --if-stale` and skips when the windows are current.

**2. Open the app**

```bash
python3 kerning_serve.py
```

Then go to <http://127.0.0.1:8000/index.html>.

You need this server, not `python3 -m http.server`, if you want a local
`POST /rebuild`. The reader itself only loads `digest.json`.

**Weekly empty or stuck loading**

Serve with `python3 kerning_serve.py` so `digest.json` is reachable. Plain
`python3 -m http.server` still serves the file; it cannot recut.

Three screens mean different things:

- **Dates without “Last week” / “This week”** — the file is an older pack.
  The app shows those stories at once. Run `python3 kerning_fetch.py` (or
  the LaunchAgent) to close a new day.
- **Vacant** (“Nothing in last week’s digest” on Monday, or this week’s
  from Tuesday) — that pack has no stories. Monthly may still be current.
- **Spinner** (“Opening last week’s digest” on Monday) — must clear as soon
  as `digest.json` loads.

Vacant Weekly on a Monday used to mean the recut targeted the week that had
just started — often empty — and overwrote the closed Monday–Sunday pack.
Monday now keeps last week; this week starts Tuesday.

If a recut hangs:

```bash
ps aux | grep kerning_fetch
```

A lock held too long is `.digest-fetch.lock` in the repo, or
`/tmp/.digest-fetch.lock` if the repo is not writable. The next fetch steals a
lock older than 280 seconds. You can also delete that file and reopen the app.

### Vercel (shared public digest)

<https://www.kerningdigest.com/> is the single-user reader with Taste in the
browser. Opening the page only `GET`s `/api/digest`, which serves
`digest.json` from the repo's `data` branch (edge-cached for ten minutes).

GitHub Actions does the work and commits the results to `data`:

1. **Collect** every two hours (`.github/workflows/collect.yml`) runs
   `kerning_fetch.py --collect` and upserts public sources (no X) into
   `pool.json`.
2. **Close** after Prague midnight (`close.yml`, 23:15 UTC, with 05:15 and
   09:15 UTC catch-ups — GitHub Actions cron often runs hours late) ranks
   yesterday's pool, writes an immutable `days/YYYY-MM-DD.json`, composes
   Weekly/Monthly from closed days, and refreshes `digest.json`.
3. **Digest freshness** (`digest-freshness.yml`, 08:00 and 12:00 UTC) checks
   that Daily's `period_start` is Prague yesterday; if not, it dispatches
   Close for that day so a missed cron self-heals.

Close also backfills any missing day in the Weekly and Monthly windows from
publish dates, so a fresh pool or a missed run never leaves gaps.
If Daily comes out empty, it shows the latest closed day from the past
week. Any edition that is still empty keeps its last non-empty pack.
A repeat close without `force` changes nothing.

`/api/digest` is edge-cached for a couple of minutes only. The site refetches
with a cache-buster when the loaded edition is for the wrong Prague day.

Both workflows share one concurrency group, so pushes to `data` never race.
`vercel.json` turns off deployments for the `data` branch.

This replaced Vercel Blob, whose Hobby allowance (2,000 advanced operations a
month) ran out and suspended the store. The `/api/collect` and `/api/close`
functions still exist for Blob but nothing schedules them.

**Regenerate a closed day**

Run the **Close day** workflow by hand (Actions, Run workflow) with a date and
`force` set to `true`, or locally:

```bash
KERNING_DATA_DIR=path/to/data-checkout python3 kerning_fetch.py --close --date 2026-09-27 --force
```

Each closed day has a `days/YYYY-MM-DD.stats.json` with drop counts
(`prerelease`, `blocklist`, `below_threshold`, `lexicon`, …).

### In-site reader

Kerning follows the system appearance, paper when the system is light and
the dark reading palette when it is dark.

Clicking a story title opens it inside Kerning, in a full-screen reader with
its own top and bottom bars. More like this and Less like this rate the
story as they do on the list, then move on to the next story you haven't
rated; tap the lit button again to undo. Previous and Next (or ←/→ and j/k)
step through the edition as it was when the reader opened, and Save works as
on the list. Esc or Back closes the reader and returns focus to the story.
A `?read=<id>` link opens a story that is in the edition on screen or in
your saved list. Cmd-click and middle-click still open the site itself.

Each story shows one of three ways:

- **Reader view** for free articles: Kerning's type, with the site, date,
  reading time, byline, and TL;DR, and "Read on [site]" at the top and bottom. Aa
  sets text size, column width, and sans or serif. Its theme follows the
  system on Auto, the same as the app; Light and Dark apply only to the
  reader. The choice stays in this browser (`kerning:reader-prefs`). Original swaps in the
  publisher's page where the site allows framing.
- **Original**, framed, when the page doesn't read as an article but the
  site allows framing.
- **Link out** otherwise: a card that opens the site in a new tab, and asks
  "How was it?" when you come back.

In reader view the bars slide away as you scroll down the article. Both
come back when you scroll up about two lines, reach the top or the end, or
move the mouse to the top or bottom edge. On a touch screen, a tap on the
text shows or hides them. A bar that holds keyboard focus stays on screen.
They don't hide in Original, on the link-out and end cards, while text
settings are open, or during the flash after a rating. With reduced motion
they fade instead of sliding.

The browser asks `GET /api/read?id=<id>&v=<READ_VERSION>` which view to use.
It takes a story id, never a URL, so it only fetches stories in the current
digest (picks or candidates). The only query keys allowed are `id` and
optional `v`. Extra keys, duplicate keys, and a `v` other than the current
`READ_VERSION` get a 400 before any digest fetch or TL;DR call, so a changed
query string cannot skip the CDN cache and re-run the paid summary. Unknown
ids get a 404 and malformed ones a 400. Answers are
cached for 5 minutes in the browser and a day at the edge, then served stale
for up to a week while they refresh. Failed fetches are cached for an hour.
The fetch identifies itself as `KerningReader/1.0`, refuses private
addresses (on every redirect too), and stops at 3 MB or 10 seconds.
When the first pass is thin, it tries once more and gathers more of the
page, then uses the page's own article or main if that block is still a
full article. `kerning_serve.py` serves the same route locally. The hosted
app answers it for the signed-in reader's digest. Plain static servers have
no `/api/read`, so every story links out there. The browser adds `v=`
(`READ_VERSION` in `index.html`) to the request; bump it when the answer
gains a field, so answers already cached at the edge are skipped.

**TL;DR.** Reader view opens with a TL;DR of four or five sentences under
the byline, labeled as an AI summary. The server writes it with Claude Haiku
5.5 (`claude-haiku-5-5`, or `KERNING_TLDR_MODEL`) from the article text it
extracted, up to 6,000 words, and sends it in the same `/api/read` answer.
Only reader-view articles get one, so paywalled, opted-out, framed, and
link-out stories never reach the model. Set `ANTHROPIC_API_KEY` in the
Vercel project, in the shell for `kerning_serve.py`, or with `fly secrets set`
for the hosted app. Without the key, or when the model is slow or fails,
articles open as before with no TL;DR. While the key is set, an answer
missing its TL;DR is cached for an hour instead of a day, so a later open
tries again.

The TL;DR memo is an in-process map of 256 entries. That does not survive a
new serverless instance, so a cache miss still calls the model. A durable
cache belongs in a store this project already uses (a Supabase table keyed
by story id and article URL, written with the service role, no client
policies). Pair it with a shared rate limit (Vercel WAF, or a counter in
that same store). Do not add a new vendor for this without deciding first.
Until that exists, `/api/read` still depends on the CDN cache plus the
query-string lock above.

**Publisher policy.** Only free articles show in reader view, and they are
always credited and linked:

- Paywalled stories show the original: Substack paid posts, a `paywall`
  block, or JSON-LD with `isAccessibleForFree: false`.
- `noarchive` in `X-Robots-Tag` or the robots meta tag opts a page out, and
  so does a domain under `reader_skip` in `kerning_lib/quality.json`. Add a
  domain there when a publisher asks to be left out.
- Framing follows the site's `frame-ancestors` and `X-Frame-Options` headers.
- Images load from the publisher's own URLs. Videos and demos (YouTube,
  Vimeo, Loom, CodePen, Figma) become links.
- Pages with fewer than 150 words of article text show the original or link
  out.

**Safety.** The server keeps only allowlisted tags and attributes (nh3). The
browser then rebuilds the article node by node and never sets `innerHTML`,
because the sync session lives in `localStorage`. Links open in a new tab
with `noopener`.

**Rollout.** `READER_OPEN` in `index.html` turns the reader on for everyone.
Set it to `false` to keep it behind `?beta=reader`, which turns it on in one
browser (`kerning:beta-reader`).

Test the reader with `python3 -m unittest tests.test_reader tests.test_tldr`
(server) and `node --test tests/*.mjs` (browser helpers).

### Profiles and sync

**Your own ranking.** Each closed day keeps its top 30 `candidates` next to
the 4 published picks. Every edition in `digest.json` carries candidates too
(Daily 30, Weekly 60, Monthly 100). Once you rate stories or add people and
articles on Taste, the browser reranks those candidates by your learned
weights (published score + 2 × taste) with the same per-domain and
per-source caps as the close, and shows as many as the edition publishes.
Without any taste the published picks show unchanged. Days closed before
candidates existed offer only their picks.

**Sync across devices** is optional and free on Supabase. Signed out, the
profile stays in this browser as before. Signed in with an emailed link, the
browser pulls the stored profile, merges it with the local one, and pushes
the result back when it changes. It syncs on load, one second after an
edit, and when the tab comes back into view.

Merging works per entry, so two devices editing at once never overwrite
each other. Every rating, saved story, person, resource, and article
carries `mt`, the time it last changed. Removing one writes a tombstone in
`deleted`. The newer entry wins unless a newer tombstone removed it.
Tombstones expire after 90 days. Catalog defaults start at `mt` 0, so a
fresh device seeding them never revives one you deleted. Learned weights are
not stored; each browser rebuilds them after a merge. The logic lives in
`merge.js`, the ranking in `taste.js`; test both with `node --test tests/*.mjs`.

Setup:

1. Create a free project at [supabase.com](https://supabase.com).
2. Authentication → Sign In / Providers: keep Email on (magic link). Under
   URL Configuration set Site URL to `https://www.kerningdigest.com` and add
   `http://localhost:8000/**` to Redirect URLs.
3. SQL editor:

   ```sql
   create table public.profiles (
     user_id uuid primary key references auth.users on delete cascade,
     data jsonb not null default '{}'::jsonb,
     updated_at timestamptz not null default now()
   );
   alter table public.profiles enable row level security;
   create policy "own profile" on public.profiles
     for all using (auth.uid() = user_id) with check (auth.uid() = user_id);
   ```

4. Project Settings → API: copy the Project URL and the anon public key into
   `SUPABASE_URL` and `SUPABASE_ANON_KEY` in `index.html`. Both are meant to
   be public; row-level security keeps each profile readable only by its
   owner. With either left empty, the Sync button stays hidden.

Free-plan limits: a project pauses after a week without requests (resume it
from the dashboard; profiles are kept), and the built-in mailer sends only a
few sign-in emails an hour. Add custom SMTP under Authentication if that
gets in the way.

**Account page.** The Sign in tab becomes Account once you're signed in. It
shows what's synced, the last sync time, Sync now, the weekly email
checkbox, and Delete synced data. Delete removes
the `profiles` and `email_prefs` rows and signs out; this browser keeps its
copy. The Supabase login itself stays, because deleting a user needs the
service_role key, which never goes in the browser. Remove it from
Authentication → Users if asked.

### Weekly email

An opt-in email of the last seven closed days, ranked by the reader's
synced taste (the same `taste.js` the site uses), plus design jobs with
`posted_at` in that same window (from `jobs.json` on the `data` branch,
capped at five, after the reader’s job prefs). Readers pick a weekday and Morning, Afternoon, or
Evening in their timezone (default Monday morning). A GitHub Action
(`.github/workflows/weekly-email.yml`, hourly at :25) runs
`scripts/weekly_email.mjs`, which cuts those seven days from `days/` on
the `data` branch, loads opted-in readers due at that local time, and
sends through [Resend](https://resend.com) (free: 3,000 emails a month,
100 a day). Each reader gets at most one email per ISO week. Send state
lives in `email_send_state.last_sent_week` (the reader's week at send
time). That table has RLS on and no client policies, so a signed-in
reader cannot reset it by updating or recreating `email_prefs`. The
in-app Weekly tab stays a Monday–Sunday magazine week.

When `ANTHROPIC_API_KEY` is set, the email is a one-page letter about that
reader's own stories, in the order their taste ranked them. The opening is
three or four sentences and names a connection only when the summaries
support one. Each story follows as its title, which links to the article,
then two sentences drawn from the article's TL;DR, then the site. Paywalled,
opted-out, and short stories stay a title and a site. The letter is written
by `kerning_lib/letter.py` (Claude Haiku 5.5, the same key as the reader
TL;DR) from the articles themselves, one fetch per URL per run. Without the
key, or when a reader has fewer than two TL;DRs or the reply fails, that
reader gets the numbered list instead, and the send continues.

Setup:

1. SQL editor in Supabase:

   ```sql
   create table public.email_prefs (
     user_id uuid primary key references auth.users on delete cascade,
     email text not null,
     weekly boolean not null default false,
     send_dow smallint not null default 1,
     send_slot text not null default 'morning',
     timezone text not null default 'Europe/Prague',
     jobs boolean not null default true,
     jobs_locations jsonb not null default '[]'::jsonb,
     jobs_roles jsonb not null default '[]'::jsonb,
     jobs_seniority jsonb not null default '[]'::jsonb,
     unsub_token uuid not null unique default gen_random_uuid(),
     last_sent_week text,
     updated_at timestamptz not null default now()
   );
   -- last_sent_week on email_prefs is leftover from the first schema.
   -- New projects still create it so the copy step below has a source;
   -- the mailer reads email_send_state. Drop the column only after the
   -- mailer that writes email_send_state is deployed.
   alter table public.email_prefs enable row level security;
   create policy "own email prefs" on public.email_prefs
     for all using (auth.uid() = user_id)
     with check (auth.uid() = user_id and email = auth.email());

   create function public.unsubscribe(token uuid) returns boolean
   language sql security definer set search_path = public as $$
     with hit as (
       update public.email_prefs set weekly = false, updated_at = now()
       where unsub_token = token
       returning 1
     )
     select exists (select 1 from hit);
   $$;
   revoke all on function public.unsubscribe(uuid) from public;
   grant execute on function public.unsubscribe(uuid) to anon, authenticated;

   -- Existing projects: add schedule columns (Monday morning in Prague).
   alter table public.email_prefs
     add column if not exists send_dow smallint not null default 1,
     add column if not exists send_slot text not null default 'morning',
     add column if not exists timezone text not null default 'Europe/Prague';

   -- Existing projects: newsletter job preferences (include by default; empty = all).
   alter table public.email_prefs
     add column if not exists jobs boolean not null default true,
     add column if not exists jobs_locations jsonb not null default '[]'::jsonb,
     add column if not exists jobs_roles jsonb not null default '[]'::jsonb,
     add column if not exists jobs_seniority jsonb not null default '[]'::jsonb;

   -- Send state: clients must not read or write this table.
   -- Full script: supabase/email_send_state.sql
   create table if not exists public.email_send_state (
     user_id uuid primary key references auth.users on delete cascade,
     last_sent_week text,
     updated_at timestamptz not null default now()
   );
   insert into public.email_send_state (user_id, last_sent_week, updated_at)
   select user_id, last_sent_week, coalesce(updated_at, now())
   from public.email_prefs
   where last_sent_week is not null
   on conflict (user_id) do nothing;
   alter table public.email_send_state enable row level security;
   revoke all on table public.email_send_state from public, anon, authenticated;
   grant all on table public.email_send_state to service_role;
   ```

   Deploy order so nobody is mailed twice:

   1. Run `supabase/email_send_state.sql` (create table, copy
      `last_sent_week`, RLS, revoke). The current mailer still reads
      `email_prefs`, so this step does not change who is due.
   2. Deploy `scripts/weekly_email.mjs` that reads and writes
      `email_send_state`. Until the table exists it falls back to
      `email_prefs.last_sent_week`.
   3. After that mailer has run, drop `email_prefs.last_sent_week`.

   Do not deploy the new mailer before the copy: an empty
   `email_send_state` would treat everyone as unsent.

2. Create a Resend account and an API key (Sending access).
3. GitHub → Settings → Secrets and variables → Actions, add:
   - `SUPABASE_SERVICE_ROLE_KEY`: Supabase → Project Settings → API keys →
     service_role. It bypasses row-level security, so it lives only here.
   - `RESEND_API_KEY`: the key from step 2.
   - `ANTHROPIC_API_KEY`: the same key as on Vercel. Without it the email
     stays the numbered list.
   - `KERNING_MAIL_FROM` (repository variable): `Kerning <digest@kerningdigest.com>`
     once the domain is verified in Resend. Without it the script falls back
     to `onboarding@resend.dev`, which only delivers to the Resend account.
4. Run the workflow by hand with `dry_run` on to see the rendered emails in
   the run's artifact, then once with it off.

The Account tab (under Taste | Account) shows sync, the newsletter checkbox
plus day and time, and sign-out. A
signed-in reader with no `email_prefs` row is opted in (`weekly` true) on
Monday morning. An existing row is never overwritten, so turning the
checkbox off or using the unsubscribe link survives a later sign-in.
`send_dow` is JS `getDay()` in the stored timezone (0 Sunday … 6 Saturday,
default 1 Monday). `send_slot` is `morning` (08:00), `afternoon` (13:00),
or `evening` (18:00). Sign-in copy discloses the weekly email.
`WEEKLY_EMAIL_OPEN` in `index.html` keeps the checkbox visible; `?beta=email`
is a leftover that still sets the same flag in that browser.

Mail goes to every opted-in `email_prefs` row. `KERNING_MAIL_ONLY` was a
temporary allowlist and is no longer used.

Each email carries an unsubscribe link (`/?unsubscribe=<token>`) and a
`List-Unsubscribe` header. The link calls `unsubscribe()`, which turns the
email off without signing in.

Preview locally without sending:

```bash
node scripts/weekly_email.mjs --dry-run --days path/to/days \
  --jobs path/to/jobs.json --profile kerning-profile.json --to you@example.com
```

Without `--jobs`, the script looks next to `--days` (`…/jobs.json`) or falls
back to `data/jobs.json`.

A dry run with the key in the environment writes the letter; without it, the
list. The preview says which one each file is.

Opening the file directly with `file://` means the browser blocks
`fetch()` of `digest.json`, and the app silently falls back to querying
Hacker News live. If you see the "Live Hacker News only" banner, that's why.

**3. Nightly rebuild**

Once, from the repo:

```bash
bash scripts/install-schedule.sh
```

That installs a LaunchAgent which runs at 00:20 local and fetches only if
Daily, Weekly, or Monthly are stale. Unload it with
`launchctl unload ~/Library/LaunchAgents/com.kerning.fetch.plist`.

**4. Close the loop**

On Taste → Sources, add people you follow and resources you watch (RSS,
GitHub, Substack). On Taste, add articles you like. Rate stories in the
digest too. Then export the profile from Taste. Save it beside the script
as `kerning-profile.json`. The next run ranks with those weights and
watches anyone and any feed you added, on top of the curated lists.

## Files

| File | What it is |
|---|---|
| `index.html` | The reading app: HTML, CSS, and JS in one file, plus `taste.js`, `merge.js`, and `reader.js`. |
| `taste.js` | Tokens, learned weights, and the personal rerank; shared with the weekly email. |
| `merge.js` | Per-entry profile merge for sync across devices. |
| `reader.js` | In-site reader helpers: text settings, next unrated story, view choice, TL;DR text, when the bars hide, and the allowlist rebuild of article HTML. |
| `scripts/weekly_email.mjs` | Weekly email: last seven closed days, ranked per opted-in reader, plus jobs posted in that window; sent through Resend. A letter when the key is set, the list otherwise. |
| `app/` | Hosted FastAPI, magic-link auth, Postgres models, crawl + cut jobs. |
| `kerning_lib/` | Windows, pool, quality gate, collect/close, Blob/local store. |
| `kerning_lib/quality.json` | Close-time thresholds, GitHub pre-release rules, domain lists, `reader_skip`. |
| `kerning_lib/reader.py` | Reader view for `/api/read`: guarded fetch, paywall, opt-out, and framing checks, extraction, and cleaning. |
| `kerning_lib/tldr.py` | Reader TL;DRs: four or five sentences per article from Claude Haiku 5.5, off without `ANTHROPIC_API_KEY`. |
| `kerning_lib/letter.py` | Weekly letter: an opening plus two sentences per story, from those TL;DRs. |
| `kerning_lib/digest_source.py` | Loads `digest.json` from the `data` branch for `/api/digest` and `/api/read`. |
| `kerning_fetch.py` | Fetching, merging, scoring. `--collect` / `--close` / `--if-stale`. |
| `kerning_serve.py` | Local single-user server. Serves the app; `POST /rebuild` is opt-in. |
| `api/` | Vercel: `GET /api/digest` (from the `data` branch), `GET /api/read` (in-site reader); unused Blob collect/close. |
| `vercel.json` | Static Vercel project, Python functions, no builds for `data`. |
| `.github/workflows/` | Collect every 2h and close after Prague midnight, into `data`; hourly weekly email. |
| `scripts/install-schedule.sh` | One-time install of the 00:20 LaunchAgent for the local path. |
| `accounts.txt` | X handles used as a Taste watchlist / ranking hints. Hosted fetch does not scrape X for these. |
| `bsky-accounts.txt` | Bluesky handles to watch. Custom domains work. |
| `substack.txt` | Substack publications to watch. Slug, host, or URL. |
| `companies.txt` | ATS boards for the Jobs tab (`greenhouse:`, `ashby:`, `lever:`). |
| `jobs-sources.md` | Curated / local job boards (Cherrydock, FirstSeen, CZ portals, …). |
| `api/jobs.py` | `GET /api/jobs` from the `data` branch `jobs.json`. |
| `x-following.js` | Paste into the browser console to export your X following list. |
| `digest.json` | Generated locally. Fallback snapshot when `/api/digest` fails. |
| `digest.md` | Generated locally. The digest as plain text. |
| `docker-compose.yml` | Postgres + web + worker for the hosted app. |
| `.env.example` | Secrets template (`DATABASE_URL`, mail, origin, `CRON_SECRET`, `ANTHROPIC_API_KEY`). |

## Changing the look

Everything visual lives in the `<style>` block at the top of `index.html`.

Colours are five CSS variables under `:root` — `--paper`, `--ink`, `--flame`,
`--moss`, `--chalk`. Change those and the whole app follows.

Type is two families doing two jobs: Georgia for headlines (`.k-mark`, `a.title`,
`.empty h2`), system sans for everything else. Swapping either is a one-line
change in those rules.

Layout is `li.item` — a flex row of the rank numeral (`.rank`) and the body
(`.body`). The story list has hairline separators rather than cards; if you want
cards, put a background and border on `li.item` and drop the `border-bottom`.

The markup is generated in `itemHTML()`, about two thirds down the script.

## Tuning the ranking

The `W` dictionary near the top of `kerning_fetch.py` holds the scoring weights.
`corroboration` is deliberately the largest — a link surfacing in two places
independently beats one with more upvotes in a single place.

`MAX_PER_DOMAIN` and `MAX_PER_SOURCE` stop any one blog or aggregator taking
over the digest. `--limit` sets how many items survive in weekly and monthly
editions. Daily is always yesterday’s best 4.

## Substack source (free, no login)

Every publication exposes RSS at `/feed`. The script reads `substack.txt` and
treats each newsletter as a curated publication. Edit that file to change who
you watch — a slug (`lookingglass`), a host, or a full URL all work. Paid
posts only appear as titles.

## Bluesky source (free, no login)

Author feeds are public. The script reads `bsky-accounts.txt` and treats shared
links like the X source — including a buzz score from likes, reposts, and
replies. Edit that file to change who you watch.

Bluesky turned off anonymous *search*. If you want search on top of the feeds:

```bash
export BSKY_HANDLE=you.bsky.social
export BSKY_APP_PASSWORD=xxxx-xxxx-xxxx-xxxx
```

## X source (optional, local only)

Hosted Kerning never calls Apify. On this Mac, put the token in a local `.env`
file (gitignored) or export it:

```bash
# .env
APIFY_TOKEN=apify_api_xxxxx
```

```bash
python3 kerning_fetch.py --verify-accounts
```

Roughly $0.32 a run at the default 800-tweet cap on a paid Apify plan.
Free plans only return 10 tweets (demo mode) — that’s why a first run looks empty.
`--verify-accounts` reports which handles actually posted, so you can prune
`accounts.txt` on evidence.

Scraping X is against its terms of service. That's your call to make knowingly;
for a personal reading list the practical risk is negligible.

## Jobs tab (Europe)

The **Jobs** tab reads `jobs.json` (via `GET /api/jobs`), separate from the
article digest. That file is the **live** board only: openings prune after 14
days unseen or 30 days by `posted_at`. For analytics, each collect also writes a
lifecycle ledger under `jobs/history/YYYY-MM.json` (one record per job id, with
`first_seen` / `closed_at` / `close_reason`) and a daily rollup at
`jobs/days/YYYY-MM-DD.stats.json` on the same `data` branch. Seed an empty
ledger from the current board with
`KERNING_DATA_DIR=… python scripts/seed_jobs_history.py`.

Collect fills the live board from:

1. **Company career boards** in `companies.txt` (`greenhouse:slug`,
   `ashby:slug`, `lever:slug`) — free public JSON, runs on every collect
   including GitHub Actions. Includes CEE boards (Kiwi.com, Rohlik, Wolt,
   JetBrains, Docplanner, …).
2. **StartupJobs.cz** — design-looking offers from the public sitemap +
   JobPosting JSON-LD on each detail page (Czech startups; robots allow www).
3. **UX Jobs Weekly** — Substack RSS; Europe-tagged design links from the
   country editions (skips the US-heavy Remote Jobs Weekly).
4. **Design Scramble** — recent beehiiv posts; job links with Europe/DK
   context (US-labeled roles dropped).
5. **Hard Problems** — [hardproblems.com/jobs](https://www.hardproblems.com/jobs);
   design roles that are Remote and Europe-eligible (not US-only remote).
6. **Cherrydock** — [cherrydock.com/jobs](https://cherrydock.com/jobs); Europe
   design board (Lisbon / Berlin markets).
7. **Bluesky** — job-board links shared by accounts in `bsky-accounts.txt`
   (Greenhouse / Ashby / Lever / LinkedIn URLs the article digest ignores).
8. **X** when `APIFY_TOKEN` is set — same link harvest from `accounts.txt`
   (small Apify pass). Skip with care; it spends the same token as the X
   digest source.
9. **LinkedIn search** when `APIFY_TOKEN` is set — Product / UX roles across
   European countries, past day, capped at 80. Skip with `--no-linkedin`.
   Do not put the token on Actions unless you want the cost every two hours.

LinkedIn rows that match an ATS opening (same company + title) are dropped in
favour of the career-page link. Newsletter / portal apply links (Design Scramble,
UX Jobs Weekly, Cherrydock, …) are HTTP-checked each collect; clear 404/closed
pages are removed (bot walls like 403 are kept). Roles older than 30 days, or
not seen for 14 days, are pruned. New openings (first seen within 3 days) get a
badge.
Override the LinkedIn actor with `APIFY_LINKEDIN_ACTOR`. Scraping LinkedIn / X
is against their terms; same knowingly-personal tradeoff as the digest X source.

HTML boards still watched by hand (FirstSeen UI, Matcha, …) are listed in
[`jobs-sources.md`](jobs-sources.md).

## Known rough edges

- On the hosted app, Taste lives with your account. Export still downloads JSON.
- The local single-user path keeps ratings in this browser. Export the profile if
  you switch browsers.
- The X actor breaks whenever X changes its markup. It fails soft — the run
  carries on without that source.
- X needs `APIFY_TOKEN` in the environment or a local `.env`. Without it the
  local run skips X and still builds from everything else, including Bluesky.
- Reader view keeps text over formatting. Table cells drop links and inline
  code, formatting nested in formatting keeps one level, a link loses any
  bold, italics, or code inside or around it, and quotes that sit in lists
  or hold lists come through flattened. These work around trafilatura 2.0,
  which loses spaces or reorders text in those spots.
