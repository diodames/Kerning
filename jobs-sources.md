# Design jobs — sources beyond ATS

What Kerning collects automatically vs what to watch by hand.

## Fetched into the Jobs tab

| Source | How | Notes |
|--------|-----|--------|
| `companies.txt` | Greenhouse / Ashby / Lever public JSON | Europe / remote filter; expand the list freely |
| StartupJobs.cz | Offers sitemap → JobPosting on detail pages | Czech startup board; robots allow `/` on www |
| **UX Jobs Weekly** | Substack RSS → Europe-tagged design links | Country editions only (not the US-heavy Remote Jobs Weekly) |
| **Design Scramble** | beehiiv sitemap → full archive of `/p/` posts | Europe / DK roles; US-labeled roles dropped |
| **Hard Problems** | [hardproblems.com/jobs](https://www.hardproblems.com/jobs) embedded JSON | Design roles that are **Remote** and Europe-eligible (drops US-only remote + hybrid) |
| **Cherrydock** | [cherrydock.com/jobs](https://cherrydock.com/jobs) public `allJobs` payload | Europe board (Lisbon / Berlin markets); design specializations |
| **We Work Remotely** | Design category RSS | Keep EMEA / Europe / worldwide; drop US-homed “anywhere” roles |
| **Himalayas** | Public search JSON (`/jobs/api/search`) | Product/UX/UI/brand queries across EU country codes |
| **Jobicy** | `api/jobs?geo=europe&industry=design-multimedia` | Credit Jobicy; apply URL is their job page |
| **Arbeitnow** | Job-board JSON API (paginated) | Title regex only; DACH-heavy; dedupe vs ATS by apply URL |
| **Just Join IT** | Candidate offers API `categories=ux` | Poland (+ remote); unofficial endpoint — light polling |
| **DOU Jobs** | Design category RSS | Ukraine (+ remote); mixed UA/EN titles |
| **JobTech / Arbetsförmedlingen** | Open JobSearch API | Sweden; keyword queries for UX / product design |
| Bluesky / X | ATS + LinkedIn URLs in followed feeds | Same accounts as the digest |
| LinkedIn (optional) | Apify search | Needs `APIFY_TOKEN`; Europe product/UX |

Apply URLs are probed on collect: dead links go to a denylist and are dropped;
bot walls / SPA shells that can’t be confirmed stay listed with an **Unverified**
badge. When `APIFY_TOKEN` is set, stubborn hosts are rechecked via Apify
(`website-content-crawler`).

Company Bearer API (`api.startupjobs.cz`) and `back.startupjobs.cz` are out of
scope — auth-only or robots Disallow. Jobs.cz is HTML-heavy and agency-noisy;
skip for now.

## Curated lists (manual / subscribe)

Still useful by hand — not auto-fetched (invite-only, paywall, HTML-only, or
terms-sensitive). P2/P3 from the Kerning sources sheet stay here until wired.

| Name | URL | What it is |
|------|-----|------------|
| **FirstSeen** | [firstseen.eu/roles/design](https://firstseen.eu/roles/design) | EU/EEA/CH roles from employer boards — use their company list to grow `companies.txt` rather than scrape their UI. |
| **UI UX Jobs Board** | [uiuxjobsboard.com](https://uiuxjobsboard.com/design-jobs/remote-europe) | Remote Europe UX/UI/product listings. |
| **The UI Index** | [theuiindex.com/jobs](https://theuiindex.com/jobs) | Large design-role index from company pages. |
| **Matcha** | [matcha.fm/jobs](https://matcha.fm/jobs/ux-ui-designer/eu) | Remote Europe UX/UI focus. |
| **Welcome to the Jungle** | [welcometothejungle.com](https://www.welcometothejungle.com/en/jobs) | Strong EU product-design board; no public API (Algolia). |
| **MMC / Getro boards** | [jobs.mmc.vc](https://jobs.mmc.vc/jobs?job_functions=Design) | VC portfolio Design filter; Next.js HTML — wire when stable. |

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
