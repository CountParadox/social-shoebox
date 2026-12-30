"use strict";
// Text from exports only ever goes in as text nodes, never as HTML.

const $ = id => document.getElementById(id);
const main = $("main"), viewer = $("viewer"), switcher = $("account");
const NAV = [["posts", "Posts"], ["messages", "Messages"], ["gallery", "Media"], ["activity", "Activity"], ["backups", "Backups"]];
const KINDS = {post: ["Post", "Posts"], story: ["Story", "Stories"], reel: ["Reel", "Reels"], video: ["Video", "Videos"],
  photo: ["Photo", "Photos"], album: ["Album photo", "Albums"], archived: ["Archived post", "Archived"],
  profile_photo: ["Profile photo", "Profile photos"], deleted: ["Recently deleted", "Recently deleted"],
  other: ["Other", "Other"], unlisted: ["Unlisted file", "Unlisted files"]};
const BOXES = {inbox: "", message_requests: "Request", archived_threads: "Archived", filtered_threads: "Filtered", encrypted: "Encrypted"};
let info = null, visit = 0, picked = 0;       // picked: the account on show, or 0 for all of them

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "class") el.className = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  el.append(...kids.flat(3).filter(k => k !== null && k !== undefined && k !== false));
  return el;
}

const format = options => { const f = new Intl.DateTimeFormat(undefined, options); return ts => ts ? f.format(ts * 1000) : "No date"; };
const fullDate = format({dateStyle: "medium", timeStyle: "short"}), dayDate = format({weekday: "short", day: "numeric", month: "short", year: "numeric"});
const monthDate = format({month: "long", year: "numeric"}), clock = format({hour: "numeric", minute: "2-digit"}), shortDate = format({day: "numeric", month: "short", year: "numeric"});
const number = n => new Intl.NumberFormat().format(n);
const many = (n, one, more) => number(n) + " " + (n === 1 ? one : more || one + "s");
const bytes = n => { let u = 0; while (n >= 1000 && u < 4) { n /= 1000; u++; } return (u ? n.toFixed(1) : n) + " " + ["B", "kB", "MB", "GB", "TB"][u]; };
const stamp = (ts, how = fullDate) => h("time", ts ? {datetime: new Date(ts * 1000).toISOString(), title: fullDate(ts)} : {}, how(ts));

async function api(name, query = {}) {
  const params = new URLSearchParams();
  if (picked) params.set("account", label(info.accounts.find(a => a.id === picked)));
  for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null && v !== "") params.set(k, v);
  const answer = await fetch("/api/" + name + "?" + params);
  if (answer.status === 401) { location.replace("/login" + location.hash); return new Promise(() => {}); }
  if (!answer.ok) throw new Error(answer.status === 503 ? "building" : (await answer.json().catch(() => ({}))).error || "The server didn't answer");
  return answer.json();
}

const page = (...kids) => main.replaceChildren(...kids.flat(3).filter(k => k));
const go = (...parts) => "#/" + parts.map(encodeURIComponent).join("/");
const empty = (title, text) => h("div", {class: "empty"}, h("h2", {}, title), text);
const web = url => /^https?:\/\//i.test(url || "") ? h("a", {href: url, target: "_blank", rel: "noopener noreferrer"}, url) : url;

function linked(text, words) {
  const out = [];
  for (const part of String(text).split(/(https?:\/\/[^\s<>"]+)/)) {
    if (/^https?:\/\//.test(part)) out.push(web(part));
    else if (words && words.length) {
      const pattern = new RegExp("(" + words.map(w => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + ")", "gi");
      part.split(pattern).forEach((bit, i) => out.push(i % 2 ? h("mark", {}, bit) : bit));
    } else out.push(part);
  }
  return out;
}

// -- media ------------------------------------------------------------------------------------
const gone = text => h("span", {class: "gone"}, text || "Not in the backup");

// Stills from videos can take the server a moment the first time, so only a few are asked for at once.
// That leaves connections free for a video someone wants to watch.
const waiting = [], seen = new IntersectionObserver(all => all.forEach(e => {
  if (!e.isIntersecting) return;
  seen.unobserve(e.target);
  waiting.push(e.target);
  nextStill();
}), {rootMargin: "300px"});
let asking = 0;
function nextStill() {
  while (asking < 3 && waiting.length) {
    const img = waiting.pop();
    if (!img.isConnected) continue;
    asking++;
    const done = () => { asking--; nextStill(); };
    img.addEventListener("load", done, {once: true});
    img.addEventListener("error", done, {once: true});
    img.src = img.dataset.src;
  }
}

function thumb(m) {
  if (m.missing) return gone();
  if (m.kind === "audio") return gone("Voice message");
  if (m.kind === "file") return gone(m.name || "File");
  if (m.kind === "video") {
    const img = h("img", {"data-src": "/preview/" + m.id, alt: "", onerror: e => e.target.replaceWith(gone("Video"))});
    seen.observe(img);
    return img;
  }
  return h("img", {src: "/preview/" + m.id, alt: "", loading: "lazy", onerror: e => e.target.replaceWith(gone("Can't preview this file"))});
}

// A browser keeps loading a video that was taken off the page, and only allows a few connections to
// one server. So videos appear only where they play, and are let go of when that ends.
function release(box) {
  for (const v of box.querySelectorAll("video, audio")) { v.pause(); v.removeAttribute("src"); v.load(); }
}

function player(m) {
  let tried = false;
  const film = src => h("video", {src, controls: true, autoplay: true, playsinline: true});
  const v = film("/media/" + m.id);
  // Not every browser can show every format. The server then makes a copy that all of them can.
  const convert = async () => {
    if (tried || !v.isConnected) return;
    tried = true;
    const note = gone("Your browser can't show this format, so a copy it can play is being made. A long video can take a few minutes.");
    release(v.parentElement);
    v.replaceWith(note);
    let state = "working";
    while (state === "working" && note.isConnected) {
      state = await fetch("/convert/" + m.id, {method: "POST"}).then(r => r.json()).then(r => r.state, () => "failed");
      if (state === "working") await new Promise(r => setTimeout(r, 1000));
    }
    if (!note.isConnected) return;
    note.replaceWith(state === "ready" ? film(`/media/${m.id}?converted`) : state === "photo" ? h("img", {src: "/media/" + m.id, alt: ""})
      : h("div", {class: "gone"}, h("audio", {src: "/media/" + m.id, controls: true}), "There is no picture to show here. Download the file to try it in another app."));
  };
  v.addEventListener("error", convert);
  v.addEventListener("loadedmetadata", () => { if (!v.videoWidth) convert(); });
  return v;
}

function big(m) {
  if (m.missing) return gone();
  if (m.kind === "video") return player(m);
  if (m.kind === "audio") return h("audio", {src: "/media/" + m.id, controls: true});
  const save = () => h("a", {href: `/media/${m.id}?download`, download: true}, m.name ? "Download " + m.name : "Download the file to open it");
  if (m.kind === "file") return save();
  return h("img", {src: "/media/" + m.id, alt: "", onerror: e => e.target.replaceWith(save())});
}

// slides: [{media, about: () => nodes}]
function show(slides, at = 0) {
  const step = by => { if (slides[at + by]) { at += by; draw(); } };
  const draw = () => {
    release(viewer);
    const s = slides[at], close = h("button", {class: "plain", onclick: () => viewer.close()}, "Close");
    viewer.replaceChildren(h("div", {class: "view" + (s.media ? "" : " words")},
      s.media && h("div", {class: "stage"}, big(s.media),
        at > 0 && h("button", {class: "step prev", "aria-label": "Previous", onclick: () => step(-1)}, "‹"),
        at < slides.length - 1 && h("button", {class: "step next", "aria-label": "Next", onclick: () => step(1)}, "›")),
      h("div", {class: "about"}, s.about(), h("div", {class: "tools"},
        s.media && !s.media.missing && h("a", {class: "plain", href: `/media/${s.media.id}?download`, download: true}, "Download"), close))));
    close.focus();
  };
  viewer.onkeydown = e => { if (e.target.tagName !== "VIDEO") { if (e.key === "ArrowLeft") step(-1); if (e.key === "ArrowRight") step(1); } };
  draw();
  if (!viewer.open) viewer.showModal();
}
viewer.addEventListener("click", e => { if (e.target === viewer) viewer.close(); });
viewer.addEventListener("close", () => { release(viewer); viewer.replaceChildren(); });

function fields(list) {
  const joined = new Map();
  for (const [label, value, ts] of list) {
    const name = label.split(" / ").slice(-2).join(" · ") || "Value";
    if (!joined.has(name)) joined.set(name, []);
    const text = ts ? fullDate(ts) : value;
    if (!joined.get(name).includes(text)) joined.get(name).push(text);
  }
  return h("dl", {}, [...joined].map(([name, values]) => [h("dt", {}, name),
    h("dd", {}, values.map((v, i) => [i ? (values.some(x => x.length > 40) ? "\n" : ", ") : "", web(v)]))]));
}

function aboutItem(item) {
  const account = info.accounts.find(a => a.id === item.account);
  return () => [h("div", {}, h("h2", {}, (KINDS[item.kind] || KINDS.other)[0]), stamp(item.ts)),
    item.text && h("p", {}, linked(item.text)), item.place && h("p", {}, "At " + item.place),
    fields([...item.fields, ...(item.lat ? [["Location", `${item.lat}, ${item.lon}`]] : []),
      ...(!picked && info.accounts.length > 1 && account ? [["From", service(account)]] : [])])];
}

const maker = a => a.service === "facebook" ? "Facebook" : "Instagram", person = a => a.profile.username || a.profile.name || a.name;
const service = a => maker(a) + " · " + person(a);
const slidesOf = item => (item.media.length ? item.media : [null]).map(media => ({media, about: aboutItem(item)}));

// Loads page after page into a container, with a heading for each month.
function feed(box, load, draw, grid) {
  let next, month = "", target = box;
  const mine = visit, more = h("button", {class: "plain more", hidden: true}, "Show older");
  const run = async () => {
    more.disabled = true;
    const [rows, mark] = await load(next);
    if (mine !== visit) return 0;
    for (const row of rows) {
      const name = monthDate(row.ts);
      if (name !== month) {
        month = name;
        target = h("div", {class: grid});
        box.append(h("h2", {class: "month"}, name), target);
      }
      target.append(draw(row));
    }
    next = mark;
    more.hidden = !mark;
    more.disabled = false;
    return rows.length;
  };
  more.addEventListener("click", run);
  new IntersectionObserver(e => { if (e[0].isIntersecting && !more.hidden && !more.disabled) run(); }, {root: box.closest(".scroll"), rootMargin: "800px"}).observe(more);
  box.after(more);
  return run();
}

// -- pages ------------------------------------------------------------------------------------
async function posts(kind) {
  const counts = {};
  for (const k of info.kinds) if (!picked || k.account === picked) counts[k.kind] = (counts[k.kind] || 0) + k.n;
  const kinds = Object.keys(KINDS).filter(k => counts[k]);
  if (!kinds.length) return main.replaceChildren(picked ? empty("No posts in this account", "Its backups hold messages or activity only.") : empty("No posts yet", "They appear here once an export with posts is in the backup folder."));
  if (!counts[kind]) kind = kinds[0];
  const box = h("div");
  main.replaceChildren(h("div", {class: "head"}, h("h1", {}, KINDS[kind][1]), h("div", {class: "tabs"}, kinds.map(k =>
    h("a", {href: go("posts", k), "aria-current": k === kind && "page"}, KINDS[k][1], h("span", {class: "count"}, number(counts[k])))))), box);
  await feed(box, async before => { const r = await api("items", {kind, before}); return [r.items, r.next]; }, item =>
    h("button", {class: "tile", "aria-label": `${KINDS[kind][0]}, ${fullDate(item.ts)}`, onclick: () => show(slidesOf(item))},
      item.media.length ? thumb(item.media[0]) : h("span", {class: "words"}, item.text || (item.fields[0] || ["", ""])[1]),
      item.media.length > 1 ? h("span", {class: "badge"}, item.media.length) : item.media[0]?.kind === "video" && h("span", {class: "badge"}, "Video")),
    kind === "story" || kind === "reel" ? "grid tall" : "grid");
}

// A grid of photos, videos and files. query narrows it to a kind, a source or one conversation.
async function mediaGrid(box, query, first) {
  const slides = [];
  const count = await feed(box, async before => {
    const r = await api("gallery", {...query, before});
    if (first && r.counts) first(r.counts);
    return [r.media, r.next];
  }, m => {
    const at = slides.push({media: m, about: () => [h("div", {}, h("h2", {}, m.owner === "m" ? m.title : "Post"), stamp(m.ts)),
      m.who && h("p", {}, "Sent by " + m.who), m.owner === "m"
        ? h("a", {href: go("messages", m.thread, m.ref), onclick: () => viewer.close()}, "See it in the conversation")
        : h("button", {class: "plain", onclick: async () => show(slidesOf(await api("item", {id: m.ref})))}, "See the post")]}) - 1;
    return h("button", {class: "tile", "aria-label": `${m.kind}, ${fullDate(m.ts)}`, onclick: () => show(slides, at)}, thumb(m),
      m.kind === "video" && h("span", {class: "badge"}, "Video"));
  }, "grid");
  if (count === 0) box.append(empty("Nothing here", "No files of this kind are in the backups."));
}

const SORTS = [["all", "Everything"], ["photo", "Photos"], ["video", "Videos"], ["audio", "Voice messages"], ["file", "Files"]];

async function gallery(kind = "all", from = "all") {
  const box = h("div");
  const tab = (k, f, name) => h("a", {href: go("gallery", k, f), "aria-current": (k === kind && f === from) && "page"}, name);
  main.replaceChildren(h("div", {class: "head"}, h("h1", {}, "Media"), h("div", {class: "tabs"},
    SORTS.map(([k, name]) => tab(k, from, name))),
    h("div", {class: "tabs"}, [["all", "All sources"], ["messages", "From messages"], ["posts", "From posts"]].map(([f, name]) => tab(kind, f, name)))), box);
  await mediaGrid(box, {kind: kind === "all" ? "" : kind, from: from === "all" ? "" : from});
}

// Everything sent in one conversation.
async function chatMedia(talk, id, kind = "all") {
  const mine = visit, t = await api("thread", {id});
  if (mine !== visit) return;
  const box = h("div"), tabs = h("div", {class: "tabs"}), scroll = h("div", {class: "scroll wide-scroll", tabindex: 0}, tabs, box);
  talk.replaceChildren(h("header", {}, h("a", {class: "back", href: go("messages")}, "‹ All"),
    h("div", {}, h("h2", {}, t.title), h("span", {class: "count"}, "Photos, videos and files in this conversation")),
    h("a", {class: "plain", href: go("messages", id)}, "Back to the messages")), scroll);
  await mediaGrid(box, {thread: id, kind: kind === "all" ? "" : kind}, counts => {
    const total = Object.values(counts).reduce((a, b) => a + b, 0);
    tabs.replaceChildren(...SORTS.filter(([k]) => k === "all" || k === kind || counts[k]).map(([k, name]) =>
      h("a", {href: go("messages", id, "media", k), "aria-current": k === kind && "page"}, name, h("span", {class: "count"}, number(k === "all" ? total : counts[k] || 0)))));
  });
}

let chats = null;
async function messages(id, at, kind) {
  main.classList.add("fixed");
  if (!chats || !chats.el.isConnected) {
    const mine = visit, {threads} = await api("threads");
    if (mine !== visit) return;
    if (!threads.length) { main.classList.remove("fixed"); return main.replaceChildren(empty("No messages yet", "They appear here once an export with messages is in the backup folder.")); }
    const list = h("div"), filter = h("input", {class: "filter", type: "search", placeholder: "Find a conversation", "aria-label": "Find a conversation"});
    const preview = t => !t.n ? "No messages in the backup" : (t.mine ? "You: " : "") + (t.text || {photo: "Photo", video: "Video", audio: "Voice message", sticker: "Sticker", file: "File", link: "Shared a link"}[t.media] || "Message");
    const rows = threads.map(t => [t, h("a", {class: "chat", href: go("messages", t.id)}, h("strong", {}, t.title), stamp(t.last, shortDate),
      h("span", {}, !picked && info.accounts.length > 1 && maker(info.accounts.find(a => a.id === t.account)) + " · ", BOXES[t.box] !== "" && (BOXES[t.box] || t.box) + " · ", preview(t)))]);
    filter.addEventListener("input", () => rows.forEach(([t, el]) => { el.hidden = !t.title.toLowerCase().includes(filter.value.trim().toLowerCase()); }));
    list.append(...rows.map(r => r[1]));
    const talk = h("section", {class: "talk"});
    chats = {el: h("div", {class: "chats"}, h("div", {class: "list"}, h("div", {class: "top"}, filter), list), talk), talk, rows};
    main.replaceChildren(chats.el);
  }
  chats.el.classList.toggle("open", !!id);
  for (const [t, el] of chats.rows) if (t.id === +id) el.setAttribute("aria-current", "page"); else el.removeAttribute("aria-current");
  if (id && at === "media") await chatMedia(chats.talk, id, kind);
  else if (id) await conversation(chats.talk, id, at); else chats.talk.replaceChildren(empty("Pick a conversation", many(chats.rows.length, "conversation") + " in your backups."));
}

async function conversation(talk, id, at) {
  const mine = visit, t = await api("thread", {id, around: at});
  if (mine !== visit) return;
  const scroll = h("div", {class: "scroll", tabindex: 0}), group = t.people.length > 2;
  let before = t.before, after = t.after, busy = false;
  const jump = h("select", {"aria-label": "Jump to a month", onchange: () => { location.hash = go("messages", id, jump.value); }},
    h("option", {value: ""}, "Jump to…"), (t.months || []).map(([m, first, n]) => h("option", {value: first},
      `${monthDate(Date.parse(m + "-15T12:00:00Z") / 1000)} (${number(n)})`)));
  const find = h("input", {type: "search", placeholder: "Search here", "aria-label": "Search this conversation"});
  const head = h("header", {}, h("a", {class: "back", href: go("messages")}, "‹ All"),
    h("div", {}, h("h2", {}, t.title), h("span", {class: "count"}, many(t.n, "message") + (group ? ", " + many(t.people.length, "person", "people") : ""))),
    h("a", {class: "plain", href: go("messages", id, "media")}, "Media"), jump, h("form", {onsubmit: e => { e.preventDefault(); searchIn(); }}, find));
  const lines = h("div");
  scroll.append(lines);

  function draw(list, previous) {
    const out = [];
    for (const m of list) {
      const day = dayDate(m.ts), fresh = !previous || dayDate(previous.ts) !== day;
      if (fresh) out.push(h("div", {class: "day"}, day));
      const start = fresh || previous.who !== m.who || m.ts - previous.ts > 1800;
      out.push(bubble(m, start, group));
      previous = m;
    }
    return out;
  }
  let first = t.messages[0], last = t.messages.at(-1);
  lines.append(...draw(t.messages));

  async function older() {
    if (busy || !before) return;
    busy = true;
    const r = await api("thread", {id, before}).finally(() => { busy = false; });
    before = r.before;
    if (r.messages.length) {
      const height = scroll.scrollHeight;
      if (dayDate(r.messages.at(-1).ts) === dayDate(first.ts)) lines.firstElementChild?.remove();
      lines.prepend(...draw(r.messages));
      first = r.messages[0];
      scroll.scrollTop += scroll.scrollHeight - height;
    }
  }
  async function newer() {
    if (busy || !after) return;
    busy = true;
    const r = await api("thread", {id, after}).finally(() => { busy = false; });
    after = r.after;
    if (r.messages.length) { lines.append(...draw(r.messages, last)); last = r.messages.at(-1); }
  }
  async function searchIn() {
    const q = find.value.trim();
    if (!q) return;
    const r = await api("search", {q, thread: id});
    scroll.replaceChildren(h("div", {class: "head"}, h("h2", {}, many(r.counts.message || 0, "match", "matches")),
      h("a", {href: go("messages", id), onclick: e => { e.preventDefault(); conversation(talk, id, at); }}, "Back to the conversation")),
      h("div", {class: "rows"}, r.results.map(x => hit(x, q))));
    scroll.scrollTop = 0;
    before = after = null;
  }
  scroll.addEventListener("scroll", () => {
    if (scroll.scrollTop < 500) older();
    if (scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 500) newer();
  }, {passive: true});
  if (!t.n) lines.append(empty("No messages here", "The backup lists this conversation without any messages."));
  talk.replaceChildren(head, scroll);
  const target = at && lines.querySelector(`[data-id="${+at}"]`);
  if (target) { target.classList.add("hit"); target.scrollIntoView({block: "center"}); }
  else {
    // Photos have no height until they load, so stay at the newest message while they do.
    const bottom = () => { scroll.scrollTop = scroll.scrollHeight; };
    bottom();
    let stay = true;
    for (const name of ["wheel", "touchstart", "keydown", "pointerdown"]) scroll.addEventListener(name, () => { stay = false; }, {once: true, passive: true});
    lines.addEventListener("load", () => stay && bottom(), true);
  }
}

function bubble(m, start, group) {
  const x = m.extra, parts = [];
  if (x.unsent && !m.text && !m.media.length) parts.push(h("span", {class: "quiet"}, "Message unsent"));
  else if (x.note) parts.push(h("span", {class: "quiet"}, m.text));
  else if (m.text) parts.push(h("div", {class: "bubble"}, linked(m.text)));
  for (const f of m.media) {
    if (f.kind === "audio" && !f.missing) parts.push(h("audio", {src: "/media/" + f.id, controls: true, preload: "none"}));
    else if (f.kind === "file" && !f.missing) parts.push(h("a", {class: "bubble", href: `/media/${f.id}?download`, download: true}, "Download " + f.name));
    else parts.push(h("button", {class: "pic" + (f.kind === "sticker" ? " sticker" : ""), "aria-label": `Open ${f.kind}`, disabled: f.missing,
      onclick: () => show(m.media.filter(y => y.kind !== "audio" && y.kind !== "file").map(media => ({media, about: () => [h("h2", {}, m.who), stamp(m.ts), m.text && h("p", {}, linked(m.text))]})),
        Math.max(0, m.media.filter(y => y.kind !== "audio" && y.kind !== "file").indexOf(f)))}, thumb(f),
      f.kind === "video" && !f.missing && h("span", {class: "badge"}, "Video")));
  }
  if (x.share) parts.push(h("div", {class: "bubble"}, h("div", {class: "shared"}, x.share.owner && h("small", {}, "Shared from " + x.share.owner),
    x.share.text && x.share.text !== x.share.link && h("div", {}, linked(x.share.text)), web(x.share.link))));
  if (x.call !== undefined) parts.push(h("span", {class: "quiet"}, x.call ? `Call, ${many(Math.max(1, Math.round(x.call / 60)), "minute")}` : "Missed call"));
  if (!parts.length) parts.push(h("span", {class: "quiet"}, x.sent || "The backup has no content for this message"));
  return h("div", {class: "msg" + (m.mine ? " mine" : "") + (start ? " start" : ""), "data-id": m.id},
    start && group && !m.mine && h("span", {class: "who"}, m.who), parts,
    x.reactions && h("span", {class: "reacts", title: x.reactions.map(r => `${r.r} ${r.who}`).join("\n")}, x.reactions.map(r => r.r).join(" ")),
    start && stamp(m.ts, clock));
}

async function activity(grp, file, one) {
  const mine = visit, {groups} = await api("groups");
  if (mine !== visit) return;
  if (!groups.length) return main.replaceChildren(empty("No activity yet", "Likes, comments, followers and the rest appear here."));
  const at = groups.find(g => g.grp === grp && g.file === file) || groups.find(g => g.grp === "Likes") || groups[0];
  const names = [...new Set(groups.map(g => g.grp))], box = h("div"), filter = h("input", {class: "filter", type: "search", placeholder: "Filter this list", "aria-label": "Filter this list"});
  const start = q => {
    box.parentElement.querySelectorAll(".more").forEach(el => el.remove());
    box.replaceChildren();
    return feed(box, async before => { const r = await api("records", one ? {id: one} : {grp: at.grp, file: at.file, q, before}); return [r.records, r.next]; }, record, "rows")
      .then(n => { if (n === 0) box.append(empty("Nothing matches", "Try another word.")); });
  };
  let timer;
  filter.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { visit++; start(filter.value.trim()); }, 250); });
  const side = h("div", {class: "side"}, names.map(n => [h("h3", {}, n), groups.filter(g => g.grp === n).map(g =>
    h("a", {href: go("activity", g.grp, g.file), "aria-current": g === at && "page"}, g.file, h("span", {class: "count"}, number(g.n))))]));
  main.replaceChildren(h("div", {class: "split"}, side, h("div", {}, h("div", {class: "head"}, h("h1", {}, at.file),
    one ? h("a", {href: go("activity", at.grp, at.file)}, "Show the whole list") : filter), box)));
  await start("");
  side.querySelector("[aria-current]")?.scrollIntoView({block: "nearest"});
}

function record(r) {
  const plain = r.fields.filter(f => f.length === 2 && f[1] && !/^https?:/.test(f[1]));
  const title = r.title || r.who || (plain[0] || [])[1] || r.file, rest = r.fields.filter(f => f[1] !== title && f[1] !== r.text && f[1] !== r.url);
  return h("div", {class: "row"}, r.ts ? stamp(r.ts) : h("time", {}, r.date ? "Backup " + r.date : ""), h("div", {},
    h("p", {}, h("strong", {}, title), r.who && r.who !== title && " · " + r.who), r.text && r.text !== title && h("p", {class: "text"}, linked(r.text)),
    r.url && h("p", {}, web(r.url)), r.media.length > 0 && h("div", {class: "minis"}, r.media.map((m, i) =>
      h("button", {class: "tile", disabled: m.missing, "aria-label": "Open " + m.kind, onclick: () => show(r.media.map(media => ({media, about: () => [h("h2", {}, title), stamp(r.ts)]})), i)}, thumb(m)))),
    rest.length > 0 && h("details", {}, h("summary", {}, "Details"), fields(rest))));
}

function hit(r, q) {
  const words = q.split(/\s+/).filter(Boolean);
  if (r.kind === "message") return h("a", {class: "row", href: go("messages", r.thread, r.id)}, stamp(r.ts), h("div", {},
    h("p", {}, h("strong", {}, r.title), r.who && r.who !== r.title && " · " + r.who), h("p", {class: "text"}, marked(r.text, words))));
  if (r.kind === "item") return h("a", {class: "row", href: "#", onclick: async e => { e.preventDefault(); show(slidesOf(await api("item", {id: r.id}))); }}, stamp(r.ts), h("div", {},
    h("p", {}, h("strong", {}, (KINDS[r.type] || KINDS.other)[0])), h("p", {class: "text"}, marked(r.text, words)),
    r.media.length > 0 && h("div", {class: "minis"}, h("span", {class: "tile"}, thumb(r.media[0])))));
  return h("a", {class: "row", href: go("activity", r.grp, r.file, r.id)}, stamp(r.ts), h("div", {},
    h("p", {}, h("strong", {}, r.file)), h("p", {class: "text"}, marked(r.text, words))));
}
// Inside a link, so addresses in the text stay plain.
const marked = (text, words) => linked(text, words).map(x => x.tagName === "A" ? x.textContent : x);

async function search(q = "", kind = "") {
  $("find").q.value = q;
  if (!q.trim()) return main.replaceChildren(empty("Search everything", "Type a word, a name or part of one."));
  const mine = visit, first = await api("search", {q, kind});
  if (mine !== visit) return;
  const total = Object.values(first.counts).reduce((a, b) => a + b, 0), box = h("div");
  const tabs = [["", "All", total], ["message", "Messages", first.counts.message || 0], ["item", "Posts", first.counts.item || 0], ["record", "Activity", first.counts.record || 0]];
  main.replaceChildren(h("div", {class: "head"}, h("h1", {}, "Results for “" + q + "”"), h("div", {class: "tabs"}, tabs.map(([k, name, n]) =>
    h("a", {href: go("search", q, k), "aria-current": k === kind && "page"}, name, h("span", {class: "count"}, number(n)))))), box);
  if (picked && info.accounts.length > 1) box.before(h("p", {}, `Only in ${service(info.accounts.find(a => a.id === picked))}. `,
    h("button", {class: "plain", onclick: () => choose(0)}, "Search every account")));
  if (!first.results.length) return box.append(empty("Nothing found", "Every word has to be in the same message or post."));
  let batch = first;
  await feed(box, async before => { if (before) batch = await api("search", {q, kind, before}); return [batch.results, batch.next]; }, r => hit(r, q), "rows");
}

async function backups() {
  info = await api("status");
  const shown = info.accounts.filter(a => !picked || a.id === picked), sent = info.exports.filter(e => !picked || e.account === picked);
  const problems = sent.flatMap(e => e.errors.map(([file, why]) => [e.date, file, why])), sum = key => shown.reduce((n, a) => n + a[key], 0);
  const check = h("button", {class: "plain", disabled: info.working, onclick: async () => {
    check.disabled = true; check.textContent = "Checking…";
    await fetch("/api/check", {method: "POST"});
    do { await new Promise(r => setTimeout(r, 1500)); info = await api("status"); } while (info.working);
    accounts(); if (location.hash === "#/backups") backups();
  }}, info.working ? "Checking…" : "Check for new backups");
  page(h("div", {class: "head"}, h("h1", {}, "Backups"), check, h("button", {class: "plain", onclick: async () => {
    await fetch("/logout", {method: "POST"}); location.replace("/login"); }}, "Sign out")),
    info.error && h("p", {}, "The last check didn't work, so this is the previous view. Is the backup folder there?"),
    info.waiting > 0 && h("p", {}, many(info.waiting, "new export") + " still being copied in. The next check picks it up."),
    h("div", {class: "facts"}, [[sent.length, "exports"], [sum("messages"), "messages"], [sum("items"), "posts and stories"], [sum("records"), "activity records"], [sum("missing"), "files named but not in the backups"]]
      .map(([n, name]) => h("div", {}, h("b", {}, number(n)), h("span", {}, name)))),
    h("p", {}, "Exports are merged here without duplicates, and nothing in them is ever changed. Last checked ", stamp(Date.parse(info.checked) / 1000), "."),
    h("div", {class: "rows wide"}, h("table", {}, h("thead", {}, h("tr", {}, ["Export", "Account"].map(x => h("th", {}, x)), ["Files", "Size", "New messages", "New posts", "New activity"].map(x => h("th", {class: "num"}, x)))),
      h("tbody", {}, sent.map(e => h("tr", {}, h("td", {}, e.date), h("td", {}, service(info.accounts.find(a => a.id === e.account))),
        [number(e.files), bytes(e.bytes), ...["messages", "posts", "records"].map(k => number(e.new[k] || 0))].map(x => h("td", {class: "num"}, x))))))),
    problems.length > 0 && h("details", {}, h("summary", {}, many(problems.length, "file") + " couldn't be read"),
      h("dl", {}, problems.map(([date, file, why]) => [h("dt", {}, date), h("dd", {}, `${file} (${why})`)]))),
    h("p", {class: "count"}, "Social Shoebox " + info.app));
}

// -- start ------------------------------------------------------------------------------------
const PAGES = {posts, messages, gallery, activity, search, backups};

// Accounts are remembered by name: their numbers change when the index is rebuilt.
const label = a => a.service + "/" + a.name;
const holds = a => [[a.messages, "message"], [a.items, "post"], [a.records, "activity record"]].filter(x => x[0]).map(([n, one]) => many(n, one)).join(", ") || "Empty";

function accounts() {
  const saved = localStorage.getItem("account"), size = a => a.messages + a.items + a.records;
  const now = info.accounts.find(a => label(a) === saved) || (saved !== "all" && [...info.accounts].sort((a, b) => size(b) - size(a))[0]);
  picked = now ? now.id : 0;
  const line = (id, name, small) => h("button", {"aria-pressed": String(id === picked), onclick: () => choose(id)}, h("strong", {}, name), h("span", {}, small));
  switcher.hidden = info.accounts.length < 2;
  switcher.firstElementChild.replaceChildren(...(now ? [h("small", {}, maker(now)), h("span", {}, person(now))] : [h("small", {}, "Showing"), h("span", {}, "All accounts")]));
  switcher.firstElementChild.setAttribute("aria-label", "Switch account. Now showing " + (now ? service(now) : "all accounts"));
  switcher.lastElementChild.replaceChildren(...info.accounts.map(a => line(a.id, service(a), holds(a))), line(0, "All accounts together", many(info.accounts.length, "account")));
}

function choose(id) {
  const account = info.accounts.find(a => a.id === id), at = location.hash;
  localStorage.setItem("account", account ? label(account) : "all");
  accounts();
  switcher.open = false;
  chats = null;
  main.replaceChildren();
  // An open conversation or list may not be in this account, so go to the top of the section. A section with nothing in it leads to messages.
  const name = at.replace(/^#\/?/, "").split("/")[0] || "posts", none = {posts: "items", activity: "records"}[name];
  const to = name === "search" ? at : go(account && none && !account[none] && account.messages ? "messages" : name);
  if (to === at) route(); else location.hash = to;
}
document.addEventListener("click", e => { if (!switcher.contains(e.target)) switcher.open = false; });
switcher.addEventListener("keydown", e => { if (e.key === "Escape") { switcher.open = false; switcher.firstElementChild.focus(); } });

async function route() {
  let [name, ...rest] = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  if (!PAGES[name]) name = "posts";
  visit++;
  if (viewer.open) viewer.close();
  release(main);
  $("nav").querySelectorAll("a").forEach(a => a.dataset.page === name ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  if (name !== "messages") { main.classList.remove("fixed"); chats = null; window.scrollTo(0, 0); }
  if (name !== "search") $("find").q.value = "";
  try {
    await PAGES[name](...rest.map(x => x || undefined));
  } catch (error) {
    main.classList.remove("fixed");
    main.replaceChildren(empty("This page didn't load", error.message === "building" ? "The backups are still being read for the first time." : error.message + ". Reload to try again."));
  }
}

async function start() {
  $("nav").append(...NAV.map(([key, name]) => h("a", {href: go(key), "data-page": key}, name)));
  $("find").addEventListener("submit", e => { e.preventDefault(); location.hash = go("search", e.target.q.value.trim()); });
  info = await api("status");
  while (info.building) {
    main.replaceChildren(info.error ? empty("No backups found", "Check that the backup folder is mounted and holds an export folder.")
      : empty("Reading your backups", "The first time can take a few minutes. This page opens by itself."));
    await new Promise(r => setTimeout(r, 2000));
    info = await api("status");
  }
  accounts();
  window.addEventListener("hashchange", route);
  const first = info.accounts.find(a => a.id === picked);
  if (!location.hash && first && !first.items && first.messages) location.replace(go("messages")); else route();
}
start().catch(() => main.replaceChildren(empty("Can't reach the server", "Reload to try again.")));
