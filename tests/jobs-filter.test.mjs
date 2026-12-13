import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const {
  JOB_ROLE_ORDER, JOB_ROLE_LABELS, JOB_SENIORITY_ORDER, JOB_SENIORITY_LABELS,
  JOB_LOC_LABELS, JOB_LOC_ORDER, jobRoleKeys, jobSeniorityKey, jobLocationKeys,
} = require("../jobs-filter.js");

test("every group has a label, in menu order", () => {
  JOB_ROLE_ORDER.forEach((key) => assert.equal(typeof JOB_ROLE_LABELS[key], "string"));
  JOB_SENIORITY_ORDER.forEach((key) => assert.equal(typeof JOB_SENIORITY_LABELS[key], "string"));
  assert.deepEqual(JOB_SENIORITY_ORDER, ["junior", "general", "senior", "director"]);
});

test("a title can match more than one role, in menu order", () => {
  assert.deepEqual(jobRoleKeys("Senior UX / Product Designer"), ["product", "ux"]);
  assert.deepEqual(jobRoleKeys("Senior Visual Product Designer"), ["product", "brand"]);
  assert.deepEqual(jobRoleKeys("Content Designer (Graphic & Motion)"), ["brand", "content"]);
  assert.deepEqual(jobRoleKeys("Product Designer confirmé(e) UX/UI H/F"), ["product", "ux"]);
});

test("role groups follow the titles", () => {
  assert.deepEqual(jobRoleKeys("Senior Product Designer"), ["product"]);
  assert.deepEqual(jobRoleKeys("Produktový designér"), ["product"]);
  assert.deepEqual(jobRoleKeys("Design System Lead"), ["product"]);
  assert.deepEqual(jobRoleKeys("UX/UI Designer"), ["ux"]);
  assert.deepEqual(jobRoleKeys("UIUX Designer"), ["ux"]);
  assert.deepEqual(jobRoleKeys("Conversational UX Designer"), ["ux"]);
  assert.deepEqual(jobRoleKeys("Junior UX/UI Designer"), ["ux"]);
  assert.deepEqual(jobRoleKeys("Brand Designer"), ["brand"]);
  assert.deepEqual(jobRoleKeys("Graphic Designer (presentations, print and events)"), ["brand"]);
  assert.deepEqual(jobRoleKeys("Digital Designer"), ["brand"]);
  assert.deepEqual(jobRoleKeys("Webdesigner pro rychlé weby"), ["brand"]);
  assert.deepEqual(jobRoleKeys("Lead Art Director"), ["brand"]);
  assert.deepEqual(jobRoleKeys("Senior User Researcher"), ["research"]);
  assert.deepEqual(jobRoleKeys("Senior UX Researcher"), ["research"]);
  assert.deepEqual(jobRoleKeys("Principal User Researcher"), ["research"]);
  assert.deepEqual(jobRoleKeys("Senior UX Writer"), ["content"]);
  assert.deepEqual(jobRoleKeys("Industrial Product Design - Working Student"), ["other"]);
  assert.deepEqual(jobRoleKeys("Director of Design"), ["other"]);
  assert.deepEqual(jobRoleKeys("Creative Director"), ["other"]);
  assert.deepEqual(jobRoleKeys("Senior Warehouse Design Manager"), ["other"]);
  assert.deepEqual(jobRoleKeys(""), ["other"]);
  assert.deepEqual(jobRoleKeys(null), ["other"]);
});

test("industrial design is grouped with other", () => {
  assert.deepEqual(jobRoleKeys("Industrial Product Design - Working Student"), ["other"]);
});

test("a higher seniority wins", () => {
  assert.equal(jobSeniorityKey("Head of Product Design"), "director");
  assert.equal(jobSeniorityKey("Director of Design"), "director");
  assert.equal(jobSeniorityKey("Lead Art Director"), "director");
  assert.equal(jobSeniorityKey("Creative Director"), "director");
  assert.equal(jobSeniorityKey("Product Designer (Confirmed/Senior)"), "senior");
  assert.equal(jobSeniorityKey("Staff/Principal Product Designer"), "senior");
  assert.equal(jobSeniorityKey("Sr Staff Product Designer"), "senior");
  assert.equal(jobSeniorityKey("Product Design Manager"), "senior");
  assert.equal(jobSeniorityKey("Design System Lead"), "senior");
  assert.equal(jobSeniorityKey("Expert Product Designer"), "senior");
  assert.equal(jobSeniorityKey("Junior UX/UI Designer"), "junior");
  assert.equal(jobSeniorityKey("UX Design Intern"), "junior");
  assert.equal(jobSeniorityKey("User Research Trainee"), "junior");
  assert.equal(jobSeniorityKey("Student Assistant, UX Designer"), "junior");
  assert.equal(jobSeniorityKey("Industrial Product Design - Working Student"), "junior");
  assert.equal(jobSeniorityKey("Product Designer"), "general");
  assert.equal(jobSeniorityKey("Middle Product Designer"), "general");
  assert.equal(jobSeniorityKey("Midweight Brand Designer"), "general");
  assert.equal(jobSeniorityKey("Product Designer confirmé(e) UX/UI"), "general");
  assert.equal(jobSeniorityKey(""), "general");
  assert.equal(jobSeniorityKey(null), "general");
});

test("location groups are labeled, remote first then countries", () => {
  assert.equal(JOB_LOC_ORDER[0], "remote");
  assert.equal(JOB_LOC_ORDER[JOB_LOC_ORDER.length - 1], "europe");
  JOB_LOC_ORDER.forEach((key) => assert.equal(typeof JOB_LOC_LABELS[key], "string"));
});

test("empty location is uncategorized", () => {
  assert.deepEqual(jobLocationKeys(""), []);
  assert.deepEqual(jobLocationKeys(null), []);
});

test("remote is its own group, and country-tied remotes keep the country", () => {
  assert.deepEqual(jobLocationKeys("Remote · Lisbon"), ["remote", "portugal"]);
  assert.deepEqual(jobLocationKeys("Remote · Berlin"), ["remote", "germany"]);
  assert.deepEqual(jobLocationKeys("Remote (UK-based) · London · UK"), ["remote", "united-kingdom"]);
  assert.deepEqual(jobLocationKeys("All France (remote)"), ["remote", "france"]);
  assert.deepEqual(jobLocationKeys("Ukraine, Remote"), ["remote", "ukraine"]);
  assert.deepEqual(jobLocationKeys("Cardiff, London or Remote (UK)"), ["remote", "united-kingdom"]);
  assert.deepEqual(jobLocationKeys("Remote Europe"), ["remote", "europe"]);
});

test("office locations map to a country, including accented Czech strings", () => {
  assert.deepEqual(jobLocationKeys("Berlin"), ["germany"]);
  assert.deepEqual(jobLocationKeys("London, England, United Kingdom"), ["united-kingdom"]);
  assert.deepEqual(jobLocationKeys("Praha, Hlavní město Praha, Česko"), ["czechia"]);
  assert.deepEqual(jobLocationKeys("CZE - Prague"), ["czechia"]);
  assert.deepEqual(jobLocationKeys("Amsterdam, North Holland, Netherlands"), ["netherlands"]);
  assert.deepEqual(jobLocationKeys("Madrid, Spain; Paris, France"), ["france", "spain"]);
  assert.deepEqual(jobLocationKeys("Warsaw, Kyiv"), ["poland", "ukraine"]);
  assert.deepEqual(jobLocationKeys("Lithuania"), ["lithuania"]);
  assert.deepEqual(jobLocationKeys("Hybrid Portugal · Lisbon"), ["portugal"]);
});
