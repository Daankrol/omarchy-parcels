.pragma library

// Pure helpers for the widget, kept out of QML so tests/model.test.js can
// run them under node.

var STATES = ["registered", "in_transit", "out_for_delivery", "ready_for_pickup", "delivered", "exception", "unknown"]

var GLYPHS = {
  registered: "\u{F03D7}",       // md-package_variant_closed
  in_transit: "\u{F053D}",       // md-truck
  out_for_delivery: "\u{F0788}", // md-truck_fast
  ready_for_pickup: "\u{F04DC}", // md-store
  delivered: "\u{F05E0}",        // md-check_circle
  exception: "\u{F0028}",        // md-alert_circle
  unknown: "\u{F03D7}"
}

var MAX_PARCELS = 100

function str(value, limit) {
  if (value === null || value === undefined) return ""
  var text = String(value).replace(/[\u0000-\u001f\u007f]+/g, " ")
  return text.length > (limit || 240) ? text.slice(0, limit || 240) : text
}

function isoOrEmpty(value) {
  var text = str(value, 40)
  return /^\d{4}-\d{2}-\d{2}T/.test(text) ? text : ""
}

function cleanParcel(raw) {
  if (!raw || typeof raw !== "object") return null
  var code = str(raw.code, 40)
  if (!/^[A-Z0-9]{6,40}$/.test(code)) return null
  var state = STATES.indexOf(raw.state) >= 0 ? raw.state : "unknown"
  var url = str(raw.url, 400)
  if (!/^https:\/\//.test(url)) url = ""
  var events = Array.isArray(raw.events) ? raw.events.slice(-40) : []
  return {
    code: code,
    carrier: str(raw.carrier, 20),
    carrierName: str(raw.carrierName, 20) || str(raw.carrier, 20),
    label: str(raw.label, 80),
    state: state,
    statusText: str(raw.statusText),
    etaFrom: isoOrEmpty(raw.etaFrom),
    etaTo: isoOrEmpty(raw.etaTo),
    deliveredAt: isoOrEmpty(raw.deliveredAt),
    url: url,
    trackable: raw.trackable !== false,
    error: str(raw.error),
    source: str(raw.source, 80),
    events: events.map(function(e) {
      return { time: isoOrEmpty(e && e.time), text: str(e && e.text), location: str(e && e.location, 60) }
    }).filter(function(e) { return e.text !== "" })
  }
}

// The status file the CLI writes, validated. Anything unreadable is empty.
function parse(text) {
  var doc = { parcels: [], errors: [], synced: "", syncing: false }
  if (!text) return doc
  var raw
  try { raw = JSON.parse(text) } catch (e) { return doc }
  if (!raw || typeof raw !== "object") return doc
  var list = Array.isArray(raw.parcels) ? raw.parcels.slice(0, MAX_PARCELS) : []
  for (var i = 0; i < list.length; i++) {
    var parcel = cleanParcel(list[i])
    if (parcel) doc.parcels.push(parcel)
  }
  var errors = Array.isArray(raw.errors) ? raw.errors.slice(0, 10) : []
  doc.errors = errors.map(function(e) {
    return { account: str(e && e.account, 80), error: str(e && e.error) }
  })
  doc.synced = isoOrEmpty(raw.synced || raw.updated)
  doc.syncing = raw.syncing === true
  return doc
}

function summary(parcels) {
  var active = 0, outForDelivery = 0, pickup = 0, problems = 0
  var lead = null
  for (var i = 0; i < parcels.length; i++) {
    var p = parcels[i]
    if (p.state === "delivered") continue
    active++
    if (p.state === "out_for_delivery") outForDelivery++
    if (p.state === "ready_for_pickup") pickup++
    if (p.state === "exception") problems++
    if (!lead) lead = p   // the CLI sorts most urgent first
  }
  return { active: active, outForDelivery: outForDelivery, pickup: pickup, problems: problems, lead: lead }
}

function barGlyph(sum) {
  if (sum.problems > 0) return GLYPHS.exception
  if (sum.outForDelivery > 0) return GLYPHS.out_for_delivery
  if (sum.pickup > 0) return GLYPHS.ready_for_pickup
  return GLYPHS.registered
}

function dayOffset(date, now) {
  var a = new Date(date.getFullYear(), date.getMonth(), date.getDate())
  var b = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  return Math.round((a - b) / 86400000)
}

// { day: "today" | "tomorrow" | "date", date: Date, from: Date, to: Date|null, hasTime }
function eta(parcel, now) {
  if (!parcel || !parcel.etaFrom || parcel.state === "delivered") return null
  var from = new Date(parcel.etaFrom)
  if (isNaN(from.getTime())) return null
  var to = parcel.etaTo ? new Date(parcel.etaTo) : null
  if (to && isNaN(to.getTime())) to = null
  var offset = dayOffset(from, now || new Date())
  var hasTime = !!to || from.getHours() !== 0 || from.getMinutes() !== 0
  return { day: offset === 0 ? "today" : (offset === 1 ? "tomorrow" : "date"), from: from, to: to, hasTime: hasTime, past: offset < 0 }
}

// User input for "add": a code only, upper case, no spaces.
function normalizeCode(text) {
  var code = String(text || "").replace(/[\s-]+/g, "").toUpperCase()
  return /^[A-Z0-9]{6,40}$/.test(code) ? code : ""
}

function minutesSince(iso, now) {
  if (!iso) return Infinity
  var t = new Date(iso).getTime()
  if (isNaN(t)) return Infinity
  return ((now || new Date()).getTime() - t) / 60000
}

// Delivered parcels, most recent first.
function delivered(parcels) {
  return parcels.filter(function(p) { return p.state === "delivered" }).sort(function(a, b) {
    return (b.deliveredAt || "").localeCompare(a.deliveredAt || "")
  })
}
