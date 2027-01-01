#!/usr/bin/env node
// Weekly email: the last seven closed days, ranked by each opted-in reader's
// taste, plus design jobs posted in that window, sent on their chosen weekday
// and Morning / Afternoon / Evening.
//
//   node scripts/weekly_email.mjs [--dry-run] [--days state/days] [--jobs state/jobs.json] [--out out]
//   node scripts/weekly_email.mjs --dry-run --digest state/digest.json --jobs data/jobs.json --profile kerning-profile.json --to you@example.com
//
// With ANTHROPIC_API_KEY set, each reader gets a one-page letter about their
// own stories. Without it, or when the letter fails, the email is the list.
//
// Env: SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, RESEND_API_KEY, KERNING_MAIL_FROM,
// KERNING_MAIL_ONLY, KERNING_SITE_URL, ANTHROPIC_API_KEY. The repo is public, so
// logs carry counts, never addresses.

import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const require = createRequire(import.meta.url);
const {
  buildWeights, personalize, hasLearnedTaste, domainOf, diversifyItems,
} = require("../taste.js");
const {
  jobRoleKeys, jobSeniorityKey, jobLocationKeys,
  JOB_LOC_LABELS, JOB_ROLE_LABELS, JOB_SENIORITY_LABELS,
} = require("../jobs-filter.js");

const SUPABASE_URL = process.env.SUPABASE_URL || "https://qypugamdqsykhkqwtmxi.supabase.co";
const SITE_URL = (process.env.KERNING_SITE_URL || "https://www.kerningdigest.com/").replace(/\/?$/, "/");
const JOBS_URL = SITE_URL.replace(/\/$/, "") + "/jobs";
const FROM = process.env.KERNING_MAIL_FROM || "Kerning <onboarding@resend.dev>";
const ONLY = (process.env.KERNING_MAIL_ONLY || "").trim().toLowerCase();
const DIGEST_TZ = process.env.DIGEST_TZ || "Europe/Prague";
const DEFAULT_TZ = "Europe/Prague";
const SLOT_HOURS = { morning: 8, afternoon: 13, evening: 18 };
const WEEKDAY_SHORT = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };
const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
const WEEKLY_LIMIT = 12;
const CANDIDATE_LIMIT = 60;
const JOBS_LIMIT = 5;
const JOBS_DAYS = 7;

function zonedParts(date, tz) {
  const fmt = new Intl.DateTimeFormat("en-US", {
    timeZone: tz,
    weekday: "short",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  const parts = {};
  fmt.formatToParts(date).forEach((p) => { parts[p.type] = p.value; });
  return {
    year: +parts.year,
    month: +parts.month,
    day: +parts.day,
    hour: +parts.hour,
    minute: +parts.minute,
    dow: WEEKDAY_SHORT[parts.weekday],
  };
}

function isoWeekMinutes(parts) {
  const offset = parts.dow === 0 ? 6 : parts.dow - 1;
  return offset * 24 * 60 + parts.hour * 60 + parts.minute;
}

function addCalendarDays(ymd, delta) {
  const [y, m, d] = ymd.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + delta));
  return dt.toISOString().slice(0, 10);
}

function lastClosedDates(now, tz, n) {
  tz = tz || DIGEST_TZ;
  n = n == null ? 7 : n;
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: tz }).format(now);
  const dates = [];
  for (let i = n; i >= 1; i--) dates.push(addCalendarDays(today, -i));
  return dates;
}

function isoWeekIdFromParts(parts) {
  const isoDow = parts.dow === 0 ? 7 : parts.dow;
  const utc = Date.UTC(parts.year, parts.month - 1, parts.day);
  const thu = new Date(utc + (4 - isoDow) * 86400000);
  const y = thu.getUTCFullYear();
  const jan4 = new Date(Date.UTC(y, 0, 4));
  const jan4Iso = jan4.getUTCDay() === 0 ? 7 : jan4.getUTCDay();
  const week1Mon = Date.UTC(y, 0, 4) - (jan4Iso - 1) * 86400000;
  const week = 1 + Math.round(
    (Date.UTC(y, thu.getUTCMonth(), thu.getUTCDate()) - week1Mon) / 604800000);
  return y + "-W" + String(week).padStart(2, "0");
}

function isoWeekId(now, tz) {
  tz = tz || DIGEST_TZ;
  return isoWeekIdFromParts(zonedParts(now, tz));
}

function readerTz(pref) {
  return (pref && pref.timezone) || DEFAULT_TZ;
}

function readerWeekId(pref, now) {
  let tz = readerTz(pref);
  let parts;
  try { parts = zonedParts(now, tz); }
  catch (e) { parts = zonedParts(now, DEFAULT_TZ); }
  return isoWeekIdFromParts(parts);
}

function readerDue(pref, now, isoWeek) {
  if (!pref || pref.weekly === false) return false;
  const weekId = isoWeek || readerWeekId(pref, now);
  if (weekId && pref.last_sent_week === weekId) return false;
  let tz = readerTz(pref);
  let parts;
  try { parts = zonedParts(now, tz); }
  catch (e) { parts = zonedParts(now, DEFAULT_TZ); }
  const wantDow = pref.send_dow == null || pref.send_dow === "" ? 1 : Number(pref.send_dow);
  const slot = SLOT_HOURS[pref.send_slot] != null ? pref.send_slot : "morning";
  const wantHour = SLOT_HOURS[slot];
  const nowMin = isoWeekMinutes(parts);
  const wantMin = (wantDow === 0 ? 6 : wantDow - 1) * 24 * 60 + wantHour * 60;
  return nowMin >= wantMin;
}

function weekLabel(startYmd, endYmd) {
  const [sy, sm, sd] = startYmd.split("-").map(Number);
  const [ey, em, ed] = endYmd.split("-").map(Number);
  const sMonth = MONTHS[sm - 1];
  const eMonth = MONTHS[em - 1];
  if (sm === em && sy === ey) return sd + "\u2013" + ed + " " + sMonth + " " + sy;
  if (sy === ey) return sd + " " + sMonth + " \u2013 " + ed + " " + eMonth + " " + ey;
  return sd + " " + sMonth + " " + sy + " \u2013 " + ed + " " + eMonth + " " + ey;
}

function dayEntry(daysMap, dateStr, daysDir) {
  if (daysMap && daysMap[dateStr]) return daysMap[dateStr];
  if (!daysDir) return null;
  const path = join(daysDir, dateStr + ".json");
  if (!existsSync(path)) return null;
  try {
    const data = JSON.parse(readFileSync(path, "utf8"));
    return data && typeof data === "object" ? data : null;
  } catch (e) {
    return null;
  }
}

function packFromDays(daysMap, dates, daysDir) {
  const seen = new Set();
  const merged = [];
  for (let i = 0; i < dates.length; i++) {
    const entry = dayEntry(daysMap, dates[i], daysDir);
    const items = (entry && entry.items) || [];
    for (let j = 0; j < items.length; j++) {
      const it = items[j];
      const url = it.url || "";
      if (!url || seen.has(url)) continue;
      seen.add(url);
      merged.push(it);
    }
  }
  merged.sort((a, b) => (Number(b.score) || 0) - (Number(a.score) || 0));
  const ranked = merged.map((it) => Object.assign({}, it, {
    id: it.id || it.url,
    sources: it.sources && it.sources.length ? it.sources : ["unknown"],
  }));
  const picked = diversifyItems(ranked, WEEKLY_LIMIT);
  const urls = new Set(picked.map((p) => p.url));
  const items = merged.filter((it) => urls.has(it.url))
    .sort((a, b) => (Number(b.score) || 0) - (Number(a.score) || 0))
    .slice(0, WEEKLY_LIMIT);

  const candSeen = new Set();
  const candidates = [];
  for (let i = 0; i < dates.length; i++) {
    const entry = dayEntry(daysMap, dates[i], daysDir);
    const pool = (entry && (entry.candidates || entry.items)) || [];
    for (let j = 0; j < pool.length; j++) {
      const it = pool[j];
      const url = it.url || "";
      if (!url || candSeen.has(url)) continue;
      candSeen.add(url);
      candidates.push(it);
    }
  }
  candidates.sort((a, b) => (Number(b.score) || 0) - (Number(a.score) || 0));
  const cands = candidates.slice(0, CANDIDATE_LIMIT);
  const candUrls = new Set(cands.map((it) => it.url));
  for (let i = 0; i < items.length; i++) {
    if (!candUrls.has(items[i].url)) cands.push(items[i]);
  }

  const start = dates[0] || "";
  const end = dates[dates.length - 1] || "";
  const label = start && end ? weekLabel(start, end) : "The last seven days";
  return {
    label: label,
    week_label: label,
    period_start: start,
    period_end: end,
    week_start: start,
    week_end: end,
    items: items,
    candidates: cands,
  };
}

function loadDaysMap(daysDir) {
  const indexPath = join(daysDir, "index.json");
  if (!existsSync(indexPath)) return {};
  try {
    const data = JSON.parse(readFileSync(indexPath, "utf8"));
    if (data && data.days && typeof data.days === "object") return data.days;
  } catch (e) {}
  return {};
}

function loadRollingPack(daysDir, now) {
  const dates = lastClosedDates(now, DIGEST_TZ, 7);
  return packFromDays(loadDaysMap(daysDir), dates, daysDir);
}

export {
  SLOT_HOURS, readerDue, lastClosedDates, packFromDays, weekLabel, isoWeekId,
  readerWeekId, render, recentJobs, resolveJobsPath, loadJobs, filterJobsForPref,
  WEEKLY_LIMIT, CANDIDATE_LIMIT, JOBS_LIMIT, JOBS_DAYS,
  normalizeProfile, rankFor, safeRankFor, publishedRank, mailsForReaders,
  letterPythonEnv, safeHref, isHttpUrl, applySendState, parseRestBody,
};

function parseArgs(argv) {
  const args = { dryRun: false, digest: "", days: "", jobs: "", out: "out", profile: "", to: "" };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--dry-run") args.dryRun = true;
    else if (a === "--digest") args.digest = argv[++i];
    else if (a === "--days") args.days = argv[++i];
    else if (a === "--jobs") args.jobs = argv[++i];
    else if (a === "--out") args.out = argv[++i];
    else if (a === "--profile") args.profile = argv[++i];
    else if (a === "--to") args.to = argv[++i];
    else throw new Error("Unknown argument: " + a);
  }
  return args;
}

function resolveJobsPath(args) {
  if (args.jobs) return args.jobs;
  if (args.days) return join(dirname(resolve(args.days)), "jobs.json");
  return join(ROOT, "data", "jobs.json");
}

function recentJobs(items, now, limit) {
  const cutoff = ((now && now.getTime ? now.getTime() : Date.now()) / 1000) - JOBS_DAYS * 86400;
  const list = (items || [])
    .filter((j) => Number(j.posted_at || 0) >= cutoff && j.title && isHttpUrl(j.url))
    .sort((a, b) => Number(b.posted_at || 0) - Number(a.posted_at || 0));
  const cap = limit === undefined ? JOBS_LIMIT : limit;
  return cap == null ? list : list.slice(0, cap);
}

function normalizePrefFacet(raw, labels) {
  if (!Array.isArray(raw)) return [];
  return raw.filter((v) => v && labels[v]);
}

function filterJobsForPref(items, pref) {
  if (pref && pref.jobs === false) return [];
  const locs = normalizePrefFacet(pref && pref.jobs_locations, JOB_LOC_LABELS);
  const roles = normalizePrefFacet(pref && pref.jobs_roles, JOB_ROLE_LABELS);
  const levels = normalizePrefFacet(pref && pref.jobs_seniority, JOB_SENIORITY_LABELS);
  const filtered = (items || []).filter((it) => {
    if (locs.length) {
      const locKeys = jobLocationKeys(it && it.location);
      if (!locKeys.some((key) => locs.indexOf(key) >= 0)) return false;
    }
    if (roles.length) {
      const keys = jobRoleKeys(it && it.title);
      if (!keys.some((key) => roles.indexOf(key) >= 0)) return false;
    }
    if (levels.length && levels.indexOf(jobSeniorityKey(it && it.title)) < 0) return false;
    return true;
  });
  return filtered.slice(0, JOBS_LIMIT);
}

function loadJobs(args, now) {
  const path = resolveJobsPath(args);
  if (!existsSync(path)) return [];
  try {
    const data = JSON.parse(readFileSync(path, "utf8"));
    // Uncapped pool; filterJobsForPref applies the per-reader cap.
    return recentJobs((data && data.items) || [], now, null);
  } catch (e) {
    console.error("jobs: could not read " + path);
    return [];
  }
}

function redact(s) {
  return String(s).replace(/[^\s@"'<>]+@[^\s@"'<>]+\.[a-z]{2,}/gi, "[email]");
}

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function isHttpUrl(url) {
  const raw = String(url || "");
  if (!raw || /\s/.test(raw)) return false;
  try {
    const parsed = new URL(raw);
    return (parsed.protocol === "http:" || parsed.protocol === "https:") && Boolean(parsed.host);
  } catch (e) {
    return false;
  }
}

function safeHref(url) {
  return isHttpUrl(url) ? String(url) : "#";
}

function applySendState(prefs, states) {
  if (!states) return prefs;
  return (prefs || []).map((row) => Object.assign({}, row, {
    last_sent_week: Object.prototype.hasOwnProperty.call(states, row.user_id)
      ? states[row.user_id]
      : null,
  }));
}

// Same shape as mapDigestItems() in index.html.
function mapItems(items) {
  return (items || []).map((it) => ({
    id: String(it.id),
    title: it.title,
    url: it.url,
    hn: it.hn || it.url,
    points: it.points || 0,
    comments: it.comments || 0,
    created_at_i: it.created_at_i,
    sources: it.sources || [],
    authors: it.authors || [],
    reasons: (it.why || []).map((w) => [w, 1]),
    score: it.score || 0,
    total: it.score || 0,
  }));
}

const PROFILE_LIMITS = {
  ratings: 10000,
  saved: 2000,
  people: 1000,
  articles: 500,
  resources: 300,
  links: 20,
  authors: 8,
  id: 240,
  title: 500,
  url: 2048,
  handle: 120,
  name: 200,
};

function isPlainObject(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

function clipStr(v, n) {
  if (typeof v !== "string" && typeof v !== "number") return "";
  const s = String(v);
  return s.length > n ? s.slice(0, n) : s;
}

function clipList(arr, n) {
  return Array.isArray(arr) ? arr.slice(0, n) : [];
}

function normalizeAuthors(raw) {
  return clipList(raw, PROFILE_LIMITS.authors)
    .map((a) => clipStr(a, PROFILE_LIMITS.name))
    .filter(Boolean);
}

function normalizeRating(rec) {
  if (!isPlainObject(rec)) return null;
  const r = Number(rec.r);
  if (!Number.isFinite(r) || r === 0) return null;
  return {
    r: r,
    title: clipStr(rec.title, PROFILE_LIMITS.title),
    url: clipStr(rec.url, PROFILE_LIMITS.url),
    authors: normalizeAuthors(rec.authors),
  };
}

function normalizeSavedItem(it) {
  if (!isPlainObject(it)) return null;
  const id = clipStr(it.id, PROFILE_LIMITS.id);
  const url = clipStr(it.url, PROFILE_LIMITS.url);
  if (!id && !url) return null;
  return {
    id: id || url,
    title: clipStr(it.title, PROFILE_LIMITS.title),
    url: url,
    authors: normalizeAuthors(it.authors),
  };
}

function normalizeLink(lnk) {
  if (!isPlainObject(lnk)) return null;
  const url = clipStr(lnk.url, PROFILE_LIMITS.url);
  if (!url) return null;
  return { url: url, title: clipStr(lnk.title, PROFILE_LIMITS.title) };
}

function normalizePerson(p) {
  if (!isPlainObject(p)) return null;
  const handle = clipStr(p.handle, PROFILE_LIMITS.handle);
  if (!handle) return null;
  const out = {
    handle: handle,
    links: clipList(p.links, PROFILE_LIMITS.links).map(normalizeLink).filter(Boolean),
  };
  if (p.id) out.id = clipStr(p.id, PROFILE_LIMITS.id);
  if (p.network) out.network = clipStr(p.network, 40);
  if (p.pack) out.pack = clipStr(p.pack, 40);
  if (p.name) out.name = clipStr(p.name, PROFILE_LIMITS.name);
  if (p.addedAt != null && Number.isFinite(Number(p.addedAt))) out.addedAt = Number(p.addedAt);
  return out;
}

function normalizeArticle(a) {
  if (!isPlainObject(a)) return null;
  const url = clipStr(a.url, PROFILE_LIMITS.url);
  if (!url) return null;
  return {
    id: clipStr(a.id, PROFILE_LIMITS.id) || ("art:" + url),
    url: url,
    title: clipStr(a.title, PROFILE_LIMITS.title),
  };
}

function normalizeResource(r) {
  if (!isPlainObject(r)) return null;
  const url = clipStr(r.url || r.feed, PROFILE_LIMITS.url);
  const name = clipStr(r.name, PROFILE_LIMITS.name);
  if (!url && !name) return null;
  return {
    id: clipStr(r.id, PROFILE_LIMITS.id),
    kind: clipStr(r.kind, 40),
    name: name,
    url: clipStr(r.url, PROFILE_LIMITS.url),
    feed: clipStr(r.feed, PROFILE_LIMITS.url),
    repo: clipStr(r.repo, PROFILE_LIMITS.url),
  };
}

function normalizeProfile(p) {
  const src = isPlainObject(p) ? p : {};
  const seedsIn = isPlainObject(src.seeds) ? src.seeds : {};
  const ratingsIn = isPlainObject(src.ratings) ? src.ratings : {};
  const ratings = {};
  Object.keys(ratingsIn).slice(0, PROFILE_LIMITS.ratings).forEach((id) => {
    const rec = normalizeRating(ratingsIn[id]);
    const key = clipStr(id, PROFILE_LIMITS.id);
    if (rec && key) ratings[key] = rec;
  });
  return {
    ratings: ratings,
    saved: clipList(src.saved, PROFILE_LIMITS.saved).map(normalizeSavedItem).filter(Boolean),
    seeds: {
      people: clipList(seedsIn.people, PROFILE_LIMITS.people).map(normalizePerson).filter(Boolean),
      resources: clipList(seedsIn.resources, PROFILE_LIMITS.resources).map(normalizeResource).filter(Boolean),
      articles: clipList(seedsIn.articles, PROFILE_LIMITS.articles).map(normalizeArticle).filter(Boolean),
    },
  };
}

function publishedRank(pack) {
  return { items: mapItems((pack && pack.items) || []), personal: false };
}

function rankFor(profile, pack) {
  const picks = mapItems(pack.items);
  const candidates = pack.candidates && pack.candidates.length ? mapItems(pack.candidates) : picks.slice();
  const p = normalizeProfile(profile);
  const weights = buildWeights(p, candidates);
  return { items: personalize(p, weights, candidates, picks), personal: hasLearnedTaste(p, weights) };
}

function safeRankFor(profile, pack) {
  try {
    return rankFor(profile, pack);
  } catch (e) {
    console.error("rank: using published picks");
    return publishedRank(pack);
  }
}

function readerMail(reader, pack, ranked, unsubUrl, letter, jobPool) {
  const jobs = filterJobsForPref(jobPool, reader);
  return render(pack, ranked, unsubUrl, letter, jobs);
}

function mailsForReaders(readers, pack, jobPool) {
  return (readers || []).map((reader) => {
    const ranked = safeRankFor(reader && reader.profile, pack);
    try {
      return { ok: true, ranked: ranked, mail: readerMail(reader, pack, ranked, "", null, jobPool) };
    } catch (e) {
      console.error("reader mail failed");
      return { ok: false, ranked: publishedRank(pack), mail: null };
    }
  });
}

function itemMeta(it) {
  const bits = [domainOf(it.url)];
  const why = (it.reasons || []).map((r) => r[0]).filter(Boolean);
  if (why.length) bits.push(why[0]);
  return bits.filter(Boolean).join(" \u00b7 ");
}

// Mail apps turn bare domains into blue links; an explicit grey link keeps the row one colour.
function itemMetaHtml(it) {
  const domain = domainOf(it.url);
  const why = (it.reasons || []).map((r) => r[0]).filter(Boolean);
  const bits = [];
  if (domain) {
    bits.push(`<a href="${esc(safeHref(it.url))}" style="color:#6b6b6b;text-decoration:none;">${esc(domain)}</a>`);
  }
  if (why.length) bits.push(esc(why[0]));
  return bits.join(" &middot; ");
}

function siteHtml(it) {
  const domain = domainOf(it.url);
  if (!domain) return "";
  return `<a href="${esc(safeHref(it.url))}" style="color:#6b6b6b;text-decoration:none;">${esc(domain)}</a>`;
}

function noteFor(notes, it) {
  const text = notes && typeof notes[it.id] === "string" ? notes[it.id].trim() : "";
  return text;
}

const LETTER_KICKER = {
  personal: "The last seven days, in your order.",
  published: "The last seven days as published.",
};

function listRows(items) {
  return items.map((it, i) => `
          <tr>
            <td style="width:32px;vertical-align:top;padding:0 0 18px;font-variant-numeric:tabular-nums;">
              <span style="font-size:16px;line-height:22px;color:#8a8a8a;">${String(i + 1).padStart(2, "0")}</span>
            </td>
            <td style="vertical-align:top;padding:0 0 18px;">
              <a href="${esc(safeHref(it.url))}" style="color:#1a1a1a;text-decoration:none;font-size:16px;line-height:22px;font-weight:500;letter-spacing:-0.01em;">${esc(it.title)}</a>
              <div style="font-size:13px;line-height:1.5;color:#6b6b6b;padding-top:3px;">${itemMetaHtml(it)}</div>
            </td>
          </tr>`).join("");
}

function letterRows(items, notes) {
  return items.map((it) => {
    const note = noteFor(notes, it);
    const body = note
      ? `\n              <div style="font-size:15px;line-height:1.5;padding-top:6px;">${esc(note)}</div>`
      : "";
    return `
          <tr>
            <td colspan="2" style="vertical-align:top;padding:0 0 22px;">
              <a href="${esc(safeHref(it.url))}" style="color:#1a1a1a;text-decoration:none;font-size:16px;line-height:1.4;font-weight:500;letter-spacing:-0.01em;">${esc(it.title)}</a>${body}
              <div style="font-size:13px;line-height:1.5;color:#6b6b6b;padding-top:3px;">${siteHtml(it)}</div>
            </td>
          </tr>`;
  }).join("");
}

function jobMeta(job) {
  return [job.company, job.location].map((s) => String(s || "").trim()).filter(Boolean).join(" \u00b7 ");
}

function jobMetaHtml(job) {
  return [job.company, job.location]
    .map((s) => esc(String(s || "").trim()))
    .filter(Boolean)
    .join(" &middot; ");
}

function jobsRows(jobs) {
  if (!jobs || !jobs.length) return "";
  const jobsUrl = JOBS_URL;
  const heading = `
          <tr>
            <td colspan="2" style="padding:32px 0 16px;border-top:1px solid #dcdad5;">
              <span style="font-size:14px;font-weight:600;letter-spacing:-0.01em;color:#1a1a1a;">Jobs last seven days</span>
              <span style="font-size:13px;color:#8a8a8a;"> &middot; </span>
              <a href="${esc(safeHref(jobsUrl))}" style="font-size:13px;color:#8a8a8a;text-decoration:none;">See all</a>
            </td>
          </tr>`;
  const rows = jobs.map((job) => {
    const meta = jobMetaHtml(job);
    const metaDiv = meta
      ? `\n              <div style="font-size:13px;line-height:1.5;color:#6b6b6b;padding-top:3px;">${meta}</div>`
      : "";
    return `
          <tr>
            <td colspan="2" style="vertical-align:top;padding:0 0 16px;">
              <a href="${esc(safeHref(job.url))}" style="color:#1a1a1a;text-decoration:none;font-size:16px;line-height:1.4;font-weight:500;letter-spacing:-0.01em;">${esc(job.title)}</a>${metaDiv}
            </td>
          </tr>`;
  }).join("");
  return heading + rows;
}

function jobsText(jobs) {
  if (!jobs || !jobs.length) return [];
  const lines = ["Jobs last seven days", "See all: " + JOBS_URL, ""];
  jobs.forEach((job) => {
    lines.push(job.title);
    const meta = jobMeta(job);
    if (meta) lines.push(meta);
    lines.push(job.url);
    lines.push("");
  });
  return lines;
}

function render(pack, ranked, unsubUrl, letter, jobs) {
  const label = pack.label || pack.week_label || "The last seven days";
  const intro = ranked.personal
    ? "The last seven days, ranked by your taste."
    : "The last seven days as published. Rate a few stories on Kerning and next week\u2019s email follows your taste.";
  const opening = letter && typeof letter.opening === "string" ? letter.opening.trim() : "";
  const notes = letter && letter.notes && typeof letter.notes === "object" && !Array.isArray(letter.notes)
    ? letter.notes : null;
  const useLetter = !!(opening && notes);
  const kicker = LETTER_KICKER[ranked.personal ? "personal" : "published"];
  const subject = "Kerning \u00b7 " + label;
  const jobList = jobs || [];

  const rows = useLetter ? letterRows(ranked.items, notes) : listRows(ranked.items);
  const jobsBlock = jobsRows(jobList);
  const ctaBtn = (href, pad, label) => `
          <tr>
            <td colspan="2" style="padding:${pad};">
              <a href="${esc(safeHref(href))}" style="display:inline-block;background:#1a1a1a;color:#ffffff;text-decoration:none;font-size:15px;font-weight:500;padding:12px 22px;border-radius:999px;">${esc(label)}</a>
            </td>
          </tr>`;
  const digestCta = ctaBtn(SITE_URL, "14px 0 48px", "Open Kerning");
  const jobsCta = ctaBtn(JOBS_URL, "14px 0 32px", "See more jobs");
  const lead = useLetter
    ? `
          <tr>
            <td colspan="2" style="font-size:14px;line-height:1.5;color:#6b6b6b;padding:0 0 12px;">${esc(kicker)}</td>
          </tr>
          <tr>
            <td colspan="2" style="font-size:16px;line-height:1.55;letter-spacing:-0.01em;padding:0 0 28px;">${esc(opening)}</td>
          </tr>`
    : `
          <tr>
            <td colspan="2" style="font-size:16px;line-height:1.5;letter-spacing:-0.01em;padding:0 0 28px;">${esc(intro)}</td>
          </tr>`;

  const footer = unsubUrl
    ? `You get this because you turned on the newsletter in your Kerning account.<br>
              <a href="${esc(safeHref(unsubUrl))}" style="color:#8a8a8a;">Unsubscribe</a> &middot; <a href="${esc(safeHref(SITE_URL))}" style="color:#8a8a8a;">${esc(SITE_URL.replace(/^https?:\/\//, "").replace(/\/$/, ""))}</a>`
    : `Preview. <a href="${esc(safeHref(SITE_URL))}" style="color:#8a8a8a;">${esc(SITE_URL)}</a>`;

  const html = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="format-detection" content="telephone=no, date=no, address=no, email=no, url=no">
  <meta name="x-apple-disable-message-reformatting">
  <title>${esc(subject)}</title>
</head>
<body style="margin:0;padding:0;background:#f4f3f0;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f3f0;">
    <tr>
      <td align="center" style="padding:48px 20px;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif;color:#1a1a1a;">
          <tr>
            <td colspan="2" style="font-size:28px;font-weight:600;letter-spacing:-0.04em;padding:0 0 6px;">Kerning</td>
          </tr>
          <tr>
            <td colspan="2" style="font-size:14px;color:#6b6b6b;padding:0 0 20px;">${esc(label)}</td>
          </tr>${lead}${rows}${digestCta}${jobsBlock}${jobsCta}
          <tr>
            <td colspan="2" style="font-size:13px;line-height:1.55;color:#8a8a8a;border-top:1px solid #dcdad5;padding:20px 0 0;">
              ${footer}
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
`;

  const textItems = useLetter
    ? ranked.items.map((it) => {
      const lines = [it.title];
      const note = noteFor(notes, it);
      if (note) lines.push(note);
      const site = domainOf(it.url);
      if (site) lines.push(site);
      lines.push(it.url);
      return lines.join("\n");
    })
    : ranked.items.map((it, i) => (i + 1) + ". " + it.title + "\n   " + it.url + "\n   " + itemMeta(it));
  const text = [
    "Kerning", label, "", useLetter ? kicker : intro, "",
    ...(useLetter ? [opening, ""] : []),
    ...textItems,
    "",
    "Open Kerning: " + SITE_URL,
    "",
    ...jobsText(jobList),
    "See more jobs: " + JOBS_URL,
    unsubUrl ? "Unsubscribe: " + unsubUrl : "",
  ].join("\n");

  return { subject: subject, html: html, text: text };
}

// PostgREST writes with Prefer: return=minimal answer 201/200 and an empty
// body, not 204. JSON.parse("") throws "Unexpected end of JSON input".
function parseRestBody(status, text) {
  if (status === 204 || !text) return null;
  return JSON.parse(text);
}

async function supabase(path, init) {
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!key) throw new Error("SUPABASE_SERVICE_ROLE_KEY is not set");
  const res = await fetch(SUPABASE_URL + "/rest/v1/" + path, Object.assign({}, init, {
    headers: Object.assign({
      apikey: key,
      Authorization: "Bearer " + key,
      "Content-Type": "application/json",
    }, (init && init.headers) || {}),
  }));
  const text = await res.text();
  if (!res.ok) throw new Error("Supabase " + path.split("?")[0] + " failed: " + res.status + " " + text);
  return parseRestBody(res.status, text);
}

async function loadPrefs() {
  const selects = [
    "user_id,email,unsub_token,last_sent_week,send_dow,send_slot,timezone,jobs,jobs_locations,jobs_roles,jobs_seniority",
    "user_id,email,unsub_token,last_sent_week,send_dow,send_slot,timezone",
    "user_id,email,unsub_token,last_sent_week",
    "user_id,email,unsub_token,send_dow,send_slot,timezone,jobs,jobs_locations,jobs_roles,jobs_seniority",
    "user_id,email,unsub_token",
  ];
  let lastErr;
  for (const cols of selects) {
    try {
      return await supabase("email_prefs?weekly=eq.true&select=" + cols);
    } catch (err) {
      lastErr = err;
      const msg = String(err.message || err);
      if (!/jobs|jobs_locations|jobs_roles|jobs_seniority|send_dow|send_slot|timezone|last_sent_week|42703|PGRST204/i.test(msg)) {
        throw err;
      }
    }
  }
  throw lastErr;
}

async function loadSendState(ids) {
  if (!ids.length) return {};
  try {
    const rows = await supabase(
      "email_send_state?select=user_id,last_sent_week&user_id=in.(" + ids.join(",") + ")"
    );
    const byId = {};
    (rows || []).forEach((r) => { byId[r.user_id] = r.last_sent_week; });
    return byId;
  } catch (err) {
    const msg = String(err.message || err);
    if (/email_send_state|PGRST205|42P01|Could not find the table/i.test(msg)) return null;
    throw err;
  }
}

async function markSent(userId, weekId) {
  const stamp = new Date().toISOString();
  try {
    await supabase("email_send_state", {
      method: "POST",
      headers: { Prefer: "resolution=merge-duplicates,return=minimal" },
      body: JSON.stringify({ user_id: userId, last_sent_week: weekId, updated_at: stamp }),
    });
  } catch (err) {
    const msg = String(err.message || err);
    if (!/email_send_state|PGRST205|42P01|Could not find the table/i.test(msg)) throw err;
    await supabase("email_prefs?user_id=eq." + userId, {
      method: "PATCH",
      headers: { Prefer: "return=minimal" },
      body: JSON.stringify({ last_sent_week: weekId }),
    });
    return;
  }
  try {
    await supabase("email_prefs?user_id=eq." + userId, {
      method: "PATCH",
      headers: { Prefer: "return=minimal" },
      body: JSON.stringify({ last_sent_week: weekId }),
    });
  } catch (err) {
    const msg = String(err.message || err);
    if (!/last_sent_week|42703|PGRST204/i.test(msg)) throw err;
  }
}

async function loadReaders(now) {
  const prefs = await loadPrefs();
  const states = await loadSendState(prefs.map((r) => r.user_id));
  const merged = applySendState(prefs, states);
  const due = merged.filter((r) => readerDue(r, now));
  if (!due.length) return [];
  const ids = due.map((r) => r.user_id).join(",");
  const rows = await supabase("profiles?select=user_id,data&user_id=in.(" + ids + ")");
  const byId = {};
  rows.forEach((r) => { byId[r.user_id] = r.data; });
  return due.map((r) => ({
    userId: r.user_id,
    email: r.email,
    timezone: r.timezone,
    unsubUrl: SITE_URL + "?unsubscribe=" + encodeURIComponent(r.unsub_token),
    profile: byId[r.user_id] || {},
    jobs: r.jobs !== false,
    jobs_locations: normalizePrefFacet(r.jobs_locations, JOB_LOC_LABELS),
    jobs_roles: normalizePrefFacet(r.jobs_roles, JOB_ROLE_LABELS),
    jobs_seniority: normalizePrefFacet(r.jobs_seniority, JOB_SENIORITY_LABELS),
  }));
}

async function send(reader, mail) {
  const key = process.env.RESEND_API_KEY;
  if (!key) throw new Error("RESEND_API_KEY is not set");
  const res = await fetch("https://api.resend.com/emails", {
    method: "POST",
    headers: { Authorization: "Bearer " + key, "Content-Type": "application/json" },
    body: JSON.stringify({
      from: FROM,
      to: [reader.email],
      subject: mail.subject,
      html: mail.html,
      text: mail.text,
      headers: { "List-Unsubscribe": "<" + reader.unsubUrl + ">" },
    }),
  });
  if (!res.ok) throw new Error("Resend " + res.status + " " + (await res.text()));
}

function pythonBin() {
  if (process.env.KERNING_PYTHON) return process.env.KERNING_PYTHON;
  const venv = join(ROOT, ".venv", "bin", "python");
  if (existsSync(venv)) return venv;
  return "python3";
}

const LETTER_ENV_KEYS = [
  "PATH",
  "ANTHROPIC_API_KEY",
  "KERNING_TLDR_MODEL",
  "HOME",
  "LANG",
  "LC_ALL",
  "LC_CTYPE",
  "TZ",
  "TMPDIR",
  "TMP",
  "TEMP",
  "SSL_CERT_FILE",
  "SSL_CERT_DIR",
  "REQUESTS_CA_BUNDLE",
  "CURL_CA_BUNDLE",
  "HTTP_PROXY",
  "HTTPS_PROXY",
  "NO_PROXY",
  "ALL_PROXY",
  "http_proxy",
  "https_proxy",
  "no_proxy",
  "all_proxy",
];

function letterPythonEnv(src) {
  src = src || process.env;
  const env = {};
  for (let i = 0; i < LETTER_ENV_KEYS.length; i++) {
    const key = LETTER_ENV_KEYS[i];
    if (src[key]) env[key] = src[key];
  }
  if (!env.PATH) env.PATH = "/usr/bin:/bin";
  return env;
}

// One process writes every reader's letter. {} means each email stays a list.
function lettersFor(groups) {
  let run;
  try {
    run = spawnSync(pythonBin(), ["-m", "kerning_lib.letter"], {
      input: JSON.stringify(groups),
      encoding: "utf8",
      cwd: ROOT,
      timeout: 9 * 60 * 1000,
      env: letterPythonEnv(),
    });
  } catch (err) {
    console.error("letter: " + redact(err.message));
    return {};
  }
  if (!run || run.error || run.status !== 0 || !run.stdout) {
    console.error("letter: " + redact((run && (run.stderr || run.error)) || "no letter"));
    return {};
  }
  try {
    const data = JSON.parse(run.stdout);
    return data && typeof data === "object" && !Array.isArray(data) ? data : {};
  } catch (e) {
    console.error("letter: the reply was not json");
    return {};
  }
}

function letterFor(letters, key) {
  const letter = letters && letters[key];
  if (!letter || typeof letter !== "object" || Array.isArray(letter)) return null;
  if (typeof letter.opening !== "string" || !letter.opening.trim()) return null;
  if (!letter.notes || typeof letter.notes !== "object" || Array.isArray(letter.notes)) return null;
  return letter;
}

function loadPack(args, now) {
  if (args.days) {
    return loadRollingPack(args.days, now);
  }
  if (args.digest) {
    const digest = JSON.parse(readFileSync(args.digest, "utf8"));
    return (digest.cadences || {}).weekly;
  }
  throw new Error("Pass --days state/days (or --digest for a local preview).");
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const now = new Date();
  const pack = loadPack(args, now);
  if (!pack || !(pack.items || []).length) {
    const src = args.days || args.digest;
    console.log("No closed days in " + src + "; nothing to send.");
    return;
  }
  console.log("Issue " + (pack.period_start || "?") + " \u2013 " + (pack.period_end || "")
    + " (" + (pack.label || "") + "), " + pack.items.length + " picks");

  const jobPool = loadJobs(args, now);
  console.log(jobPool.length + " job(s) posted in the last " + JOBS_DAYS + " days");

  let readers;
  if (args.profile || args.to) {
    const profile = args.profile ? JSON.parse(readFileSync(args.profile, "utf8")) : {};
    readers = [{
      userId: "local",
      email: args.to || "you@example.com",
      unsubUrl: "",
      profile: profile,
      jobs: true,
      jobs_locations: [],
      jobs_roles: [],
      jobs_seniority: [],
    }];
  } else {
    readers = await loadReaders(now);
  }
  const total = readers.length;
  if (ONLY) readers = readers.filter((r) => String(r.email).toLowerCase() === ONLY);
  console.log(total + " reader(s) due, " + readers.length + " after KERNING_MAIL_ONLY.");

  const ranked = readers.map((reader) => safeRankFor(reader.profile, pack));
  let letters = {};
  if ((process.env.ANTHROPIC_API_KEY || "").trim()) {
    letters = lettersFor(ranked.map((r, i) => ({
      key: String(i),
      items: (r.items || []).map((it) => ({ id: it.id, url: it.url, title: it.title })),
    })));
  }

  if (args.dryRun) mkdirSync(args.out, { recursive: true });
  let sent = 0, failed = 0;
  for (let i = 0; i < readers.length; i++) {
    const reader = readers[i];
    const tagBase = "reader " + (i + 1);
    try {
      // Previews can land in a public artifact, so they never carry a real token.
      const unsubUrl = args.dryRun && reader.unsubUrl ? SITE_URL + "?unsubscribe=preview" : reader.unsubUrl;
      const letter = letterFor(letters, String(i));
      const mail = readerMail(reader, pack, ranked[i], unsubUrl, letter, jobPool);
      const tag = tagBase + (ranked[i].personal ? " (personal)" : " (published picks)")
        + (letter ? ", letter" : ", list");
      if (args.dryRun) {
        const base = join(args.out, "weekly-" + (i + 1));
        writeFileSync(base + ".html", mail.html);
        writeFileSync(base + ".txt", mail.subject + "\n\n" + mail.text);
        console.log("Wrote " + base + ".html, " + tag);
        continue;
      }
      await send(reader, mail);
      const weekId = readerWeekId(reader, now);
      if (weekId && reader.userId !== "local") {
        await markSent(reader.userId, weekId);
      }
      sent++;
      console.log("Sent " + tag);
    } catch (err) {
      failed++;
      console.error("Failed " + tagBase + ": " + redact(err && err.message ? err.message : "error"));
    }
  }
  if (!args.dryRun) console.log("Sent " + sent + ", failed " + failed + ".");
  if (failed) process.exitCode = 1;
}

function invokedDirectly() {
  try {
    return fileURLToPath(import.meta.url) === resolve(process.argv[1] || "");
  } catch (e) {
    return false;
  }
}

if (invokedDirectly()) {
  main().catch((err) => {
    console.error(redact(err.message || err));
    process.exitCode = 1;
  });
}
