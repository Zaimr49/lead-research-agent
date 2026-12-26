// The visitor's lists: how they grow from the server's events, and how the browser keeps them.
// Nothing here touches the page.
export const VERDICT = { fit: 'Good fit', 'not a fit': 'Not a fit', 'needs review': 'Needs a check' }
export const STAGES = ['To contact', 'Contacted', 'Replied', 'Not interested']
const KEY = 'list:'
const TOO_LATE = 'There was no time left to finish'

export const newList = (job) => ({
  id: Date.now().toString(36) + Math.random().toString(36).slice(2, 5), made: Date.now(), ids: [], cost: 0, seconds: 0,
  search: job.search, offer: job.offer, wanted: job.wanted, criteria: job.criteria, leads: [], queue: [], finder: [], state: 'finding', error: '',
})
export const working = (list) => list.state === 'finding' || list.state === 'running'
const unfinished = (lead) => !lead.result
const later = (list, leads) => { list.queue = [...leads.map(({ host, name }) => ({ host, name })), ...list.queue] }

/** Adds one server event. A list can be added to by several runs, so lead numbers start at `offset`. */
export function apply(list, event) {
  const lead = list.leads[list.offset + event.lead]
  if (event.id && !list.ids.includes(event.id)) list.ids.push(event.id)
  switch (event.event) {
    case 'finding':
      Object.assign(list, { state: 'finding', offset: list.leads.length, model: event.model })
      break
    case 'searched': case 'skipped':
      list.finder.push(event)
      break
    case 'found':
      list.finder.push(event)
      list.leads.push({ host: event.host, name: event.name, why: event.why, steps: [] })
      break
    case 'failed':
      list.error = event.error
      break
    case 'list': {
      list.offset ??= list.leads.length // a run on given websites has no finding step
      const found = list.leads.splice(list.offset)
      list.leads.push(...event.leads.map((l) => ({ why: found.find((f) => f.host === l.host)?.why, ...l, steps: [] })))
      if (!list.criteria.length) list.criteria = event.criteria
      Object.assign(list, { state: 'running', model: event.model, offer: event.offer || list.offer, cost: list.cost + (event.find_cost ?? 0) })
      break
    }
    case 'start': Object.assign(lead, { began: event.t }); break
    case 'result':
      Object.assign(lead, { result: event })
      list.cost += event.cost
      break
    case 'writing': lead.writing = true; break
    case 'email': addEmail(list, lead, event); break
    case 'done': finish(list, event.t); break
    default: lead.steps.push(event)
  }
}

export function addEmail(list, lead, event) {
  lead.writing = false
  if (event.email) Object.assign(lead, { email: { ...event.email }, noEmail: null })
  else lead.noEmail = event.problems
  list.cost += event.cost ?? 0
}

function finish(list, seconds = 0) {
  const late = list.leads.filter((l) => l.result?.error?.startsWith(TOO_LATE))
  list.leads = list.leads.filter((l) => !late.includes(l))
  later(list, late)
  Object.assign(list, { state: 'done', seconds: list.seconds + seconds })
  delete list.offset
}

/** Ends a run early. Companies that were not finished wait in the queue. */
export function halt(list) {
  later(list, list.leads.filter(unfinished))
  list.leads = list.leads.filter((l) => l.result)
  list.leads.forEach((l) => { l.writing = false })
  list.state = 'stopped'
  delete list.offset
}

export const titleOf = (list) => list.search || (list.leads.length + list.queue.length === 1 ? [...list.leads, ...list.queue][0].host : `My list of ${list.leads.length + list.queue.length} companies`)
export const answersOf = (list, lead) => list.criteria.map((c) => lead.result?.report?.findings.find((f) => f.criterion === c.id) ?? { criterion: c.id, answer: 'unknown', quote: '', url: '' })

export function ranked(list) {
  const place = (l) => (l.result ? 0 : l.began !== undefined ? 1 : 2)
  const compare = (a, b) => a.reduce((found, value, i) => found || value - b[i], 0)
  return [...list.leads].sort((a, b) => place(a) - place(b) || (a.result && b.result ? compare(a.result.rank, b.result.rank) : 0))
}

/** `rows` are {list, lead}. Lists may ask different questions, so each question gets its own columns. */
export function toCsv(rows) {
  // A leading =, +, - or @ would run as a formula in a spreadsheet, and quotes come from strangers.
  const cell = (value) => `"${String(value ?? '').replace(/^[=+\-@\t\r]/, "'$&").replaceAll('"', '""')}"`
  const questions = [...new Set(rows.flatMap(({ list }) => list.criteria.map((c) => c.question)))]
  const lines = [['Company', 'Website', 'Result', 'Stage', 'What they do', ...questions.flatMap((q) => [q, 'Quote', 'Page']), 'Email subject', 'Email', 'Notes']]
  for (const { list, lead } of rows) {
    const answers = answersOf(list, lead)
    lines.push([lead.name || lead.host, lead.host, VERDICT[lead.result?.verdict], lead.stage, lead.result?.report?.summary,
      ...questions.flatMap((q) => { const f = answers[list.criteria.findIndex((c) => c.question === q)]; return f ? [f.answer, f.quote, f.url] : ['', '', ''] }),
      lead.email?.subject, lead.email?.body, lead.note])
  }
  return '\ufeff' + lines.map((l) => l.map(cell).join(',')).join('\r\n')
}

// Storage. Every list has its own key, so saving one never rewrites the others.
export function loadAll(store = localStorage) {
  const lists = []
  for (const key of Object.keys(store)) {
    if (!key.startsWith(KEY)) continue
    try {
      const list = JSON.parse(store.getItem(key))
      if (working(list)) halt(list) // the page was closed while it ran
      list.leads.forEach((l) => { l.writing = false })
      lists.push(list)
    } catch { /* one damaged list must not hide the rest */ }
  }
  return lists.sort((a, b) => b.made - a.made)
}
export const save = (list, store = localStorage) => { if (!list.example) store.setItem(KEY + list.id, JSON.stringify(list)) }
export const forget = (list, store = localStorage) => store.removeItem(KEY + list.id)
