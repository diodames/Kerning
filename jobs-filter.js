/* Kerning jobs: role and seniority read from a job title.
 *
 * The jobs list has no role or level field. These groups follow the titles
 * that actually show up, and a title can belong to more than one role.
 */
(function (root) {
  "use strict";

  const JOB_ROLE_ORDER = ["software", "brand", "research", "content", "other"];
  const JOB_ROLE_LABELS = {
    software: "Software design",
    brand: "Brand and graphic",
    research: "User research",
    content: "Content design",
    other: "Other",
  };
  const JOB_SENIORITY_ORDER = ["junior", "mid", "senior", "staff", "director"];
  const JOB_SENIORITY_LABELS = {
    junior: "Junior",
    mid: "Mid",
    senior: "Senior",
    staff: "Staff",
    director: "Director and above",
  };
  // Remote first, then countries that show up on the Europe board, then a
  // Europe bucket for EMEA-only strings with no country.
  const JOB_COUNTRY_ORDER = [
    "austria", "belgium", "bulgaria", "croatia", "czechia", "denmark",
    "estonia", "finland", "france", "germany", "greece", "hungary",
    "ireland", "italy", "latvia", "lithuania", "luxembourg", "netherlands",
    "norway", "poland", "portugal", "romania", "slovakia", "slovenia",
    "spain", "sweden", "switzerland", "ukraine", "united-kingdom",
  ];
  const JOB_COUNTRY_LABELS = {
    austria: "Austria",
    belgium: "Belgium",
    bulgaria: "Bulgaria",
    croatia: "Croatia",
    czechia: "Czechia",
    denmark: "Denmark",
    estonia: "Estonia",
    finland: "Finland",
    france: "France",
    germany: "Germany",
    greece: "Greece",
    hungary: "Hungary",
    ireland: "Ireland",
    italy: "Italy",
    latvia: "Latvia",
    lithuania: "Lithuania",
    luxembourg: "Luxembourg",
    netherlands: "Netherlands",
    norway: "Norway",
    poland: "Poland",
    portugal: "Portugal",
    romania: "Romania",
    slovakia: "Slovakia",
    slovenia: "Slovenia",
    spain: "Spain",
    sweden: "Sweden",
    switzerland: "Switzerland",
    ukraine: "Ukraine",
    "united-kingdom": "United Kingdom",
  };
  const JOB_LOC_LABELS = Object.assign({ remote: "Remote", europe: "Europe" }, JOB_COUNTRY_LABELS);
  const JOB_LOC_ORDER = ["remote"].concat(JOB_COUNTRY_ORDER, ["europe"]);
  const JOB_COUNTRY_MARKERS = {
    austria: [/\baustria\b/, /\bvienna\b/],
    belgium: [/\bbelgium\b/, /\bbrussels\b/],
    bulgaria: [/\bbulgaria\b/, /\bsofia\b/],
    croatia: [/\bcroatia\b/, /\bzagreb\b/],
    czechia: [/\bczech\b/, /\bczechia\b/, /\bcesko\b/, /\bcze\b/, /\bpraha\b/, /\bprague\b/, /\bpardubice\b/],
    denmark: [/\bdenmark\b/, /\bcopenhagen\b/],
    estonia: [/\bestonia\b/, /\btallinn\b/],
    finland: [/\bfinland\b/, /\bhelsinki\b/],
    france: [/\bfrance\b/, /\bparis\b/, /\blyon\b/, /\brumilly\b/],
    germany: [/\bgermany\b/, /\bdeutschland\b/, /\bberlin\b/, /\bhamburg\b/, /\bmunich\b/, /\bmunchen\b/, /\bmagdeburg\b/],
    greece: [/\bgreece\b/, /\bathens\b/],
    hungary: [/\bhungary\b/, /\bbudapest\b/],
    ireland: [/\bireland\b/, /\bdublin\b/],
    italy: [/\bitaly\b/, /\bitalia\b/, /\brome\b/, /\broma\b/, /\bmilan\b/, /\babruzzi\b/],
    latvia: [/\blatvia\b/, /\briga\b/],
    lithuania: [/\blithuania\b/, /\bvilnius\b/],
    luxembourg: [/\bluxembourg\b/],
    netherlands: [/\bnetherlands\b/, /\bholland\b/, /\bamsterdam\b/, /\bheerenveen\b/],
    norway: [/\bnorway\b/, /\boslo\b/],
    poland: [/\bpoland\b/, /\bwarsaw\b/, /\bkrakow\b/, /\bcracow\b/],
    portugal: [/\bportugal\b/, /\blisbon\b/, /\blisboa\b/, /\bporto\b/, /\baveiro\b/],
    romania: [/\bromania\b/, /\bbucharest\b/],
    slovakia: [/\bslovakia\b/, /\bbratislava\b/],
    slovenia: [/\bslovenia\b/, /\bljubljana\b/],
    spain: [/\bspain\b/, /\bmadrid\b/, /\bbarcelona\b/, /\basturias\b/],
    sweden: [/\bsweden\b/, /\bstockholm\b/],
    switzerland: [/\bswitzerland\b/, /\bzurich\b/, /\bgeneva\b/],
    ukraine: [/\bukraine\b/, /\bkyiv\b/, /\bkiev\b/],
    "united-kingdom": [
      /\bunited kingdom\b/, /\bengland\b/, /\bscotland\b/, /\bwales\b/,
      /\buk-based\b/, /\buk\b/, /\blondon\b/, /\bbristol\b/, /\bcardiff\b/,
      /\bbesthorpe\b/,
    ],
  };

  function fold(title) {
    return String(title || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
  }

  /** Role keys for a title, in menu order. "other" only when nothing else matches. */
  function jobRoleKeys(title) {
    const l = fold(title);
    const hit = {};
    if (
      /\b(user|ux)[\s\W]*?(?:market\s+)?research/.test(l)
      || /\bmarket\s+research(?:er|s)?[\s\W]*ux\b/.test(l)
    ) hit.research = true;
    if (/\bcontent\s+design/.test(l) || /\bux\s+writ/.test(l) || /\bcopywrit/.test(l)) {
      hit.content = true;
    }
    // Too rare for its own group. Keep it out of software design so it lands in Other.
    const industrial = /\bindustrial\b/.test(l) && /\bdesign/.test(l);
    const product = !industrial && (
      /\bproduct\s+design/.test(l)
      || /\bproduktov/.test(l)
      || /\bdesign\s+systems?\b/.test(l)
    );
    const uxText = l
      .replace(/\bux[\s\W]*?(?:market\s+)?research\w*/g, " ")
      .replace(/\bmarket\s+research(?:er|s)?[\s\W]*ux\b/g, " ")
      .replace(/\bux\s+writ\w*/g, " ");
    const ux = (
      /\bux\b/.test(uxText)
      || /\bui\b/.test(uxText)
      || /\buiux\b/.test(uxText)
      || /\binteraction\b/.test(l)
      || /\bconversational\b/.test(l)
    );
    if (product || ux) hit.software = true;
    if (
      /\bbrand\b/.test(l)
      || /\bgraphic\b/.test(l)
      || /\bvisual\b/.test(l)
      || (/\bdigital\b/.test(l) && /\bdesign/.test(l))
      || /\bweb\s*design/.test(l)
      || /\bart\s+director/.test(l)
    ) hit.brand = true;
    const keys = JOB_ROLE_ORDER.filter(function (key) { return key !== "other" && hit[key]; });
    if (!keys.length) keys.push("other");
    return keys;
  }

  /** One seniority bucket. Director > staff > senior > junior > mid. */
  function jobSeniorityKey(title) {
    const l = fold(title);
    if (
      /\bdirector\b/.test(l)
      || /\bhead of\b/.test(l)
      || /\bvp\b/.test(l)
      || /\bvice president\b/.test(l)
      || /\bchief\b/.test(l)
    ) return "director";
    if (
      /\bstaff\b/.test(l)
      || /\bprincipal\b/.test(l)
      || /\blead\b/.test(l)
      || /\bexpert\b/.test(l)
      || /\bmanager\b/.test(l)
    ) return "staff";
    if (/\bsenior\b/.test(l) || /\bsr\b/.test(l)) return "senior";
    if (
      /\bjunior\b/.test(l)
      || /\bintern(ship)?\b/.test(l)
      || /\btrainee\b/.test(l)
      || /\bstudents?\b/.test(l)
      || /\bworking student\b/.test(l)
      || /\bassistant\b/.test(l)
    ) return "junior";
    return "mid";
  }

  /** Location keys for a posting: remote and/or countries. Empty string → none. */
  function jobLocationKeys(location) {
    const l = fold(location);
    if (!l) return [];
    const keys = [];
    if (/\bremote\b/.test(l)) keys.push("remote");
    JOB_COUNTRY_ORDER.forEach(function (key) {
      const marks = JOB_COUNTRY_MARKERS[key] || [];
      for (let i = 0; i < marks.length; i++) {
        if (marks[i].test(l)) {
          keys.push(key);
          return;
        }
      }
    });
    if (keys.indexOf("europe") < 0 && keys.every(function (key) { return key === "remote"; })
      && /\b(europe|emea)\b/.test(l)) {
      keys.push("europe");
    }
    return keys;
  }

  const api = {
    JOB_ROLE_ORDER: JOB_ROLE_ORDER,
    JOB_ROLE_LABELS: JOB_ROLE_LABELS,
    JOB_SENIORITY_ORDER: JOB_SENIORITY_ORDER,
    JOB_SENIORITY_LABELS: JOB_SENIORITY_LABELS,
    JOB_COUNTRY_ORDER: JOB_COUNTRY_ORDER,
    JOB_COUNTRY_LABELS: JOB_COUNTRY_LABELS,
    JOB_LOC_LABELS: JOB_LOC_LABELS,
    JOB_LOC_ORDER: JOB_LOC_ORDER,
    jobRoleKeys: jobRoleKeys,
    jobSeniorityKey: jobSeniorityKey,
    jobLocationKeys: jobLocationKeys,
  };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.KerningJobs = api;
})(typeof window !== "undefined" ? window : globalThis);
