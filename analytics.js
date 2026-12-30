/* Kerning admin analytics: rollups from live jobs + digest packs. */
(function (root) {
  "use strict";

  function bump(map, key, n) {
    if (!key) return;
    map[key] = (map[key] || 0) + (n == null ? 1 : n);
  }

  function isHttpUrl(url) {
    var raw = String(url || "");
    if (!raw || /\s/.test(raw)) return false;
    try {
      var parsed = new URL(raw);
      return (parsed.protocol === "http:" || parsed.protocol === "https:") && Boolean(parsed.host);
    } catch (e) {
      return false;
    }
  }

  function safeHref(url) {
    return isHttpUrl(url) ? String(url) : "./";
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
          ? '<a class="title" href="' + esc(safeHref(it.url)) + '" target="_blank" rel="noopener">' + esc(it.title) + "</a>"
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

  function shortDate(iso) {
    const s = String(iso || "");
    if (s.length >= 10) return s.slice(5); // MM-DD
    return s;
  }

  function seriesExtent(series, opts) {
    opts = opts || {};
    let min = Infinity;
    let max = -Infinity;
    series.forEach(function (s) {
      (s.points || []).forEach(function (p) {
        const v = Number(p.v);
        if (isNaN(v)) return;
        if (v < min) min = v;
        if (v > max) max = v;
      });
    });
    if (!isFinite(min) || !isFinite(max)) return { min: 0, max: 1 };
    if (opts.fromZero) min = 0;
    if (min === max) {
      if (min === 0) return { min: 0, max: 1 };
      return { min: opts.fromZero ? 0 : min * 0.9, max: max * 1.1 };
    }
    const pad = (max - min) * 0.08;
    return {
      min: opts.fromZero ? 0 : Math.max(0, min - pad),
      max: max + pad,
    };
  }

  function niceTicks(min, max, count) {
    count = count || 4;
    if (!(max > min)) return [min, max];
    const raw = (max - min) / count;
    const mag = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10));
    const norm = raw / mag;
    let step;
    if (norm < 1.5) step = mag;
    else if (norm < 3) step = 2 * mag;
    else if (norm < 7) step = 5 * mag;
    else step = 10 * mag;
    const start = Math.ceil(min / step) * step;
    const ticks = [];
    for (let v = start; v <= max + step * 0.01; v += step) {
      ticks.push(Math.round(v * 1000) / 1000);
      if (ticks.length > 8) break;
    }
    if (!ticks.length) ticks.push(min, max);
    return ticks;
  }

  function mapFacetSeries(days, field, order, labels, limit) {
    const totals = Object.create(null);
    days.forEach(function (d) {
      const bag = d[field] || {};
      Object.keys(bag).forEach(function (k) {
        bump(totals, k, Number(bag[k]) || 0);
      });
    });
    let keys = (order || []).filter(function (k) { return totals[k]; });
    sortedEntries(totals).forEach(function (e) {
      if (keys.indexOf(e.key) < 0) keys.push(e.key);
    });
    if (limit) keys = keys.slice(0, limit);
    return keys.map(function (key) {
      return {
        key: key,
        label: (labels && labels[key]) || key,
        points: days.map(function (d) {
          const bag = d[field] || {};
          return { date: d.date, v: Number(bag[key]) || 0 };
        }),
      };
    });
  }

  function dropReasonSeries(days, limit) {
    const totals = Object.create(null);
    days.forEach(function (d) {
      const dropped = d.dropped || {};
      Object.keys(dropped).forEach(function (k) {
        bump(totals, k, Number(dropped[k]) || 0);
      });
    });
    const keys = sortedEntries(totals).slice(0, limit || 5).map(function (e) { return e.key; });
    return keys.map(function (key) {
      return {
        key: key,
        label: key.replace(/_/g, " "),
        points: days.map(function (d) {
          const dropped = d.dropped || {};
          return { date: d.date, v: Number(dropped[key]) || 0 };
        }),
      };
    });
  }

  /**
   * Time-series graph. series: [{key,label,points:[{date,v}]}]
   * opts.mode: "line" (default) | "bars"
   */
  function chartHTML(series, opts, esc) {
    opts = opts || {};
    const width = opts.width || 720;
    const height = opts.height || 220;
    const padL = 44;
    const padR = 12;
    const padT = 16;
    const padB = 36;
    const mode = opts.mode || "line";
    const lines = (series || []).filter(function (s) {
      return s && s.points && s.points.length;
    });
    if (!lines.length) {
      return '<p class="note">' + esc(opts.empty || "No history yet.") + "</p>";
    }
    const dates = lines[0].points.map(function (p) { return p.date; });
    const n = dates.length;
    const ext = seriesExtent(lines, { fromZero: opts.fromZero !== false });
    const span = ext.max - ext.min || 1;
    const innerW = width - padL - padR;
    const innerH = height - padT - padB;
    const ticks = niceTicks(ext.min, ext.max, 4);

    function xAt(i) {
      if (n <= 1) return padL + innerW / 2;
      return padL + (i / (n - 1)) * innerW;
    }
    function yAt(v) {
      return padT + innerH - ((Number(v) - ext.min) / span) * innerH;
    }

    let svg = '<svg class="an-chart" viewBox="0 0 ' + width + " " + height
      + '" role="img" aria-label="' + esc(opts.label || "Trend over time") + '">';

    ticks.forEach(function (t) {
      const y = yAt(t);
      svg += '<line class="an-chart-grid" x1="' + padL + '" y1="' + y
        + '" x2="' + (padL + innerW) + '" y2="' + y + '" />';
      svg += '<text class="an-chart-tick" text-anchor="end" x="' + (padL - 6)
        + '" y="' + (y + 3) + '">' + esc(String(Math.round(t))) + "</text>";
    });

    svg += '<line class="an-chart-axis" x1="' + padL + '" y1="' + (padT + innerH)
      + '" x2="' + (padL + innerW) + '" y2="' + (padT + innerH) + '" />';
    svg += '<line class="an-chart-axis" x1="' + padL + '" y1="' + padT
      + '" x2="' + padL + '" y2="' + (padT + innerH) + '" />';

    const xLabelIdx = [];
    if (n === 1) xLabelIdx.push(0);
    else if (n === 2) xLabelIdx.push(0, 1);
    else {
      xLabelIdx.push(0);
      const mid = Math.round((n - 1) / 2);
      if (mid > 0 && mid < n - 1) xLabelIdx.push(mid);
      xLabelIdx.push(n - 1);
      if (n >= 8) {
        const q1 = Math.round((n - 1) / 4);
        const q3 = Math.round((3 * (n - 1)) / 4);
        if (xLabelIdx.indexOf(q1) < 0) xLabelIdx.push(q1);
        if (xLabelIdx.indexOf(q3) < 0) xLabelIdx.push(q3);
      }
    }
    xLabelIdx.sort(function (a, b) { return a - b; }).forEach(function (i) {
      const anchor = i === 0 ? "start" : (i === n - 1 ? "end" : "middle");
      svg += '<text class="an-chart-tick an-chart-tick--x" text-anchor="' + anchor
        + '" x="' + xAt(i) + '" y="' + (height - 10) + '">'
        + esc(shortDate(dates[i])) + "</text>";
    });

    if (mode === "bars") {
      const groupW = n <= 1 ? innerW * 0.35 : innerW / Math.max(n - 1, 1);
      const cluster = Math.min(groupW * 0.7, 28);
      const barW = Math.max(3, (cluster / lines.length) - 2);
      lines.forEach(function (s, si) {
        const cls = "an-chart-bar an-chart-bar--" + (si % 5);
        s.points.forEach(function (p, i) {
          const cx = xAt(i) - cluster / 2 + si * (barW + 2);
          const y = yAt(p.v);
          const h = Math.max(0, (padT + innerH) - y);
          svg += '<rect class="' + cls + '" x="' + cx.toFixed(1) + '" y="'
            + y.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="'
            + h.toFixed(1) + '" />';
        });
      });
    } else {
      lines.forEach(function (s, si) {
        const coords = s.points.map(function (p, i) {
          return { x: xAt(i), y: yAt(p.v), v: p.v };
        });
        const pts = coords.map(function (c) {
          return c.x.toFixed(1) + "," + c.y.toFixed(1);
        }).join(" ");
        if (si === 0 && opts.area !== false && lines.length === 1) {
          const base = padT + innerH;
          const area = coords[0].x.toFixed(1) + "," + base + " " + pts + " "
            + coords[coords.length - 1].x.toFixed(1) + "," + base;
          svg += '<polygon class="an-chart-area" points="' + area + '" />';
        }
        svg += '<polyline class="an-chart-line an-chart-line--' + (si % 5)
          + '" fill="none" points="' + pts + '" />';
        coords.forEach(function (c) {
          svg += '<circle class="an-chart-dot an-chart-dot--' + (si % 5)
            + '" cx="' + c.x.toFixed(1) + '" cy="' + c.y.toFixed(1)
            + '" r="' + (n > 40 ? 1.5 : 2.5) + '">'
            + '<title>' + esc(String(c.v)) + "</title></circle>";
        });
      });
    }
    svg += "</svg>";

    let legend = '<ul class="an-legend">';
    lines.forEach(function (s, si) {
      legend += '<li class="an-legend-item an-legend-item--' + (si % 5) + '">'
        + esc(s.label || s.key) + "</li>";
    });
    legend += "</ul>";

    const last = lines.map(function (s) {
      const p = s.points[s.points.length - 1];
      return (s.label || s.key) + " " + (p ? p.v : "—");
    }).join(" · ");

    let note = "";
    if (n < 2) {
      note = '<p class="note">Only one day logged so far&mdash;the line will grow as collects continue.</p>';
    } else {
      note = '<p class="note an-chart-caption">' + esc(dates[0] + " → " + dates[n - 1] + " · " + last) + "</p>";
    }

    return '<div class="an-chart-wrap">' + svg + legend + note + "</div>";
  }

  function jobsHistoryHTML(jobsDays, esc) {
    const days = Array.isArray(jobsDays) ? jobsDays : [];
    if (!days.length) {
      return '<p class="note">Jobs day rollups start after the first collect with history enabled. Check back as days accumulate.</p>';
    }
    const open = days.map(function (d) {
      return { date: d.date, v: d.open_count || 0 };
    });
    const unverified = days.map(function (d) {
      return { date: d.date, v: d.unverified_count || 0 };
    });
    const fresh = days.map(function (d) {
      return { date: d.date, v: d.new_today || 0 };
    });
    const closed = days.map(function (d) {
      return { date: d.date, v: d.closed_today || 0 };
    });
    const last = days[days.length - 1];
    const roleSeries = mapFacetSeries(days, "by_role", [
      "software", "brand", "research", "content", "other",
    ], {
      software: "Software",
      brand: "Brand",
      research: "Research",
      content: "Content",
      other: "Other",
    }, 5);
    const sourceSeries = mapFacetSeries(days, "by_source", null, null, 5);

    let html = '<div class="an-sum an-sum--tight" role="group" aria-label="Latest jobs day">'
      + '<div class="an-sum-item"><strong>' + esc(String(days.length)) + "</strong><span>Days logged</span></div>"
      + '<div class="an-sum-item"><strong>' + esc(String(last.open_count || 0)) + "</strong><span>Open (latest)</span></div>"
      + '<div class="an-sum-item"><strong>' + esc(String(last.new_today || 0)) + "</strong><span>New that day</span></div>"
      + '<div class="an-sum-item"><strong>' + esc(String(last.closed_today || 0)) + "</strong><span>Closed that day</span></div>"
      + "</div>";

    html += '<div class="an-block"><h3 class="an-h">Open roles over time</h3>'
      + chartHTML([
        { key: "open", label: "Open", points: open },
        { key: "unverified", label: "Unverified", points: unverified },
      ], {
        label: "Open and unverified roles over time",
      }, esc) + "</div>";

    html += '<div class="an-block"><h3 class="an-h">New vs closed each day</h3>'
      + chartHTML([
        { key: "new", label: "New", points: fresh },
        { key: "closed", label: "Closed", points: closed },
      ], {
        label: "New and closed jobs per day",
        mode: days.length <= 14 ? "bars" : "line",
        area: false,
      }, esc) + "</div>";

    if (roleSeries.length) {
      html += '<div class="an-block"><h3 class="an-h">Role mix over time</h3>'
        + chartHTML(roleSeries, {
          label: "Open roles by role over time",
          area: false,
        }, esc) + "</div>";
    }
    if (sourceSeries.length && days.length >= 2) {
      html += '<div class="an-block"><h3 class="an-h">Top sources over time</h3>'
        + chartHTML(sourceSeries, {
          label: "Open roles by source over time",
          area: false,
        }, esc) + "</div>";
    } else if (sourceSeries.length) {
      html += '<p class="note">Source trends need at least two logged days.</p>';
    }

    if (last.days_open_median != null || last.days_open_p90 != null) {
      html += '<p class="note">Latest time-to-close: median '
        + esc(fmtScore(last.days_open_median))
        + " days, p90 " + esc(fmtScore(last.days_open_p90)) + " days.</p>";
    }
    return html;
  }

  function closeHistoryHTML(closeDays, esc) {
    const days = Array.isArray(closeDays) ? closeDays : [];
    if (!days.length) {
      return '<p class="note">No closed-day index yet.</p>';
    }
    const pool = days.map(function (d) {
      return { date: d.date, v: d.pool || 0 };
    });
    const kept = days.map(function (d) {
      return { date: d.date, v: d.kept || 0 };
    });
    const dropTotals = days.map(function (d) {
      const dropped = d.dropped || {};
      let n = 0;
      Object.keys(dropped).forEach(function (k) { n += Number(dropped[k]) || 0; });
      return { date: d.date, v: n };
    });
    const reasonSeries = dropReasonSeries(days, 5);

    const last = days[days.length - 1];
    let html = '<div class="an-sum an-sum--tight" role="group" aria-label="Close history summary">'
      + '<div class="an-sum-item"><strong>' + esc(String(days.length)) + "</strong><span>Closed days</span></div>"
      + '<div class="an-sum-item"><strong>' + esc(String(last.pool || 0)) + "</strong><span>Pool (latest)</span></div>"
      + '<div class="an-sum-item"><strong>' + esc(String(last.kept || 0)) + "</strong><span>Kept (latest)</span></div>"
      + "</div>";

    html += '<div class="an-block"><h3 class="an-h">Pool size over time</h3>'
      + chartHTML([{ key: "pool", label: "Pool", points: pool }], {
        label: "Story pool size per closed day",
      }, esc) + "</div>";
    html += '<div class="an-block"><h3 class="an-h">Kept picks over time</h3>'
      + chartHTML([{ key: "kept", label: "Kept", points: kept }], {
        label: "Stories kept per closed day",
      }, esc) + "</div>";
    html += '<div class="an-block"><h3 class="an-h">Dropped over time</h3>'
      + chartHTML([{ key: "dropped", label: "Dropped", points: dropTotals }], {
        label: "Stories dropped per closed day",
      }, esc) + "</div>";
    if (reasonSeries.length) {
      html += '<div class="an-block"><h3 class="an-h">Drop reasons over time</h3>'
        + chartHTML(reasonSeries, {
          label: "Drop reasons per closed day",
          area: false,
        }, esc) + "</div>";
    }
    return html;
  }

  function historyHTML(payload, esc) {
    if (!payload) {
      return '<p class="note">Loading history\u2026</p>';
    }
    if (payload.error) {
      return '<p class="note">Couldn\u2019t load history (' + esc(String(payload.error)) + ").</p>";
    }
    return '<p class="note">Day-over-day graphs from the data branch rollups.</p>'
      + '<div class="an-block"><h3 class="an-h">Jobs</h3>'
      + jobsHistoryHTML(payload.jobs_days, esc) + "</div>"
      + '<div class="an-block an-cadence"><h3 class="an-h">Article closes</h3>'
      + closeHistoryHTML(payload.close_days, esc) + "</div>";
  }

  const api = {
    jobsAnalytics: jobsAnalytics,
    digestAnalytics: digestAnalytics,
    jobsHTML: jobsHTML,
    safeHref: safeHref,
    isHttpUrl: isHttpUrl,
    digestHTML: digestHTML,
    barsHTML: barsHTML,
    chartHTML: chartHTML,
    jobsHistoryHTML: jobsHistoryHTML,
    closeHistoryHTML: closeHistoryHTML,
    historyHTML: historyHTML,
  };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.KerningAnalytics = api;
})(typeof window !== "undefined" ? window : globalThis);
