import test from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import {
  readerDue, SLOT_HOURS, lastClosedDates, packFromDays, weekLabel, isoWeekId,
  render, recentJobs, resolveJobsPath, loadJobs, filterJobsForPref,
  WEEKLY_LIMIT, JOBS_LIMIT, normalizeProfile, rankFor, safeRankFor,
  mailsForReaders, letterPythonEnv, applySendState, parseRestBody,
} from "../scripts/weekly_email.mjs";

const FIXTURES = join(dirname(fileURLToPath(import.meta.url)), "fixtures");

const ISO = "2026-W46";
const mondayMorningPrague = new Date("2026-11-09T07:00:00Z"); // 08:00 Europe/Prague (CET)
const mondayEarlyPrague = new Date("2026-11-09T06:30:00Z"); // 07:30 Prague, before 08:00
const tuesdayMorningPrague = new Date("2026-11-10T07:00:00Z"); // 08:00 Prague Tuesday
const thursdayAfternoonPrague = new Date("2026-11-12T12:00:00Z"); // 13:00 Prague Thursday
const fridayEveningPrague = new Date("2026-11-13T17:00:00Z"); // 18:00 Prague
const fridayAfternoonPrague = new Date("2026-11-13T16:30:00Z"); // 17:30 Prague
const saturdayPrague = new Date("2026-11-14T09:00:00Z"); // 10:00 Prague Saturday

function pref(extra) {
  return Object.assign({
    weekly: true,
    send_dow: 1,
    send_slot: "morning",
    timezone: "Europe/Prague",
    last_sent_week: null,
  }, extra || {});
}

function dayItem(n, extra) {
  return Object.assign({
    id: "item-" + n,
    title: "Story " + n,
    url: "https://example.com/s" + n,
    score: 20 - n,
    sources: ["hn"],
  }, extra || {});
}

test("slot hours are morning 8, afternoon 13, evening 18", () => {
  assert.equal(SLOT_HOURS.morning, 8);
  assert.equal(SLOT_HOURS.afternoon, 13);
  assert.equal(SLOT_HOURS.evening, 18);
});

test("Monday morning in Prague is due at 08:00", () => {
  assert.equal(readerDue(pref(), mondayMorningPrague), true);
});

test("Monday morning in Prague is not due before 08:00", () => {
  assert.equal(readerDue(pref(), mondayEarlyPrague), false);
});

test("already sent this iso week is not due", () => {
  assert.equal(readerDue(pref({ last_sent_week: ISO }), mondayMorningPrague), false);
});

test("Monday-morning reader who sent this week is not due Tuesday", () => {
  assert.equal(isoWeekId(mondayMorningPrague, "Europe/Prague"), ISO);
  assert.equal(isoWeekId(tuesdayMorningPrague, "Europe/Prague"), ISO);
  assert.equal(readerDue(pref({ last_sent_week: ISO }), tuesdayMorningPrague), false);
});

test("Tuesday reader is due Tuesday morning", () => {
  assert.equal(readerDue(pref({ send_dow: 2 }), tuesdayMorningPrague), true);
  assert.equal(readerDue(pref({ send_dow: 2 }), mondayMorningPrague), false);
});

test("Friday evening is due at 18:00 Prague", () => {
  assert.equal(readerDue(pref({ send_dow: 5, send_slot: "evening" }), fridayEveningPrague), true);
});

test("Friday evening is not due at 17:30 Prague", () => {
  assert.equal(readerDue(pref({ send_dow: 5, send_slot: "evening" }), fridayAfternoonPrague), false);
});

test("Friday evening catch-up still sends on Saturday", () => {
  assert.equal(readerDue(pref({ send_dow: 5, send_slot: "evening" }), saturdayPrague), true);
});

test("New York is still before Monday morning when Prague is 08:00", () => {
  assert.equal(readerDue(pref({ timezone: "America/New_York" }), mondayMorningPrague), false);
});

test("opted-out prefs are never due", () => {
  assert.equal(readerDue(pref({ weekly: false }), mondayMorningPrague), false);
});

test("missing schedule defaults to Monday morning", () => {
  assert.equal(readerDue({ weekly: true }, mondayMorningPrague), true);
  assert.equal(readerDue({ weekly: true }, mondayEarlyPrague), false);
});

test("last 7 closed dates on Thursday are last Thursday through yesterday", () => {
  assert.deepEqual(lastClosedDates(thursdayAfternoonPrague, "Europe/Prague", 7), [
    "2026-11-05", "2026-11-06", "2026-11-07", "2026-11-08",
    "2026-11-09", "2026-11-10", "2026-11-11",
  ]);
});

test("last 7 closed dates on Monday are previous Monday through Sunday", () => {
  assert.deepEqual(lastClosedDates(mondayMorningPrague, "Europe/Prague", 7), [
    "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05",
    "2026-11-06", "2026-11-07", "2026-11-08",
  ]);
});

test("Tuesday pack is last Tuesday through yesterday, not this Monday only", () => {
  const dates = lastClosedDates(tuesdayMorningPrague, "Europe/Prague", 7);
  assert.deepEqual(dates, [
    "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06",
    "2026-11-07", "2026-11-08", "2026-11-09",
  ]);
  assert.equal(dates[0], "2026-11-03");
  assert.equal(dates[dates.length - 1], "2026-11-09");
  assert.notEqual(dates[0], "2026-11-09");
});

test("week label spans the rolling window", () => {
  assert.equal(weekLabel("2026-11-05", "2026-11-11"), "5\u201311 November 2026");
});

test("pack merges seven days and caps at 12 with domain and source limits", () => {
  const dates = lastClosedDates(thursdayAfternoonPrague, "Europe/Prague", 7);
  const days = {};
  dates.forEach((d) => { days[d] = { items: [], candidates: [] }; });
  const pool = [];
  for (let i = 0; i < 5; i++) {
    pool.push(dayItem("f" + i, {
      score: 100 - i,
      url: "https://flood.example/" + i,
      sources: ["hn"],
    }));
  }
  for (let i = 0; i < 6; i++) {
    pool.push(dayItem("h" + i, {
      score: 90 - i,
      url: "https://hn" + i + ".example/p",
      sources: ["hn"],
    }));
  }
  for (let i = 0; i < 12; i++) {
    pool.push(dayItem("u" + i, {
      score: 70 - i,
      url: "https://u" + i + ".example/p",
      sources: ["src" + i],
    }));
  }
  pool.forEach((it, i) => {
    const d = dates[i % dates.length];
    days[d].items.push(it);
    days[d].candidates.push(it);
  });
  const pack = packFromDays(days, dates);
  assert.equal(pack.period_start, "2026-11-05");
  assert.equal(pack.period_end, "2026-11-11");
  assert.equal(pack.items.length, WEEKLY_LIMIT);
  const fromDates = new Set(dates.filter((d) => days[d].items.some((it) =>
    pack.items.some((p) => p.url === it.url))));
  assert.ok(fromDates.size > 1, "merged more than one closed day");
  const flood = pack.items.filter((it) => it.url.includes("flood.example")).length;
  assert.equal(flood, 2);
  const hnCount = pack.items.filter((it) => (it.sources || [])[0] === "hn").length;
  assert.equal(hnCount, 4);
  assert.ok(pack.candidates.length >= pack.items.length);
  assert.ok(pack.candidates.length <= 60 + pack.items.length);
});

test("email intro is last seven days, never so far", () => {
  const pack = {
    label: "5–11 November 2026",
    items: [dayItem(1)],
  };
  const personal = render(pack, { items: [dayItem(1)], personal: true }, "");
  const published = render(pack, { items: [dayItem(1)], personal: false }, "");
  assert.match(personal.text, /The last seven days, ranked by your taste/);
  assert.match(published.text, /The last seven days as published/);
  assert.doesNotMatch(personal.html, /so far/);
  assert.doesNotMatch(published.html, /so far/);
  assert.doesNotMatch(personal.text, /so far/);
  assert.doesNotMatch(published.text, /so far/);
});

test("a letter opens the email and keeps every title linked", () => {
  const items = [dayItem(1), dayItem(2), dayItem(3)];
  const pack = { label: "5–11 November 2026", items: items };
  const ranked = { items: items, personal: true };
  const letter = {
    opening: "Two of these pieces argue for slower defaults.",
    notes: { "item-1": "Story one shows a grid.", "item-3": "Story three shows type." },
  };
  const mail = render(pack, ranked, "https://www.kerningdigest.com/?unsubscribe=preview", letter);
  assert.match(mail.html, /The last seven days, in your order/);
  assert.match(mail.text, /The last seven days, in your order/);
  assert.match(mail.html, /Two of these pieces argue for slower defaults/);
  assert.match(mail.text, /Two of these pieces argue for slower defaults/);
  assert.match(mail.html, /Story one shows a grid/);
  assert.match(mail.text, /Story three shows type/);
  assert.match(mail.html, /href="https:\/\/example.com\/s2"/);
  assert.match(mail.html, />Story 2</);
  assert.match(mail.text, /Story 2/);
  assert.match(mail.html, /example\.com/);
  assert.doesNotMatch(mail.html, />01</);
  assert.match(mail.html, /Open Kerning/);
  assert.match(mail.html, /See more jobs/);
  assert.match(mail.html, /href="https:\/\/www\.kerningdigest\.com\/"[^>]*>Open Kerning</);
  assert.match(mail.html, /href="https:\/\/www\.kerningdigest\.com\/jobs"[^>]*>See more jobs</);
  assert.match(mail.text, /Open Kerning: https:\/\/www\.kerningdigest\.com\/\n/);
  assert.match(mail.text, /See more jobs: https:\/\/www\.kerningdigest\.com\/jobs/);
  assert.doesNotMatch(mail.html, /#jobs/);
  assert.doesNotMatch(mail.text, /#jobs/);
  assert.match(mail.html, /Unsubscribe/);
  assert.match(mail.text, /https:\/\/example.com\/s2/);

  const published = render(pack, { items: items, personal: false }, "", letter);
  assert.match(published.text, /The last seven days as published\./);
  assert.doesNotMatch(published.text, /ranked by your taste/);

  const list = render(pack, ranked, "");
  assert.match(list.html, />01</);
  assert.match(list.text, /ranked by your taste/);
  assert.doesNotMatch(list.html, /in your order/);
});

function sampleJob(n, postedAt, extra) {
  return Object.assign({
    id: "job-" + n,
    title: "Role " + n,
    company: "Company " + n,
    location: "City " + n,
    url: "https://example.com/jobs/" + n,
    posted_at: postedAt,
  }, extra || {});
}

test("recentJobs keeps last seven days, newest first, capped", () => {
  const now = new Date("2026-12-13T12:00:00Z");
  const day = 86400;
  const base = now.getTime() / 1000;
  const items = [
    sampleJob(1, base - 1 * day),
    sampleJob(2, base - 3 * day),
    sampleJob(3, base - 8 * day),
    sampleJob(4, 0),
    sampleJob(5, base - 0.5 * day),
    ...Array.from({ length: JOBS_LIMIT }, (_, i) =>
      sampleJob(100 + i, base - (0.1 * i) * day)),
  ];
  const recent = recentJobs(items, now);
  assert.equal(recent.length, JOBS_LIMIT);
  assert.ok(recent.every((j) => Number(j.posted_at) >= base - 7 * day));
  assert.doesNotMatch(recent.map((j) => j.id).join(","), /job-3|job-4/);
  for (let i = 1; i < recent.length; i++) {
    assert.ok(Number(recent[i - 1].posted_at) >= Number(recent[i].posted_at));
  }
});

test("resolveJobsPath prefers --jobs, then sibling of --days, else data/jobs.json", () => {
  assert.equal(resolveJobsPath({ jobs: "custom/jobs.json" }), "custom/jobs.json");
  assert.match(resolveJobsPath({ days: "state/days" }), /state[/\\]jobs\.json$/);
  assert.match(resolveJobsPath({}), /data[/\\]jobs\.json$/);
});

test("jobs section follows stories and is omitted when empty", () => {
  const pack = { label: "5–11 November 2026", items: [dayItem(1)] };
  const ranked = { items: [dayItem(1)], personal: false };
  const jobs = [
    sampleJob(1, 1e9, { title: "Product Designer", company: "Adyen", location: "Amsterdam" }),
  ];
  const withJobs = render(pack, ranked, "", null, jobs);
  assert.match(withJobs.html, /Jobs last seven days/);
  assert.match(withJobs.html, /See all/);
  assert.match(withJobs.html, /href="https:\/\/www\.kerningdigest\.com\/jobs"/);
  assert.doesNotMatch(withJobs.html, /#jobs/);
  assert.doesNotMatch(withJobs.text, /#jobs/);
  assert.match(withJobs.html, /Product Designer/);
  assert.match(withJobs.html, /Adyen &middot; Amsterdam/);
  assert.match(withJobs.text, /Jobs last seven days/);
  assert.match(withJobs.text, /Product Designer/);
  assert.match(withJobs.text, /Adyen · Amsterdam/);
  const storiesBeforeJobs = withJobs.html.indexOf("Story 1");
  const digestCta = withJobs.html.search(/href="https:\/\/www\.kerningdigest\.com\/"[^>]*>Open Kerning</);
  const jobsHeading = withJobs.html.indexOf("Jobs last seven days");
  const jobsCta = withJobs.html.search(/href="https:\/\/www\.kerningdigest\.com\/jobs"[^>]*>See more jobs</);
  assert.ok(storiesBeforeJobs >= 0);
  assert.ok(digestCta > storiesBeforeJobs && jobsHeading > digestCta && jobsCta > jobsHeading);

  const empty = render(pack, ranked, "", null, []);
  assert.doesNotMatch(empty.html, /Jobs last seven days/);
  assert.doesNotMatch(empty.text, /Jobs last seven days/);
  const omitted = render(pack, ranked, "");
  assert.doesNotMatch(omitted.html, /Jobs last seven days/);
});

test("weekly email jobs validation (load → render)", () => {
  const frozenNow = new Date("2026-12-13T12:00:00Z");
  const fixturePath = join(FIXTURES, "weekly-jobs.json");
  const jobs = loadJobs({ jobs: fixturePath }, frozenNow);

  assert.equal(jobs.length, 4);
  assert.deepEqual(jobs.map((j) => j.id), [
    "greenhouse:adyen:1",
    "ashby:linear:2",
    "startupjobs:3",
    "greenhouse:escape:4",
  ]);
  for (let i = 1; i < jobs.length; i++) {
    assert.ok(Number(jobs[i - 1].posted_at) >= Number(jobs[i].posted_at));
  }
  assert.ok(!jobs.some((j) => /old|unknown|nourl/.test(j.id)));

  const pack = { label: "5–11 December 2026", items: [dayItem(1)] };
  const ranked = { items: [dayItem(1)], personal: false };
  const mail = render(pack, ranked, "", null, jobs);

  assert.match(mail.html, /Jobs last seven days/);
  assert.match(mail.html, /See all/);
  assert.match(mail.html, /href="https:\/\/www\.kerningdigest\.com\/jobs"/);
  assert.doesNotMatch(mail.html, /#jobs/);
  assert.match(mail.html, /Senior Product Designer/);
  assert.match(mail.html, /href="https:\/\/job-boards\.greenhouse\.io\/adyen\/jobs\/1"/);
  assert.match(mail.html, /Adyen &middot; Amsterdam/);
  assert.match(mail.html, /Product Designer/);
  assert.match(mail.html, /href="https:\/\/jobs\.ashbyhq\.com\/linear\/2"/);
  assert.match(mail.html, />Linear</);
  assert.doesNotMatch(mail.html, /Linear &middot;/);
  assert.match(mail.html, /UX Designer/);
  assert.match(mail.html, /href="https:\/\/www\.startupjobs\.cz\/nabidka\/3"/);
  assert.match(mail.html, />Praha</);
  assert.match(mail.html, /Design Lead &lt;Remote&gt;/);
  assert.match(mail.html, /Foo &amp; Bar &middot; Berlin/);
  assert.match(mail.html, /href="https:\/\/example\.com\/jobs\/escape\?a=1&amp;b=2"/);
  assert.doesNotMatch(mail.html, /Staff Designer|OldCo|Unknown Date|Missing URL/);

  const storyAt = mail.html.indexOf("Story 1");
  const digestCtaAt = mail.html.search(/href="https:\/\/www\.kerningdigest\.com\/"[^>]*>Open Kerning</);
  const jobsAt = mail.html.indexOf("Jobs last seven days");
  const jobsCtaAt = mail.html.search(/href="https:\/\/www\.kerningdigest\.com\/jobs"[^>]*>See more jobs</);
  assert.ok(storyAt >= 0 && digestCtaAt > storyAt && jobsAt > digestCtaAt && jobsCtaAt > jobsAt);

  assert.match(mail.text, /Jobs last seven days/);
  assert.match(mail.text, /Senior Product Designer/);
  assert.match(mail.text, /Adyen · Amsterdam/);
  assert.match(mail.text, /Linear/);
  assert.match(mail.text, /Praha/);
  assert.match(mail.text, /Design Lead <Remote>/);
  assert.match(mail.text, /Foo & Bar · Berlin/);
  assert.match(mail.text, /https:\/\/example\.com\/jobs\/escape\?a=1&b=2/);

  const missing = loadJobs({ jobs: join(FIXTURES, "missing-jobs.json") }, frozenNow);
  assert.deepEqual(missing, []);
  const noJobs = render(pack, ranked, "", null, missing);
  assert.doesNotMatch(noJobs.html, /Jobs last seven days/);
  assert.doesNotMatch(noJobs.text, /Jobs last seven days/);
});

test("filterJobsForPref opts out, filters facets, empty means all", () => {
  const pool = [
    sampleJob(1, 1e9, { title: "Senior Product Designer", location: "Amsterdam, Netherlands" }),
    sampleJob(2, 1e9, { title: "Brand Designer", location: "Berlin, Germany" }),
    sampleJob(3, 1e9, { title: "Junior UX Researcher", location: "Remote" }),
    sampleJob(4, 1e9, { title: "Content Designer", location: "London, United Kingdom" }),
  ];

  assert.deepEqual(filterJobsForPref(pool, { jobs: false }), []);

  const all = filterJobsForPref(pool, {
    jobs: true,
    jobs_locations: [],
    jobs_roles: [],
    jobs_seniority: [],
  });
  assert.equal(all.length, 4);

  const roles = filterJobsForPref(pool, { jobs: true, jobs_roles: ["research"] });
  assert.deepEqual(roles.map((j) => j.id), ["job-3"]);

  const locs = filterJobsForPref(pool, { jobs: true, jobs_locations: ["germany", "remote"] });
  assert.deepEqual(locs.map((j) => j.id).sort(), ["job-2", "job-3"]);

  const levels = filterJobsForPref(pool, { jobs: true, jobs_seniority: ["senior"] });
  assert.deepEqual(levels.map((j) => j.id), ["job-1"]);

  const combined = filterJobsForPref(pool, {
    jobs: true,
    jobs_roles: ["software", "brand"],
    jobs_locations: ["netherlands", "germany"],
    jobs_seniority: ["senior", "mid"],
  });
  assert.deepEqual(combined.map((j) => j.id).sort(), ["job-1", "job-2"]);

  const many = Array.from({ length: JOBS_LIMIT + 5 }, (_, i) =>
    sampleJob(200 + i, 1e9, { title: "Product Designer", location: "Remote" }));
  assert.equal(filterJobsForPref(many, { jobs: true }).length, JOBS_LIMIT);
});

test("normalizeProfile drops bad types and caps sizes", () => {
  const bad = normalizeProfile({
    ratings: "nope",
    saved: { id: "x" },
    seeds: {
      people: "x",
      resources: [{ name: "Keep", url: "https://keep.example/feed" }, "skip", { nope: true }],
      articles: [{ url: "https://ok.example/a", title: "Ok" }, null, { title: "no url" }],
    },
  });
  assert.deepEqual(bad.ratings, {});
  assert.deepEqual(bad.saved, []);
  assert.deepEqual(bad.seeds.people, []);
  assert.equal(bad.seeds.resources.length, 1);
  assert.equal(bad.seeds.articles.length, 1);

  const long = "x".repeat(600);
  const trimmed = normalizeProfile({
    ratings: { ["id-" + long]: { r: 1, title: long, url: "https://ex.example/" + long } },
    seeds: { people: [{ handle: "ann", links: "nope" }] },
  });
  const ids = Object.keys(trimmed.ratings);
  assert.equal(ids.length, 1);
  assert.ok(ids[0].length <= 240);
  assert.ok(trimmed.ratings[ids[0]].title.length <= 500);
  assert.deepEqual(trimmed.seeds.people[0].links, []);
});

test("a broken profile ranks as published picks and does not throw", () => {
  const pack = {
    items: [dayItem(1), dayItem(2)],
    candidates: [dayItem(1), dayItem(2), dayItem(3, { title: "Typography notes" })],
  };
  assert.doesNotThrow(() => rankFor({ seeds: { people: "x" } }, pack));
  const ranked = safeRankFor({ seeds: { people: "x" } }, pack);
  assert.equal(ranked.personal, false);
  assert.deepEqual(ranked.items.map((it) => it.id), ["item-1", "item-2"]);
});

test("one bad profile still lets the valid reader get a personal mail", () => {
  const pack = {
    label: "5–11 November 2026",
    items: [dayItem(1, { title: "Generic news" }), dayItem(2, { title: "Other news" })],
    candidates: [
      dayItem(1, { title: "Generic news" }),
      dayItem(2, { title: "Other news" }),
      dayItem(3, { title: "Typography and kerning", score: 4 }),
    ],
  };
  const readers = [
    { profile: { seeds: { people: "x" } }, jobs: true, email: "bad@example.com" },
    {
      profile: {
        ratings: { x: { r: 1, title: "Typography and kerning notes", url: "https://c.example/old" } },
        seeds: { people: [], resources: [], articles: [] },
      },
      jobs: true,
      email: "good@example.com",
    },
  ];
  const out = mailsForReaders(readers, pack, []);
  assert.equal(out.length, 2);
  assert.equal(out[0].ok, true);
  assert.equal(out[1].ok, true);
  assert.equal(out[0].ranked.personal, false);
  assert.equal(out[1].ranked.personal, true);
  assert.match(out[0].mail.text, /The last seven days as published/);
  assert.match(out[1].mail.text, /ranked by your taste/);
  assert.doesNotMatch(JSON.stringify(out), /bad@example.com|good@example.com/);
});

test("letter Python env keeps only the needed keys", () => {
  const env = letterPythonEnv({
    PATH: "/usr/bin",
    ANTHROPIC_API_KEY: "anth",
    KERNING_TLDR_MODEL: "model",
    HTTPS_PROXY: "http://proxy.example:8080",
    SUPABASE_SERVICE_ROLE_KEY: "service-role",
    RESEND_API_KEY: "resend",
    HOME: "/tmp",
  });
  assert.equal(env.PATH, "/usr/bin");
  assert.equal(env.ANTHROPIC_API_KEY, "anth");
  assert.equal(env.KERNING_TLDR_MODEL, "model");
  assert.equal(env.HTTPS_PROXY, "http://proxy.example:8080");
  assert.equal(env.HOME, "/tmp");
  assert.equal(env.SUPABASE_SERVICE_ROLE_KEY, undefined);
  assert.equal(env.RESEND_API_KEY, undefined);
});

test("PostgREST return=minimal empty body is a successful write", () => {
  assert.equal(parseRestBody(201, ""), null);
  assert.equal(parseRestBody(200, ""), null);
  assert.equal(parseRestBody(204, ""), null);
  assert.deepEqual(parseRestBody(200, "[]"), []);
  assert.deepEqual(parseRestBody(200, '[{"user_id":"a"}]'), [{ user_id: "a" }]);
});

test("applySendState ignores a client-writable last_sent_week once send state exists", () => {
  const prefs = [
    { user_id: "a", last_sent_week: null },
    { user_id: "b", last_sent_week: "2026-W01" },
  ];
  const merged = applySendState(prefs, { a: "2026-W10" });
  assert.equal(merged[0].last_sent_week, "2026-W10");
  assert.equal(merged[1].last_sent_week, null);
  assert.equal(applySendState(prefs, null)[1].last_sent_week, "2026-W01");
});

test("email links drop javascript and data URLs", () => {
  const pack = { label: "Week", items: [] };
  const ranked = {
    personal: false,
    items: [{ id: "x", title: "Bad", url: "javascript:alert(1)", reasons: [] }],
  };
  const mail = render(pack, ranked, "javascript:alert(1)", null, [{
    id: "j",
    title: "Role",
    company: "Co",
    location: "City",
    url: "data:text/html,hi",
    posted_at: 1,
  }]);
  assert.doesNotMatch(mail.html, /javascript:/i);
  assert.doesNotMatch(mail.html, /data:text\/html/i);
  assert.match(mail.html, /href="#"/);
});
