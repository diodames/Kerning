# Design jobs — sources beyond ATS

What Kerning collects automatically vs what to watch by hand.

**Storage:** `jobs.json` on the `data` branch is the live Jobs tab (pruned).
Historical listings for stats live in `jobs/history/YYYY-MM.json` plus daily
rollups in `jobs/days/YYYY-MM-DD.stats.json` — updated on each collect, not
served to the tab.

## Fetched into the Jobs tab

| Source | How | Notes |
|--------|-----|--------|
| `companies.txt` | Greenhouse, Ashby, Lever, Workable, Personio, Teamtailor, Recruitee, SmartRecruiters | Europe / remote filter. Lever retries `api.eu.lever.co` when the US host returns an empty list. Workday, HiBob, Jobylon, Join.com, and Applied are untested and not fetched. |
| StartupJobs.cz | Offers sitemap → JobPosting on detail pages | Czech startup board; robots allow `/` on www |
| **UX Jobs Weekly** | Substack RSS → Europe-tagged design links | Country editions only (not the US-heavy Remote Jobs Weekly) |
| **Design Scramble** | beehiiv sitemap → full archive of `/p/` posts | Europe / DK roles; US-labeled roles dropped |
| **Hard Problems** | [hardproblems.com/jobs](https://www.hardproblems.com/jobs) embedded JSON | Design roles that are **Remote** and Europe-eligible (drops US-only remote + hybrid) |
| **Cherrydock** | [cherrydock.com/jobs](https://cherrydock.com/jobs) public `allJobs` payload | Europe board (Lisbon / Berlin markets); design specializations |
| **Y Combinator** | [ycombinator.com/jobs/role/designer](https://www.ycombinator.com/jobs/role/designer) Inertia `jobPostings` (+ `/remote`) | Design roles; keep Europe locations and non-US-only remote |
| **startups.gallery** | [startups.gallery/jobs](https://startups.gallery/jobs) Framer Job Row SSR | Prefer Greenhouse/Ashby/Lever apply URLs; design + Europe/remote filter |
| **We Work Remotely** | Design category RSS | Keep EMEA / Europe / worldwide; drop US-homed “anywhere” roles |
| **Himalayas** | Public search JSON (`/jobs/api/search`) | Product/UX/UI/brand queries across EU country codes |
| **Jobicy** | `api/jobs?geo=europe&industry=design-multimedia` | Credit Jobicy; apply URL is their job page |
| **Arbeitnow** | Job-board JSON API (paginated) | Title regex only; DACH-heavy; dedupe vs ATS by apply URL |
| **Just Join IT** | Candidate offers API `categories=ux` | Poland (+ remote); unofficial endpoint — light polling |
| **DOU Jobs** | Design category RSS | Ukraine (+ remote); mixed UA/EN titles |
| **JobTech / Arbetsförmedlingen** | Open JobSearch API | Sweden; keyword queries for UX / product design |
| **Getro (MMC Ventures)** | [jobs.mmc.vc](https://jobs.mmc.vc/jobs?job_functions=Design) `__NEXT_DATA__` | Design filter; Europe locations; apply URL preferred so ATS dupes collapse |
| **Dribbble Jobs** | [dribbble.com/jobs.rss](https://dribbble.com/jobs.rss) | Design board; keep Europe locations in the title; drop bare Remote, US cities, and items older than 45 days |
| **UI/UX Jobs Board** | [Remote Europe](https://uiuxjobsboard.com/design-jobs/remote-europe) listing HTML | Design-only cards; apply link is their job page |
| **WeLoveProduct** | [Remote Europe design](https://weloveproduct.co/design-jobs-remote-europe) JSON-LD ItemList | Design titles only (product-manager and writer rows dropped) |
| Bluesky / X | ATS, Workable, Personio, Teamtailor, Recruitee, SmartRecruiters, and LinkedIn URLs in followed feeds | Digest accounts, plus job-only Bluesky bots `uiuxjobsboard.bsky.social` and `weloveproduct.co` (after `# jobs-only` in `bsky-accounts.txt`). Skip and P3 rows on the social sheet are not followed. X still needs `APIFY_TOKEN`. |
| LinkedIn (optional) | Apify search | Needs `APIFY_TOKEN`; Europe product/UX |

Apply URLs are probed on collect: dead links go to a denylist and are dropped;
bot walls / SPA shells that can’t be confirmed stay listed with an **Unverified**
badge. When `APIFY_TOKEN` is set, stubborn hosts are rechecked via Apify
(`website-content-crawler`).

Company Bearer API (`api.startupjobs.cz`) and `back.startupjobs.cz` are out of
scope — auth-only or robots Disallow. Jobs.cz is HTML-heavy and agency-noisy;
skip for now.

## Curated lists (manual / subscribe)

Still useful by hand — not auto-fetched (invite-only, paywall, HTML-only,
needs an API key, or terms-sensitive). Remaining P2/P3 rows from the Kerning
sources sheet stay here until a stable public feed shows up.

| Name | URL | What it is |
|------|-----|------------|
| **FirstSeen** | [firstseen.eu/roles/design](https://firstseen.eu/roles/design) | EU/EEA/CH roles from employer boards — use their company list to grow `companies.txt` rather than scrape their UI. |
| **The UI Index** | [theuiindex.com/jobs](https://theuiindex.com/jobs) | Large design-role index from company pages. |
| **Matcha** | [matcha.fm/jobs](https://matcha.fm/jobs/ux-ui-designer/eu) | Remote Europe UX/UI focus. |
| **Welcome to the Jungle** | [welcometothejungle.com](https://www.welcometothejungle.com/en/jobs) | Strong EU product-design board; no public API (Algolia). Check their terms before scraping. |

## Local / CEE portals (not auto-fetched yet)

| Portal | Notes |
|--------|--------|
| [startupjobs.cz](https://www.startupjobs.cz/) | **Fetched** — see above. (Often called “startupjobs.com”; the live board is `.cz`.) |
| [jobs.cz](https://www.jobs.cz/) | Broad CZ market; lots of agency reposts. |
| [profesia.sk](https://www.profesia.sk/) | Slovakia. |
| [pracuj.pl](https://www.pracuj.pl/) | Poland. |
| [ejobs.ro](https://www.ejobs.ro/) / [bestjobs.ro](https://www.bestjobs.ro/) | Romania. |

Prefer adding the company’s Greenhouse/Ashby/Lever slug to `companies.txt` when
a CEE employer posts there (e.g. `ashby:kiwi-com`, `ashby:rohlik`,
`ashby:docplanner`, `greenhouse:jetbrains`, `greenhouse:wolt`).
