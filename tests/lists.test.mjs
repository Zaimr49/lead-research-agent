// node --test tests/lists.test.mjs
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { apply, halt, loadAll, newList, ranked, save, toCsv } from '../site/lists.js'

const criteria = [{ id: 'q1', question: 'Do they sell software?', must: true }]
const fresh = (job = {}) => newList({ search: 'Gym software', offer: '', wanted: 5, criteria, ...job })
const result = (lead, answer = 'yes', more = {}) => ({ event: 'result', lead, verdict: answer === 'yes' ? 'fit' : 'not a fit', rank: [answer === 'yes' ? 0 : 2, 0, 0], cost: 0.01, error: '', t: 3,
  report: { summary: 'S', findings: [{ criterion: 'q1', answer, quote: '=1+1', url: 'https://a.com' }] }, ...more })
const found = (host) => ({ event: 'found', host, name: host.toUpperCase(), why: 'w', t: 1 })
const started = (...hosts) => [{ event: 'finding', id: hosts.join(), t: 0 }, ...hosts.map(found), { event: 'list', id: hosts.join(), criteria, find_cost: 0.05, leads: hosts.map((host) => ({ host, name: host })), t: 2 }]
const play = (list, events) => events.forEach((e) => apply(list, e))

test('a second run adds to the list and leaves the first results alone', () => {
  const list = fresh()
  play(list, [...started('a.com', 'b.com'), result(0, 'no'), result(1), { event: 'done', t: 9 }])
  list.leads[1].note = 'call them'
  play(list, [...started('c.com'), { event: 'start', lead: 0, t: 1 }, result(0), { event: 'done', t: 5 }])
  assert.deepEqual(ranked(list).map((l) => l.host), ['b.com', 'c.com', 'a.com'])
  assert.equal(list.leads[1].note, 'call them')
  assert.equal(list.leads[2].why, 'w')
  assert.deepEqual([list.seconds, list.state, list.ids.length], [14, 'done', 2])
  assert.ok(Math.abs(list.cost - 0.13) < 1e-9)
})

test('companies that were not finished wait in the queue', () => {
  const list = fresh()
  play(list, [...started('a.com', 'b.com', 'c.com'), result(0)])
  halt(list)
  assert.deepEqual([list.leads.length, list.queue.map((l) => l.host)], [1, ['b.com', 'c.com']])
  const late = fresh()
  play(late, [...started('a.com', 'b.com'), result(0), result(1, 'no', { report: null, error: 'There was no time left to finish this one.' }), { event: 'done', t: 270 }])
  assert.deepEqual([late.leads.length, late.queue.map((l) => l.host)], [1, ['b.com']])
})

test('a closed page loses only what was not finished, and a damaged list hides nothing', () => {
  const store = Object.assign(Object.create({ getItem(k) { return this[k] }, setItem(k, v) { this[k] = v } }), { 'list:bad': '{', other: 'x' })
  const list = fresh()
  play(list, [...started('a.com', 'b.com'), result(0)])
  save(list, store)
  const [back, ...rest] = loadAll(store)
  assert.deepEqual([rest.length, back.state, back.leads.length, back.queue.length], [0, 'stopped', 1, 1])
})

test('an exported file cannot run formulas, and each question has its own column', () => {
  const list = fresh()
  play(list, [...started('a.com'), result(0)])
  const other = fresh({ criteria: [{ id: 'q1', question: 'Other "one"?' }] })
  play(other, [...started('b.com'), result(0)])
  const lines = toCsv([{ list, lead: list.leads[0] }, { list: other, lead: other.leads[0] }]).split('\r\n')
  assert.match(lines[0], /"Do they sell software\?","Quote","Page","Other ""one""\?"/)
  assert.match(lines[1], /"yes","'=1\+1","https:\/\/a\.com","","",""/)
})
