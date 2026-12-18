/* Kerning admin analytics: rollups from live jobs + digest packs. */
(function (root) {
  "use strict";

  function bump(map, key, n) {
    if (!key) return;
    map[key] = (map[key] || 0) + (n == null ? 1 : n);
  }

  function sortedEntries(map) {
    return Object.keys(map).map(function (k) {
      return { key: k, count: map[k] };
    }).sort(function (a, b) {
      return b.count - a.count || String(a.key).localeCompare(String(b.key));
    });
  }

  function topWithOther(entries, n) {
    if (entries.length <= n) return entries.slice();
    const head = entries.slice(0, n);
    let other = 0;
    for (let i = n; i < entries.length; i++) other += entries[i].count;
    if (other > 0) head.push({ key: "__other__", count: other });
    return head;
  }

  function withPct(entries, total) {
    const den = total > 0 ? total : 1;
    return entries.map(function (e) {
      return {
        key: e.key,
        label: e.label != null ? e.label : e.key,
        count: e.count,
        pct: Math.round((e.count / den) * 1000) / 10,
      };
    });
  }

  function labelEntries(entries, labels, otherLabel) {
    return entries.map(function (e) {
      const label = e.key === "__other__"
        ? (otherLabel || "Other")
        : (labels && labels[e.key] != null ? labels[e.key] : e.key);
      return { key: e.key, label: label, count: e.count };
    });
  }

  function orderedThenRest(order, map) {
    const seen = {};
    const out = [];
    (order || []).forEach(function (k) {
      if (map[k]) {
        out.push({ key: k, count: map[k] });
        seen[k] = true;
      }
    });
    sortedEntries(map).forEach(function (e) {
      if (!seen[e.key]) out.push(e);
    });
    return out;
  }

  function mean(nums) {
    if (!nums.length) return null;
    let s = 0;
    for (let i = 0; i < nums.length; i++) s += nums[i];
    return Math.round((s / nums.length) * 1000) / 1000;
  }

  function median(nums) {
    if (!nums.length) return null;
    const a = nums.slice().sort(function (x, y) { return x - y; });
    const mid = Math.floor(a.length / 2);
    if (a.length % 2) return a[mid];
    return Math.round(((a[mid - 1] + a[mid]) / 2) * 1000) / 1000;
  }

  function parseSeenMs(it) {
    const t = Date.parse((it && it.first_seen) || "");
    return isNaN(t) ? 0 : t;
  }

  /** Board-new: first_seen within newMs (ignores local “opened” state). */
  function isBoardNew(it, newMs, now) {
    const seen = parseSeenMs(it);
    return seen > 0 && (now - seen) <= newMs;
  }

  function jobsAnalytics(items, opts) {
    opts = opts || {};
    const now = opts.now != null ? opts.now : Date.now();
    const newMs = opts.newMs != null ? opts.newMs : (3 * 86400000);
    const jobRoleKeys = opts.jobRoleKeys;
    const jobSeniorityKey = opts.jobSeniorityKey;
    const jobLocationKeys = opts.jobLocationKeys;
    const list = Array.isArray(items) ? items : [];

    let open = 0;
    let unverified = 0;
    let fresh = 0;
    const companies = Object.create(null);
    const bySource = Object.create(null);
    const byRole = Object.create(null);
    const bySeniority = Object.create(null);
    const byLocation = Object.create(null);
    const companyCounts = Object.create(null);

    list.forEach(function (it) {
      if (!it) return;
      open += 1;
      if (String(it.status || "").toLowerCase() === "unverified") unverified += 1;
      if (isBoardNew(it, newMs, now)) fresh += 1;
      const company = String(it.company || "").trim();
      if (company) {
        companies[company] = true;
        bump(companyCounts, company);
      }
      bump(bySource, String(it.source || "unknown").trim() || "unknown");
      const roles = jobRoleKeys ? jobRoleKeys(it.title) : [];
      if (roles && roles.length) {
        roles.forEach(function (r) { bump(byRole, r); });
      } else {
        bump(byRole, "other");
      }
      const level = jobSeniorityKey ? jobSeniorityKey(it.title) : "mid";
      bump(bySeniority, level || "mid");
      const locs = jobLocationKeys ? jobLocationKeys(it.location) : [];
      if (locs && locs.length) {
        locs.forEach(function (k) { bump(byLocation, k); });
      } else {
        bump(byLocation, "unknown");
      }
    });

    const roleLabels = opts.roleLabels || {};
    const seniorityLabels = opts.seniorityLabels || {};
    const locLabels = Object.assign({ unknown: "Unknown" }, opts.locLabels || {});

    const sourceRows = withPct(topWithOther(sortedEntries(bySource), 8), open);
    sourceRows.forEach(function (r) {
      if (r.key === "__other__") r.label = "Other";
      else r.label = r.key;
    });

    const roleRows = withPct(
      labelEntries(orderedThenRest(opts.roleOrder, byRole), roleLabels, "Other"),
      open
    );
    const seniorityRows = withPct(
      labelEntries(orderedThenRest(opts.seniorityOrder, bySeniority), seniorityLabels, "Other"),
      open
    );
    const locationRows = withPct(
      labelEntries(topWithOther(orderedThenRest(opts.locOrder, byLocation), 10), locLabels, "Other"),
      open
    );

    const topCompanies = sortedEntries(companyCounts).slice(0, 10).map(function (e) {
      return { company: e.key, count: e.count };
    });

    const newest = list.slice().sort(function (a, b) {
      return parseSeenMs(b) - parseSeenMs(a);
    }).slice(0, 8).map(function (it) {
      return {
        id: it.id,
        title: it.title || "",
        company: it.company || "",
        url: it.url || "",
        first_seen: it.first_seen || "",
        source: it.source || "",
      };
    });

    return {
      open: open,
      unverified: unverified,
      fresh: fresh,
      companies: Object.keys(companies).length,
      bySource: sourceRows,
      byRole: roleRows,
      bySeniority: seniorityRows,
      byLocation: locationRows,
      topCompanies: topCompanies,
      newest: newest,
    };
  }

  function itemSources(it) {
    if (!it) return [];
    if (Array.isArray(it.sources) && it.sources.length) {
      return it.sources.map(function (s) { return String(s || "").trim(); }).filter(Boolean);
    }
    if (it.source) return [String(it.source).trim()].filter(Boolean);
    return [];
  }

  function cadenceStats(kind, pack) {
    const items = (pack && Array.isArray(pack.items)) ? pack.items : [];
    const candidates = (pack && Array.isArray(pack.candidates)) ? pack.candidates : [];
    const scores = [];
    const sources = Object.create(null);
    let multi = 0;
    let withSharers = 0;
    const sharerCounts = Object.create(null);

    items.forEach(function (it) {
      const sc = Number(it.score);
      if (!isNaN(sc)) scores.push(sc);
      const srcs = itemSources(it);
      if (srcs.length > 1) multi += 1;
      srcs.forEach(function (s) { bump(sources, s); });
      const sharers = it.sharers;
      if (typeof sharers === "number" && sharers > 0) {
        withSharers += 1;
        bump(sharerCounts, String(sharers) + " sharers");
      } else if (Array.isArray(sharers) && sharers.length) {
        withSharers += 1;
        sharers.forEach(function (s) {
          const name = typeof s === "string" ? s : (s && (s.handle || s.name || s.id));
          bump(sharerCounts, String(name || "unknown").replace(/^@/, ""));
        });
      }
    });

    const n = items.length;
    return {
      kind: kind,
      label: (pack && pack.label) || kind,
      period_start: pack && pack.period_start,
      period_end: pack && pack.period_end,
      count: n,
      candidates: candidates.length,
      meanScore: mean(scores),
      medianScore: median(scores),
      uniqueSources: Object.keys(sources).length,
      multiSourceRate: n ? Math.round((multi / n) * 1000) / 10 : 0,
      withSharers: withSharers,
      bySource: withPct(topWithOther(sortedEntries(sources), 8), n || 1).map(function (r) {
        return {
          key: r.key,
          label: r.key === "__other__" ? "Other" : r.key,
          count: r.count,
          pct: r.pct,
        };
      }),
      topSharers: sortedEntries(sharerCounts).slice(0, 8).map(function (e) {
        return { label: e.key, count: e.count };
      }),
    };
  }

  function digestAnalytics(digestPack) {
    const cadences = (digestPack && digestPack.cadences) || {};
    const kinds = ["daily", "weekly", "monthly"];
    const out = [];
    kinds.forEach(function (k) {
      if (cadences[k]) out.push(cadenceStats(k, cadences[k]));
    });
    return {
      generated_at: digestPack && digestPack.generated_at,
      cadences: out,
    };
  }

  function fmtScore(n) {
    if (n == null || isNaN(n)) return "—";
    return String(n);
  }

  function barsHTML(rows, esc) {
    if (!rows || !rows.length) {
      return '<p class="note">Nothing to count yet.</p>';
    }
    let html = '<ul class="an-bars">';
    rows.forEach(function (r) {
      const pct = Math.max(0, Math.min(100, r.pct || 0));
      html += '<li class="an-bar">'
        + '<span class="an-bar-label">' + esc(r.label) + "</span>"
        + '<span class="an-bar-track" aria-hidden="true"><span class="an-bar-fill" style="width:'
        + pct + '%"></span></span>'
        + '<span class="an-bar-count">' + esc(String(r.count))
        + ' <span class="an-bar-pct">(' + esc(String(r.pct)) + "%)</span></span>"
        + "</li>";
    });
    return html + "</ul>";
  }

  function jobsHTML(stats, esc) {
    if (!stats || !stats.open) {
      return '<p class="note">No open jobs in the current board.</p>';
    }
    let html = '<div class="an-sum" role="group" aria-label="Jobs summary">'
      + '<div class="an-sum-item"><strong>' + esc(String(stats.open)) + "</strong><span>Open</span></div>"
      + '<div class="an-sum-item"><strong>' + esc(String(stats.fresh)) + "</strong><span>New (3d)</span></div>"
      + '<div class="an-sum-item"><strong>' + esc(String(stats.unverified)) + "</strong><span>Unverified</span></div>"
      + '<div class="an-sum-item"><strong>' + esc(String(stats.companies)) + "</strong><span>Companies</span></div>"
      + "</div>";

    html += '<div class="an-block"><h3 class="an-h">By source</h3>' + barsHTML(stats.bySource, esc) + "</div>";
    html += '<div class="an-block"><h3 class="an-h">By role</h3>' + barsHTML(stats.byRole, esc) + "</div>";
    html += '<div class="an-block"><h3 class="an-h">By seniority</h3>' + barsHTML(stats.bySeniority, esc) + "</div>";
    html += '<div class="an-block"><h3 class="an-h">By location</h3>' + barsHTML(stats.byLocation, esc) + "</div>";

    if (stats.topCompanies && stats.topCompanies.length) {
      html += '<div class="an-block"><h3 class="an-h">Top companies</h3><ol class="an-list">';
      stats.topCompanies.forEach(function (c) {
        html += "<li><span class=\"an-list-main\">" + esc(c.company) + "</span>"
          + '<span class="an-list-meta">' + esc(String(c.count)) + "</span></li>";
      });
      html += "</ol></div>";
    }

    if (stats.newest && stats.newest.length) {
      html += '<div class="an-block"><h3 class="an-h">Newest on the board</h3><ol class="an-list an-list--titles">';
      stats.newest.forEach(function (it) {
        const title = it.url
          ? '<a class="title" href="' + esc(it.url) + '" target="_blank" rel="noopener">' + esc(it.title) + "</a>"
          : '<span class="title">' + esc(it.title) + "</span>";
        const meta = [it.company, it.source].filter(Boolean).join(" · ");
        html += "<li>" + title
          + (meta ? '<span class="an-list-meta">' + esc(meta) + "</span>" : "")
          + "</li>";
      });
      html += "</ol></div>";
    }

    return html;
  }

  function digestHTML(stats, esc) {
    if (!stats || !stats.cadences || !stats.cadences.length) {
      return '<p class="note">No digest packs loaded yet.</p>';
    }
    let html = "";
    if (stats.generated_at) {
      html += '<p class="note">Pack generated '
        + esc(String(stats.generated_at).replace("T", " ").replace(/\+00:00$/, " UTC"))
        + ".</p>";
    }
    stats.cadences.forEach(function (c) {
      html += '<div class="an-block an-cadence">'
        + '<h3 class="an-h">' + esc(c.kind.charAt(0).toUpperCase() + c.kind.slice(1))
        + (c.label ? " · " + esc(c.label) : "") + "</h3>"
        + '<div class="an-sum an-sum--tight" role="group">'
        + '<div class="an-sum-item"><strong>' + esc(String(c.count)) + "</strong><span>Picks</span></div>"
        + '<div class="an-sum-item"><strong>' + esc(fmtScore(c.medianScore)) + "</strong><span>Median score</span></div>"
        + '<div class="an-sum-item"><strong>' + esc(fmtScore(c.meanScore)) + "</strong><span>Mean score</span></div>"
        + '<div class="an-sum-item"><strong>' + esc(String(c.uniqueSources)) + "</strong><span>Sources</span></div>"
        + '<div class="an-sum-item"><strong>' + esc(String(c.multiSourceRate)) + "%</strong><span>Multi-source</span></div>"
        + "</div>"
        + '<h4 class="an-h4">Source mix</h4>'
        + barsHTML(c.bySource, esc);
      if (c.topSharers && c.topSharers.length) {
        html += '<h4 class="an-h4">Sharers</h4><ul class="an-list">';
        c.topSharers.forEach(function (s) {
          html += "<li><span class=\"an-list-main\">" + esc(s.label) + "</span>"
            + '<span class="an-list-meta">' + esc(String(s.count)) + "</span></li>";
        });
        html += "</ul>";
      } else {
        html += '<p class="note">No sharer counts on these picks.</p>';
      }
      html += "</div>";
    });
    return html;
  }

  const api = {
    jobsAnalytics: jobsAnalytics,
    digestAnalytics: digestAnalytics,
    jobsHTML: jobsHTML,
    digestHTML: digestHTML,
    barsHTML: barsHTML,
  };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.KerningAnalytics = api;
})(typeof window !== "undefined" ? window : globalThis);
