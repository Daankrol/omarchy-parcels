// Run: node tests/model.test.js
const fs = require("fs")
const path = require("path")
const vm = require("vm")
const assert = require("assert")

const source = fs.readFileSync(path.join(__dirname, "..", "Model.js"), "utf8").replace(/^\.pragma library\s*$/m, "")
const M = {}
vm.createContext(M)
vm.runInContext(source, M)

let passed = 0
function test(name, fn) { fn(); passed++ }

test("bad input parses to an empty document", () => {
  for (const text of ["", "nope", "null", "[]", '{"parcels": 5}']) {
    const doc = M.parse(text)
    assert.strictEqual(doc.parcels.length, 0)
  }
})

test("invalid codes, states and urls are dropped or neutralised", () => {
  const doc = M.parse(JSON.stringify({ parcels: [
    { code: "<b>x</b>", state: "delivered" },
    { code: "3SABCD1234567", state: "hacked", url: "javascript:alert(1)", label: "a\u0007b" },
  ] }))
  assert.strictEqual(doc.parcels.length, 1)
  assert.strictEqual(doc.parcels[0].state, "unknown")
  assert.strictEqual(doc.parcels[0].url, "")
  assert.strictEqual(doc.parcels[0].label, "a b")
})

test("long text is bounded", () => {
  const doc = M.parse(JSON.stringify({ parcels: [{ code: "3SABCD1234567", label: "x".repeat(5000), statusText: "y".repeat(5000) }] }))
  assert.ok(doc.parcels[0].label.length <= 80)
  assert.ok(doc.parcels[0].statusText.length <= 240)
})

test("summary counts active parcels and picks the first as lead", () => {
  const doc = M.parse(JSON.stringify({ parcels: [
    { code: "AAAAAA1", state: "out_for_delivery" },
    { code: "AAAAAA2", state: "in_transit" },
    { code: "AAAAAA3", state: "delivered" },
  ] }))
  const s = M.summary(doc.parcels)
  assert.strictEqual(s.active, 2)
  assert.strictEqual(s.outForDelivery, 1)
  assert.strictEqual(s.lead.code, "AAAAAA1")
  assert.strictEqual(M.barGlyph(s), M.GLYPHS.out_for_delivery)
})

test("eta says today/tomorrow and keeps the window", () => {
  const now = new Date(2026, 11, 8, 9, 0)
  const today = M.eta({ state: "in_transit", etaFrom: new Date(2026, 11, 8, 14, 0).toISOString(), etaTo: new Date(2026, 11, 8, 16, 30).toISOString() }, now)
  assert.strictEqual(today.day, "today")
  assert.ok(today.hasTime && today.to)
  const tomorrow = M.eta({ state: "in_transit", etaFrom: new Date(2026, 11, 9, 0, 0).toISOString() }, now)
  assert.strictEqual(tomorrow.day, "tomorrow")
  assert.strictEqual(tomorrow.hasTime, false)
  assert.strictEqual(M.eta({ state: "delivered", etaFrom: now.toISOString() }, now), null)
})

test("normalizeCode accepts codes only", () => {
  assert.strictEqual(M.normalizeCode(" 3s abcd-1234567 "), "3SABCD1234567")
  assert.strictEqual(M.normalizeCode("rm -rf /"), "")
  assert.strictEqual(M.normalizeCode("abc"), "")
})

test("delivered lists the most recent first", () => {
  const list = M.delivered([
    { code: "A", state: "delivered", deliveredAt: "2026-12-01T10:00:00Z" },
    { code: "B", state: "in_transit" },
    { code: "C", state: "delivered", deliveredAt: "2026-12-05T10:00:00Z" },
  ])
  assert.deepStrictEqual(list.map(p => p.code), ["C", "A"])
})

console.log(`${passed} model tests passed`)
