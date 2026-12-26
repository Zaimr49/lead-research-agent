// The app: what is on the screen and what the buttons do. The same page runs on the public
// site and on your own computer. Text from websites is only ever added as text, never as HTML.
import { STAGES, VERDICT, addEmail, answersOf, apply, forget, halt, loadAll, newList, ranked, save, titleOf, toCsv, working } from './lists.js'

const $ = (id) => document.getElementById(id)
const el = (tag, props = {}, ...kids) => {
  const node = document.createElement(tag)
  for (const [key, value] of Object.entries(props)) key.includes('-') ? value !== undefined && node.setAttribute(key, value) : (node[key] = value)
  node.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false && k !== ''))
  return node
}
const button = (text, onclick, className = 'button') => el('button', { type: 'button', className, onclick }, text)
const count = (n, one, many) => `${n} ${n === 1 ? one : many}`
const companies = (n) => count(n, 'company', 'companies')
const capital = (text) => text[0].toUpperCase() + text.slice(1)
const shortUrl = (url) => url.replace(/^https?:\/\/(www\.)?/, '').replace(/\/$/, '')

// Drawn on a 24 by 24 grid. These are the only things on the page made from markup.
const ICONS = {
  yes: 'm5 13 4 4L19 7', no: 'M6 6l12 12M18 6 6 18', unknown: 'M6 12h12', plus: 'M12 5v14M5 12h14', save: 'M6 4h12v16l-6-4.5L6 20z',
  export: 'M12 4v11m-4-4 4 4 4-4M5 20h14', edit: 'M4 20h4L19 9l-4-4L4 16zM13 7l4 4', trash: 'M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13', stop: 'M7 7h10v10H7z',
  list: 'M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01', mail: 'M4 6h16v12H4zM4 7l8 6 8-6', close: 'M6 6l12 12M18 6 6 18', open: 'M8 16 18 6M10 6h8v8', copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
}
function icon(name) {
  const box = document.createElement('span')
  box.innerHTML = `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[name]}"/></svg>`
  return box.firstChild
}
const withIcon = (name, node) => { node.prepend(icon(name)); return node }
const badge = (name) => el('span', { className: 'badge', 'aria-hidden': 'true' }, name.replace(/^the /i, '')[0].toUpperCase())
const answer = (value) => el('span', { className: `answer ${value}` }, icon(value), capital(value))

const IDEAS = ['Software companies that sell to gyms', 'Booking software for hair salons', 'Payroll software for restaurants']
const SUGGESTED = ['Do they offer a free trial?', 'Do they have an API for developers?', 'Are they hiring salespeople now?', 'Do they name any of their customers?']

let server = null // what this server allows, or null when searches cannot run
let lists = []
let disk = [] // on your own computer: lists saved by the server, such as the overnight ones
let example = null
let run = null // the one list being worked on: { list, stop }
let filter = 'all'
let stage = 'all'

// ---- Small helpers

let toastTimer
function toast(text) {
  $('toast').textContent = text
  $('toast').classList.add('on')
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => $('toast').classList.remove('on'), 2600)
}
function keep(list) {
  try { save(list) } catch { toast('This browser has no room left. Export and delete an old search.') }
}
const remembered = () => { try { return JSON.parse(localStorage.getItem('settings')) ?? {} } catch { return {} } }
const remember = (settings) => { try { localStorage.setItem('settings', JSON.stringify({ ...remembered(), ...settings })) } catch { /* only a convenience */ } }

async function send(path, data, signal) {
  let answer
  try {
    answer = await fetch(path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(data), signal })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new Error(server?.mode === 'local' ? 'The app is not running. Start it again in Terminal.' : 'The site could not be reached. Check your connection and try again.')
  }
  if (!answer.ok) throw new Error((await answer.json().catch(() => ({}))).error ?? 'Something went wrong. Try again.')
  return answer
}

function confirmDelete(what, more) {
  $('askwhat').textContent = what
  $('askmore').textContent = more
  $('ask').returnValue = 'no'
  $('ask').showModal()
  return new Promise((resolve) => { $('ask').onclose = () => resolve($('ask').returnValue === 'yes') })
}

function download(name, rows) {
  const link = el('a', { download: `${name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60) || 'leads'}.csv`, href: URL.createObjectURL(new Blob([toCsv(rows)], { type: 'text/csv' })) })
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  toast(`Exported ${companies(rows.length)}`)
}

// ---- Running a search

/** Sends one run and adds what comes back to the list. Throws only when it was refused before it started. */
async function work(list, job) {
  if (run) throw new Error('Another search is still running. Wait for it or stop it first.')
  const stop = new AbortController()
  run = { list, stop }
  list.error = ''
  try {
    const answer = await send('/api/research', {
      search: '', companies: '', offer: list.offer, wanted: list.wanted, skip: [],
      questions: list.criteria.map(({ question, must }) => ({ question, must })), ...job,
    }, stop.signal)
    if (!lists.includes(list)) lists.unshift(list)
    follow(list, answer)
  } catch (error) {
    run = null
    if (error.name !== 'AbortError') throw error
  }
}

async function follow(list, answer) {
  try {
    const reader = answer.body.pipeThrough(new TextDecoderStream()).getReader()
    let rest = ''
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      const lines = (rest + value).split('\n')
      rest = lines.pop()
      for (const line of lines) {
        const event = JSON.parse(line)
        apply(list, event)
        if (event.event === 'result' || event.event === 'list') keep(list)
      }
      draw()
    }
    if (working(list)) throw new Error('The connection was lost. What was finished is kept.')
  } catch (error) {
    if (working(list)) halt(list)
    if (error.name !== 'AbortError') list.error = error.message
  } finally {
    run = null
    if (lists.includes(list)) keep(list)
    draw()
    if (list.state === 'done' && !list.error && !location.hash.startsWith(`#/list/${list.id}`)) toast('Your search is finished')
  }
}

/** The next companies: first the ones still waiting, then new ones for the same description. */
async function more(list) {
  if (run) return
  const waiting = list.queue.slice(0, server.max_leads)
  const known = list.leads.map((l) => l.host)
  try {
    if (waiting.length) {
      list.queue = list.queue.slice(waiting.length)
      waiting.forEach((w) => { if (w.name) list.names = { ...list.names, [w.host]: w.name } })
      await work(list, { companies: waiting.map((l) => l.host).join('\n') })
    } else {
      await work(list, { search: list.search, skip: known.slice(-200) })
    }
  } catch (error) {
    list.queue = [...waiting, ...list.queue]
    list.error = error.message
  }
  draw()
}

const canSearch = (list) => !!server && !run && !list.example && (list.queue.length > 0 || !!list.search)
const moreText = (list) => (list.queue.length ? `Check the next ${Math.min(list.queue.length, server.max_leads)}` : `Find ${list.wanted} more`)

// ---- Sidebar

function when(time) {
  const day = new Date(time)
  const same = day.toDateString() === new Date().toDateString()
  return day.toLocaleString([], same ? { hour: 'numeric', minute: '2-digit' } : { day: 'numeric', month: 'short' })
}
const savedLeads = () => lists.flatMap((list) => list.leads.filter((l) => l.stage).map((lead) => ({ list, lead })))

function drawSide() {
  const [view, id] = place()
  const entry = (href, title, small, current) => el('a', { className: 'item', href, title, 'aria-current': current ? 'page' : undefined }, el('span', {}, title), el('small', {}, small))
  const hidden = remembered().hidden ?? []
  const known = new Set(lists.flatMap((l) => l.ids))
  const others = disk.filter((d) => !known.has(d.id) && !hidden.includes(d.id))
  $('lists').replaceChildren(
    ...lists.map((l) => entry(`#/list/${l.id}`, titleOf(l), working(l) ? 'Working on it now' : `${companies(l.leads.length)}, ${when(l.made)}`, view === 'list' && id === l.id)),
    ...others.map((d) => entry(`#/disk/${d.id}`, d.title, 'Saved on this computer', false)),
    !lists.length && !others.length ? el('p', {}, 'Your searches will be kept here.') : '',
    example ? entry('#/list/example', titleOf(example), 'Example', view === 'list' && id === 'example') : '')
  const saved = savedLeads().length
  $('leadcount').textContent = saved || ''
  $('toleads').toggleAttribute('aria-current', false)
  if (view === 'leads') $('toleads').setAttribute('aria-current', 'page')
}
function openMenu(on) {
  $('side').classList.toggle('on', on)
  $('shade').hidden = !on
  $('menu').setAttribute('aria-expanded', on)
  if (on) $('side').querySelector('a').focus()
}

// ---- New search

function drawHome() {
  const page = $('home').content.cloneNode(true)
  const at = Object.fromEntries([...page.querySelectorAll('[data-id]')].map((n) => [n.dataset.id, n]))
  const memory = remembered()
  const own = () => page_.querySelector('[name=source]:checked').value === 'list'
  const page_ = page.querySelector('.home')
  let found = [] // the websites in a pasted list

  const asked = () => [...at.questions.children].map((row) => ({ question: row.querySelector('textarea').value.trim(), must: row.querySelector('input').checked })).filter((q) => q.question)
  const most = server?.max_questions ?? 4
  const say = () => {
    const list = asked()
    at.toquestions.replaceChildren(icon('list'), count(list.length, 'question', 'questions'))
    at.tooffer.replaceChildren(icon('mail'), at.offer.value.trim() ? 'Emails on' : 'Emails off')
    at.nomust.textContent = list.some((q) => q.must) ? '' : 'No question is "must be yes", so every company will count as a good fit.'
    const rows = at.questions.children
    at.add.disabled = rows.length >= most
    for (const row of rows) row.querySelector('button').disabled = rows.length === 1
    at.tries.hidden = rows.length >= most
    at.tries.querySelectorAll('button').forEach((b) => { b.hidden = list.some((q) => q.question === b.textContent) })
    remember({ questions: list, offer: at.offer.value, search: at.search.value, companies: at.companies.value.length < 20_000 ? at.companies.value : '', own: own() })
  }
  const addQuestion = (question = '', must = false) => {
    const text = el('textarea', { rows: 1, value: question, maxLength: 300, placeholder: 'A yes or no question, such as: Do they hire remotely?', 'aria-label': 'Question' })
    text.onkeydown = (e) => { if (e.key === 'Enter') e.preventDefault() }
    const row = el('div', { className: 'question' }, text, el('label', {}, el('input', { type: 'checkbox', checked: must }), 'Must be yes'),
      button('Remove', () => { row.remove(); say(); at.add.focus() }, 'text'))
    at.questions.append(row)
    return text
  }
  const choose = () => {
    at.search.hidden = own()
    at.ideas.hidden = own()
    at.many.hidden = own()
    at.own.hidden = !own()
    at.start.textContent = own() ? 'Check my list' : 'Find companies'
    at.problem.textContent = ''
  }
  const toggle = (chip, box) => () => {
    box.hidden = !box.hidden
    chip.setAttribute('aria-expanded', !box.hidden)
    if (!box.hidden) box.querySelector('textarea').focus()
  }

  let turn = 0
  const read = async () => {
    const mine = ++turn
    found = []
    if (!at.companies.value.trim()) return void (at.count.textContent = '')
    try {
      const { count: total, skipped, leads } = await (await send('/api/check', { companies: at.companies.value })).json()
      if (mine !== turn) return
      found = leads
      at.count.textContent = !total ? 'No company websites found yet' : `${companies(total)} found${skipped ? `, ${count(skipped, 'row', 'rows')} without a website` : ''}.${total > server.max_leads ? ` It checks ${server.max_leads} at a time.` : ''}`
    } catch (error) {
      if (mine === turn) at.count.textContent = error.message
    }
  }
  const useFile = async (file) => {
    if (!file) return
    if (file.size > 2_000_000) return void (at.count.textContent = 'That file is too large. The limit is 2 MB.')
    page_.querySelector('[value=list]').checked = true
    choose()
    at.companies.value = await file.text()
    say()
    read()
  }

  const start = async (event) => {
    event.preventDefault()
    if (at.start.disabled) return
    const questions = asked()
    const search = own() ? '' : at.search.value.trim()
    const stopWith = (words, focus) => { at.problem.textContent = words; focus?.focus() }
    if (own()) await read()
    if (!own() && search.length < 10) return stopWith('Describe the companies you want in a few more words.', at.search)
    if (own() && !found.length) return stopWith('Add at least one company website, such as acme.com.', at.companies)
    if (!questions.length || questions.some((q) => q.question.length < 8)) {
      if (at.questionsbox.hidden) at.toquestions.click()
      return stopWith('Write each question as a full yes or no question.')
    }
    const offer = at.offer.value.trim()
    if (offer && offer.length < 10) return stopWith('Say what you sell in a few more words, or leave it empty.', at.offer)
    at.problem.textContent = ''
    at.start.disabled = true
    at.start.textContent = 'Starting'
    const list = newList({ search, offer, wanted: Math.min(Number(at.wanted.value), server.max_leads), criteria: questions.map((q, i) => ({ id: `q${i + 1}`, ...q })) })
    const now = found.slice(0, server.max_leads)
    list.queue = own() ? found.slice(server.max_leads) : []
    list.names = Object.fromEntries(found.filter((l) => l.name).map((l) => [l.host, l.name]))
    try {
      await work(list, own() ? { companies: now.map((l) => l.host).join('\n') } : { search })
      remember({ search: '', companies: '' })
      location.hash = `#/list/${list.id}`
    } catch (error) {
      at.problem.textContent = error.message
      at.start.disabled = false
      choose()
      at.problem.textContent = error.message
    }
  }

  const questions = memory.questions?.length ? memory.questions.slice(0, most) : server?.criteria ?? []
  questions.forEach((q) => addQuestion(q.question, q.must))
  at.offer.value = memory.offer ?? ''
  at.search.value = memory.search ?? ''
  at.companies.value = memory.companies ?? ''
  if (memory.own) page_.querySelector('[value=list]').checked = true
  const sizes = [3, 5, 10, 25].filter((n) => n <= (server?.max_leads ?? 5))
  at.wanted.append(...sizes.map((n) => el('option', { value: n, selected: n === (server?.mode === 'local' ? 10 : 5) }, String(n))))
  if (server?.mode === 'local') at.search.maxLength = at.offer.maxLength = 600
  at.ideas.append(...IDEAS.map((text) => button(text, () => { at.search.value = text; at.problem.textContent = ''; at.search.focus(); say() }, 'text')))
  at.tries.append(...SUGGESTED.map((text) => button(text, () => { addQuestion(text); say() }, 'text')))
  at.add.onclick = () => { addQuestion().focus(); say() }
  at.toquestions.onclick = toggle(at.toquestions, at.questionsbox)
  at.tooffer.onclick = toggle(at.tooffer, at.offerbox)
  at.search.onkeydown = (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); at.form.requestSubmit() } }
  at.form.onsubmit = start
  at.form.addEventListener('input', () => { at.problem.textContent = ''; say() })
  at.form.addEventListener('change', say)
  page_.querySelectorAll('[name=source]').forEach((r) => { r.onchange = choose })
  at.choose.onclick = () => at.file.click()
  at.file.onchange = () => { useFile(at.file.files[0]); at.file.value = '' }
  let wait
  at.companies.oninput = () => { clearTimeout(wait); wait = setTimeout(read, 300) }
  at.form.ondragover = (e) => { e.preventDefault(); at.form.classList.add('over') }
  at.form.ondragleave = () => at.form.classList.remove('over')
  at.form.ondrop = (e) => { e.preventDefault(); at.form.classList.remove('over'); useFile(e.dataTransfer.files[0]) }

  if (!server) {
    at.closed.hidden = false
    at.closed.textContent = 'Searching is not available right now. You can still open the example and your saved searches.'
    at.start.disabled = true
  } else if (run) {
    at.closed.hidden = false
    at.closed.append('A search is still running. ', el('a', { href: `#/list/${run.list.id}` }, 'See how it is going'), '. You can start another when it is done.')
    at.start.disabled = true
  }
  if (server?.mode === 'public') at.terms.textContent = 'Free to use, no account needed. A search takes about a minute.'
  drawExtra(at.extra)
  $('main').replaceChildren(page)
  choose()
  say()
  if (own() && server) read()
}

/** Under the form: your latest searches, or for a first visit three companies from the example. */
function drawExtra(box) {
  if (lists.length) {
    box.append(el('header', {}, el('h2', {}, 'Recent searches')), el('ul', { className: 'recent' }, lists.slice(0, 4).map((l) => el('li', {}, el('a', { href: `#/list/${l.id}` },
      el('strong', {}, titleOf(l)), el('span', { className: 'muted' }, working(l) ? 'Working on it now' : `${companies(l.leads.length)}, ${when(l.made)}`))))))
  } else if (example) {
    const picks = ranked(example).map((lead) => ({ lead, proof: answersOf(example, lead).find((f, i) => i && f.answer === 'yes') })).filter((p) => p.proof).slice(0, 3)
    box.append(el('header', {}, el('h2', {}, 'What you get back'), el('a', { href: '#/list/example' }, 'Open the full example')), el('ul', {}, picks.map(({ lead, proof }) => el('li', {}, el('a', { href: `#/list/example/${lead.host}` },
      badge(nameOf(example, lead)), el('div', {}, el('strong', {}, nameOf(example, lead)), el('p', {}, example.criteria.find((c) => c.id === proof.criterion).question.split('?')[0] + '? ', el('mark', {}, proof.quote))), answer('yes'))))))
  }
  box.hidden = !box.children.length
}

/** Opens the new search page with this list's description, questions and offer filled in. */
function again(list) {
  remember({ search: list.search, own: !list.search, companies: list.search ? '' : list.leads.map((l) => l.host).join('\n'), questions: list.criteria.map(({ question, must }) => ({ question, must })), offer: list.example ? '' : list.offer })
  location.hash = '#/'
}

// ---- Tables

const nameOf = (list, lead) => lead.name || list.names?.[lead.host] || lead.host
const fitness = (lead) => el('span', { className: `fitness ${lead.result.verdict.split(' ')[0]}` }, VERDICT[lead.result.verdict])
const stepText = (s) => ({
  searched: () => `Searched the web: ${s.query}`,
  found: () => `Found ${s.name} (${s.host}). ${s.why}`,
  skipped: () => `Skipped ${s.name}. ${s.reason}.`.replace('..', '.'),
  read_page: () => (s.error ? `Tried ${shortUrl(s.url)}. ${s.error}` : `Read ${shortUrl(s.url)}`),
  sent_back: () => 'Sent back: it answered "unknown" with pages still unread',
  rejected: () => 'Answers rejected',
  accepted: () => 'Answers accepted',
  downgraded: () => 'Unproven answers changed to "unknown"',
})[s.event]?.() ?? ''
const drawSteps = (steps, start = 0) => el('ol', { className: 'steps' }, steps.map((s) => el('li', {}, el('time', {}, `${Math.max(0, s.t - start).toFixed(1)} s`),
  el('div', {}, stepText(s), s.problems && el('ul', {}, s.problems.map((p) => el('li', {}, p.replace(/^q(\d+):/, 'Question $1:'))))))))

function setStage(list, lead, value) {
  lead.stage = value || undefined
  keep(list)
  draw()
}
function stagePicker(list, lead, label) {
  const pick = el('select', { 'aria-label': label, 'data-key': `stage-${list.id}-${lead.host}` }, STAGES.map((s) => el('option', { value: s, selected: s === lead.stage }, s)), el('option', { value: '' }, 'Remove from my leads'))
  pick.onchange = () => setStage(list, lead, pick.value)
  return pick
}

/** One row. Clicking anywhere opens the company, and its name is a real link for keyboards. */
function row(href, on, name, small, ...cells) {
  const link = el('a', { href, 'data-key': href }, name)
  const tr = el('tr', { className: on ? 'on' : '' }, el('td', { className: 'who' }, el('div', {}, badge(name), el('div', {}, link, small && el('p', {}, small)))), ...cells)
  tr.onclick = (e) => { if (!e.target.closest('a, button, select') && !String(getSelection())) location.hash = href }
  return tr
}

const filters = (options, current, choose) => el('div', { className: 'filters', role: 'group', 'aria-label': 'Show' }, options.filter(([, , n], i) => !i || n).map(([value, text, n]) =>
  el('button', { type: 'button', 'aria-pressed': String(value === current), 'data-key': `filter-${value}`, onclick: () => choose(value) }, `${text} ${n}`)))

function drawList(list, host) {
  const busy = working(list)
  const all = ranked(list)
  const done = all.filter((l) => l.result)
  const of = (verdict) => done.filter((l) => l.result.verdict === verdict).length
  if (filter !== 'all' && !of(filter)) filter = 'all'
  const shown = all.filter((l) => filter === 'all' || l.result?.verdict === filter)
  const here = `#/list/${list.id}`
  const fits = of('fit')
  const target = list.state === 'finding' ? 0 : done.length - (list.offset ?? 0)
  const size = list.leads.length - (list.offset ?? 0)
  const last = list.finder.at(-1)

  const sub = busy
    ? list.state === 'finding' ? `Looking for companies. ${size} of ${list.wanted} found so far.` : `Reading their websites. ${target} of ${size} done.`
    : `${companies(done.length)}, ${count(fits, 'good fit', 'good fits')}${list.queue.length ? `, ${list.queue.length} still to check` : ''}${server?.mode === 'local' && list.cost ? `. $${list.cost.toFixed(2)} of model use` : ''}`
  const actions = [
    busy && withIcon('stop', button('Stop', () => run?.stop.abort())),
    !busy && canSearch(list) && withIcon('plus', button(moreText(list), () => more(list), 'button main')),
    done.length > 0 && withIcon('export', button('Export CSV', () => download(titleOf(list), done.map((lead) => ({ list, lead: { ...lead, name: nameOf(list, lead) } }))))),
    !busy && withIcon('edit', button(list.example ? 'Try this search' : 'Change and run again', () => again(list))),
    !busy && !list.example && withIcon('trash', button('Delete', async () => {
      const mine = list.leads.filter((l) => l.stage).length
      if (!await confirmDelete('Delete this search?', mine ? `${companies(mine)} in My leads, with your notes, will be deleted too.` : 'Its results will be gone from this browser.')) return
      lists = lists.filter((l) => l !== list)
      forget(list)
      remember({ hidden: [...(remembered().hidden ?? []), ...list.ids].slice(-200) })
      location.hash = '#/'
    }, 'button quiet')),
  ]
  actions.forEach((b) => b && b.setAttribute('data-key', b.textContent))

  const status = (lead) => {
    if (lead.result) return [fitness(lead), lead.result.report && el('small', { className: 'score' }, `${answersOf(list, lead).filter((f) => f.answer === 'yes').length} of ${list.criteria.length} yes`)]
    return el('span', { className: 'muted' }, lead.began === undefined ? (list.state === 'finding' ? 'Found' : 'Waiting') : 'Reading')
  }
  const small = (lead) => (lead.result ? lead.result.report?.summary ?? lead.result.error : lead.steps.length ? stepText(lead.steps.at(-1)) : lead.why)
  const table = el('table', {},
    el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, 'Company'), el('th', { scope: 'col' }, 'Result'),
      list.criteria.map((c) => el('th', { scope: 'col', className: 'answers', title: c.question }, el('span', {}, c.question))), !list.example && el('th', { scope: 'col', className: 'wide' }, el('span', { className: 'sr' }, 'My leads')))),
    el('tbody', {}, shown.map((lead) => row(`${here}/${lead.host}`, lead.host === host, nameOf(list, lead), small(lead),
      el('td', { className: 'verdict' }, status(lead)),
      answersOf(list, lead).map((f) => el('td', { className: 'answers', title: f.quote }, lead.result?.report ? answer(f.answer) : '')),
      !list.example && el('td', { className: 'act wide' }, lead.result && (lead.stage ? stagePicker(list, lead, `Stage for ${nameOf(list, lead)}`)
        : el('button', { type: 'button', className: 'button', 'data-key': `save-${lead.host}`, 'aria-label': `Save ${nameOf(list, lead)} to my leads`, onclick: () => { setStage(list, lead, STAGES[0]); toast('Added to My leads') } }, 'Save')))))))

  return el('div', { className: 'page' },
    el('header', { className: 'head' }, el('div', {}, el('h1', {}, titleOf(list)), el('p', { className: 'sub', role: 'status' }, sub)), el('div', { className: 'row' }, actions)),
    busy && el('div', { className: `meter ${list.state === 'finding' ? 'looking' : ''}` }, el('i', { style: list.state === 'finding' ? '' : `width:${Math.max(4, (target / size) * 100)}%` })),
    list.state === 'finding' && el('p', { className: 'feed' }, last ? stepText(last) : 'Starting'),
    list.example && el('p', { className: 'notes' }, 'This is a real search the agent did earlier. Open a company to see its proof.'),
    list.error && el('p', { className: 'notes', role: 'alert' }, list.error),
    done.length > 0 && filters([['all', 'All', all.length], ['fit', 'Good fit', fits], ['needs review', 'Needs a check', of('needs review')], ['not a fit', 'Not a fit', of('not a fit')]], filter, (v) => { filter = v; draw() }),
    all.length ? table : !busy && el('div', { className: 'empty' }, el('h2', {}, list.queue.length ? 'Stopped before any company was finished' : 'No companies found'), el('p', {}, list.queue.length ? `Waiting to be checked: ${list.queue.map((l) => l.name || l.host).join(', ')}.` : 'Try a wider description, or fewer details in it.')),
    list.finder.length > 0 && !busy && el('details', { className: 'how', open: opened.has(list.id), ontoggle: (e) => opened[e.target.open ? 'add' : 'delete'](list.id) }, el('summary', {}, 'How it found these companies'), drawSteps(list.finder)))
}
const opened = new Set()

function drawLeads(id, host) {
  const all = savedLeads()
  const of = (s) => all.filter(({ lead }) => lead.stage === s).length
  if (stage !== 'all' && !of(stage)) stage = 'all'
  const shown = all.filter(({ lead }) => stage === 'all' || lead.stage === stage).sort((a, b) => STAGES.indexOf(a.lead.stage) - STAGES.indexOf(b.lead.stage))
  const exportAll = withIcon('export', button('Export CSV', () => download('my-leads', shown.map(({ list, lead }) => ({ list, lead: { ...lead, name: nameOf(list, lead) } })))))
  return el('div', { className: 'page' },
    el('header', { className: 'head' }, el('div', {}, el('h1', {}, 'My leads'), el('p', { className: 'sub' }, all.length ? 'The companies you saved, with your notes. Kept in this browser only.' : '')), all.length > 0 && exportAll),
    all.length > 0 && filters([['all', 'All', all.length], ...STAGES.map((s) => [s, s, of(s)])], stage, (v) => { stage = v; draw() }),
    all.length ? el('table', {},
      el('thead', {}, el('tr', {}, ['Company', 'Stage'].map((t) => el('th', { scope: 'col' }, t)), el('th', { scope: 'col', className: 'wide' }, 'Notes'), el('th', { scope: 'col', className: 'wide' }, 'From the search'))),
      el('tbody', {}, shown.map(({ list, lead }) => row(`#/leads/${list.id}/${lead.host}`, list.id === id && lead.host === host, nameOf(list, lead), lead.result.report?.summary,
        el('td', { className: 'verdict' }, stagePicker(list, lead, `Stage for ${nameOf(list, lead)}`)), el('td', { className: 'wide' }, lead.note ?? ''), el('td', { className: 'wide muted' }, titleOf(list))))))
      : el('div', { className: 'empty' }, el('h2', {}, 'No saved leads yet'), el('p', {}, 'Press Save next to a company in your results. Then you can track who you have contacted and keep notes here.'), el('a', { className: 'button main', href: '#/' }, 'New search')))
}

// ---- One company

function drawEmail(list, lead) {
  const section = el('section', {}, el('h3', {}, 'First email'))
  if (lead.writing) return section.append(el('p', { className: 'small' }, 'Writing and checking the email.')), section
  const offerBox = (label) => {
    const offer = el('textarea', { rows: 2, value: list.example ? '' : list.offer || remembered().offer || '', maxLength: server?.mode === 'local' ? 600 : 300, placeholder: 'We clean and verify sales contact lists' })
    const problem = el('p', { className: 'error', role: 'alert' })
    const go = button(label, async () => {
      if (offer.value.trim().length < 10) return void (problem.textContent = 'Say what you sell in a few more words.', offer.focus())
      go.disabled = true
      go.textContent = 'Writing, about 10 seconds'
      problem.textContent = ''
      try {
        const answer = await send('/api/email', { host: lead.host, company: nameOf(list, lead).slice(0, 80), criteria: list.criteria, report: lead.result.report, offer: offer.value.trim(), seal: lead.result.seal ?? '' })
        list.offer = offer.value.trim()
        remember({ offer: list.offer })
        addEmail(list, lead, await answer.json())
        keep(list)
        draw()
      } catch (error) {
        problem.textContent = error.message
        go.disabled = false
        go.textContent = label
      }
    })
    return el('div', {}, el('label', {}, 'What do you sell?', offer), go, problem)
  }
  const proven = answersOf(list, lead).some((f) => f.answer !== 'unknown')
  const canWrite = server && proven && !list.example
  if (lead.email) {
    const subject = el('input', { className: 'field', value: lead.email.subject, readOnly: !!list.example })
    const body = el('textarea', { className: 'body', value: lead.email.body, readOnly: !!list.example })
    subject.oninput = body.oninput = () => { Object.assign(lead.email, { subject: subject.value, body: body.value }); keep(list) }
    const copy = withIcon('copy', button('Copy email', () => navigator.clipboard.writeText(`${subject.value}\n\n${body.value}`).then(() => toast('Email copied'), () => toast('Could not copy. Select the text instead.'))))
    const open = withIcon('mail', el('a', { className: 'button', href: '#' }, 'Open in email app'))
    open.onclick = () => { open.href = `mailto:?subject=${encodeURIComponent(subject.value)}&body=${encodeURIComponent(body.value)}` }
    section.append(el('label', {}, 'Subject', subject), el('label', {}, 'Message', body), el('div', { className: 'row' }, copy, open),
      el('p', { className: 'small' }, list.example ? `Example draft for a made-up seller: "${list.offer}"` : 'It uses proven quotes only, but read it before you send it. Changes you make here are kept.'))
    if (canWrite) section.append(el('details', { className: 'small' }, el('summary', {}, 'Write a new draft'), offerBox('Replace this email')))
    return section
  }
  if (lead.noEmail) section.append(el('p', { className: 'small' }, `No draft passed the checks. ${lead.noEmail.join(' ')}`))
  if (!canWrite) return lead.noEmail ? section : ''
  section.append(offerBox(lead.noEmail ? 'Try again' : 'Write an email'))
  return section
}

function drawPanel(list, lead, back) {
  const { result } = lead
  const name = nameOf(list, lead)
  const note = el('textarea', { rows: 3, value: lead.note ?? '', maxLength: 4000, placeholder: 'Who to ask for, what they said, when to follow up' })
  note.oninput = () => { lead.note = note.value; keep(list) }
  const site = withIcon('open', el('a', { className: 'button quiet', href: `https://${lead.host}`, target: '_blank', rel: 'noopener' }, lead.host))
  return el('aside', { className: 'panel', 'aria-label': name },
    el('div', { className: 'topline' }, withIcon('close', el('a', { className: 'button quiet', href: back, 'data-key': 'close' }, 'Close')), site),
    el('div', { className: 'title' }, badge(name), el('div', {}, el('h2', { tabIndex: -1 }, name), result ? fitness(lead) : el('p', { className: 'muted' }, working(list) ? 'Still being read' : 'Not finished'))),
    result?.report && el('p', { className: 'summary' }, result.report.summary),
    result?.error && el('p', { className: 'error summary' }, result.error),
    result && !list.example && el('div', { className: 'row' }, lead.stage ? el('label', {}, 'Stage', stagePicker(list, lead)) : withIcon('save', button('Save to my leads', () => { setStage(list, lead, STAGES[0]); toast('Added to My leads') }, 'button main'))),
    result?.report && el('section', {}, answersOf(list, lead).map((f, i) => el('div', { className: 'finding' },
      el('h3', {}, el('span', {}, list.criteria[i].question), ' ', answer(f.answer)),
      f.answer === 'unknown' ? el('p', { className: 'small' }, 'The pages it read do not prove an answer.') : el('blockquote', {}, el('mark', {}, f.quote)),
      f.answer !== 'unknown' && /^https?:/.test(f.url) && el('a', { href: f.url, target: '_blank', rel: 'noopener' }, shortUrl(f.url))))),
    result && drawEmail(list, lead),
    lead.stage && el('section', {}, el('label', {}, 'Notes', note)),
    lead.steps.length > 0 && el('section', {}, el('details', { open: !result }, el('summary', {}, 'What the agent did'), drawSteps(lead.steps, lead.began))))
}

// ---- How it works

async function drawHow() {
  const page = $('how').content.cloneNode(true)
  const at = Object.fromEntries([...page.querySelectorAll('[data-id]')].map((n) => [n.dataset.id, n]))
  if (server?.mode === 'local') at.privacy.textContent = 'Your lists are saved in this browser and in the "runs" folder on this computer. To do the work, your search is sent to Anthropic\'s Claude and to web search.'
  $('main').replaceChildren(page)
  if (!saved) return
  const { real, made_up: madeUp, judge, match, note } = saved.scores
  const of = (text) => text.replace('/', ' of ')
  at.scores.append(...[
    ['20 real companies, all questions', of(real.correct)],
    ['The same, only questions with one right answer', of(real.correct_strict)],
    ['Wrong yes or no answers on real companies', real.false_claims],
    ['8 made-up websites, 4 runs each', of(madeUp.correct)],
    ['Evidence judge tested alone, 26 quotes 3 times', `${judge.correct} of ${judge.checks}`],
    ['Right company check tested alone, 14 homepages 3 times', `${match.correct} of ${match.checks}`],
  ].flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, String(v))]))
  at.note.textContent = note
  at.tested.hidden = false
}

// ---- Drawing the right page

let saved = null // the example and the test scores
let drawn = { place: 'nothing yet', panel: '' }
const place = () => { const [view = '', id = '', host = ''] = location.hash.replace(/^#\/?/, '').split('/').map(decodeURIComponent); return [view, id, host] }
const listWith = (id) => (id === 'example' ? example : lists.find((l) => l.id === id))

/** Called after every change. Pages with typing in them are only drawn again when they are opened. */
function draw() {
  const [view, id, host] = place()
  const moved = drawn.place !== location.hash
  drawSide()
  if (view === 'list' || view === 'leads') {
    const list = listWith(id)
    if (view === 'list' && !list) return void $('main').replaceChildren(el('div', { className: 'page' }, el('div', { className: 'empty' }, el('h2', {}, 'This search is not in this browser'), el('p', {}, 'It may have been deleted, or made on another device.'), el('a', { className: 'button main', href: '#/' }, 'New search'))))
    const lead = host && list?.leads.find((l) => l.host === host)
    let split = $('main').querySelector('.split')
    if (!split) $('main').replaceChildren(split = el('div', { className: 'split' }))
    const focused = document.activeElement?.getAttribute?.('data-key')
    const page = view === 'list' ? drawList(list, host) : drawLeads(id, host)
    const old = split.querySelector('.page')
    old ? old.replaceWith(page) : split.prepend(page)
    split.classList.toggle('open', !!lead)
    // The panel holds text boxes, so it is only redrawn when something in it has changed.
    const look = lead ? JSON.stringify([id, host, view, lead.stage, lead.steps.length, !!lead.result, lead.writing, lead.noEmail, lead.email && list.cost, working(list) && !lead.result]) : ''
    if (look !== drawn.panel) {
      const before = split.querySelector('.panel')
      const same = before && !moved
      const top = same ? before.scrollTop : 0
      before?.remove()
      if (lead) {
        const panel = drawPanel(list, lead, view === 'list' ? `#/list/${id}` : '#/leads')
        split.append(panel)
        panel.scrollTop = top
      }
      drawn.panel = look
    }
    if (focused) $('main').querySelector(`[data-key="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true })
    document.title = `${lead ? nameOf(list, lead) : view === 'leads' ? 'My leads' : titleOf(list)} | Saidso`
  } else if (moved) {
    drawn.panel = ''
    view === 'how' ? drawHow() : drawHome()
    document.title = 'Saidso: sales leads with proof'
  }
  drawn.place = location.hash
}

async function openDisk(id) {
  const answer = await fetch(`/api/lists/${id}`)
  if (!answer.ok) return void (location.hash = '#/')
  const events = await answer.json()
  const first = events[0]
  const made = new Date(id.replace(/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d).*/, '$1-$2-$3T$4:$5:$6')).getTime()
  const list = { ...newList({ search: first.search ?? '', offer: '', wanted: first.wanted ?? 10, criteria: [] }), made }
  events.forEach((e) => apply(list, e))
  if (working(list)) halt(list)
  lists = [list, ...lists].sort((a, b) => b.made - a.made)
  keep(list)
  location.replace(`#/list/${list.id}`)
}

function go() {
  const [view, id, host] = place()
  const before = drawn.place
  if (view === 'disk') return openDisk(id)
  if ($('side').classList.contains('on')) openMenu(false)
  const samePage = before.split('/').slice(0, view === 'leads' ? 2 : 3).join('/') === location.hash.split('/').slice(0, view === 'leads' ? 2 : 3).join('/')
  if (!samePage) filter = stage = 'all'
  draw()
  const stacked = matchMedia('(max-width: 1180px)').matches
  if (host && stacked) { lastTop = samePage && !before.includes(host) ? topBefore : 0; scrollTo(0, 0) }
  else if (samePage && stacked) scrollTo(0, lastTop)
  else if (!samePage) scrollTo(0, 0)
  if (host) $('main').querySelector('.panel h2')?.focus({ preventScroll: true })
  else if (samePage) $('main').querySelector(`[data-key="${CSS.escape(before)}"]`)?.focus({ preventScroll: true })
  else $('main').focus({ preventScroll: true })
}
let lastTop = 0
let topBefore = 0
addEventListener('scroll', () => { topBefore = scrollY }, { passive: true })

// ---- Start

const OLD = 'https://lead-research-agent-gules.vercel.app'
const NEW = 'https://saidso-leads.vercel.app'
/** The app has a new address. Browsers keep saved work per address, so the old one hands it over. */
function moveHouse() {
  if (location.origin === OLD) {
    const kept = Object.entries({ ...localStorage }).filter(([key]) => key.startsWith('list:') || key === 'settings')
    const packed = encodeURIComponent(JSON.stringify(kept))
    if (packed.length > 1_000_000) return false // too much for a link, so it stays usable here
    location.replace(`${NEW}/${kept.length ? `#/move/${packed}` : location.hash}`)
    return true
  }
  if (!location.hash.startsWith('#/move/')) return false
  try {
    // Only the old address may add to this browser. Anyone can write a link.
    if (document.referrer === `${OLD}/`) for (const [key, value] of JSON.parse(decodeURIComponent(location.hash.slice(7)))) {
      if ((key.startsWith('list:') || key === 'settings') && localStorage.getItem(key) === null) localStorage.setItem(key, value)
    }
  } catch { /* a damaged link must not stop the app */ }
  history.replaceState(null, '', '#/')
  return false
}

async function open() {
  try { if (moveHouse()) return } catch { /* storage is turned off */ }
  try { lists = loadAll() } catch { /* storage is turned off: the app still works until the page closes */ }
  const get = (path) => fetch(path).then((a) => (a.ok ? a.json() : null)).catch(() => null)
  const [setup, data] = await Promise.all([get('/api/setup'), get('data.json')])
  if (setup?.open) server = setup
  if (data) {
    saved = data
    example = Object.assign(newList({ search: '', offer: '', wanted: 10, criteria: [] }), { id: 'example', example: true })
    data.events.forEach((e) => { if (e.search) example.search = e.search; apply(example, e) })
  }
  if (server?.mode === 'local') disk = (await get('/api/lists')) ?? []
  $('menu').onclick = () => openMenu(!$('side').classList.contains('on'))
  $('shade').onclick = () => openMenu(false)
  addEventListener('hashchange', go)
  addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || $('ask').open) return
    if ($('side').classList.contains('on')) return openMenu(false)
    const close = document.querySelector('.panel [data-key=close]')
    if (close && !e.target.closest('textarea, input, select')) close.click()
  })
  addEventListener('beforeunload', (e) => { if (run) e.preventDefault() })
  place()[0] === 'disk' ? openDisk(place()[1]) : draw()
}
open()
