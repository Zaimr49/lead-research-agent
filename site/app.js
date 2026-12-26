// One page for the public site and for the app on your own computer. Both draw the same
// stream of events, whether it comes from a live run or from the saved example.
const $ = (id) => document.getElementById(id)
const el = (tag, props = {}, ...kids) => {
  const node = Object.assign(document.createElement(tag), props)
  node.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false))
  return node
}
const SPEED = 4
const VERDICT = { fit: 'Good fit', 'not a fit': 'Not a fit', 'needs review': 'Needs a person to check' }
const capital = (text) => text[0].toUpperCase() + text.slice(1)

let server = null // what this server allows, or null when it cannot run searches
let run = null
let selected = null
let picked = false // until someone picks a company, follow the best one
let stopper = null
let timers = []

const shortUrl = (url) => url.replace(/^https?:\/\/(www\.)?/, '').replace(/\/$/, '')
const stepText = (s) => ({
  searched: () => `Searched the web: ${s.query}`,
  found: () => `Found ${s.name} (${s.host}). ${s.why}`,
  skipped: () => `Skipped ${s.name}. ${s.reason}.`.replace('..', '.'),
  read_page: () => (s.error ? `Tried ${shortUrl(s.url)}. ${s.error}` : `Read ${shortUrl(s.url)}`),
  sent_back: () => 'Sent back: it answered "unknown" with pages still unread',
  rejected: () => 'Answers rejected',
  accepted: () => 'Answers accepted',
  downgraded: () => 'Unproven answers changed to "unknown"',
})[s.event]()

const FINDING = ['searched', 'found', 'skipped']
function apply(event) {
  if (event.event === 'finding') {
    run = { ...event, state: 'finding', criteria: [], leads: [], finder: [] }
    selected = null
    picked = false
  } else if (FINDING.includes(event.event)) {
    run.finder.push(event)
    if (event.event === 'found') run.leads.push({ host: event.host, name: event.name, id: run.leads.length, state: 'waiting', steps: [] })
  } else if (event.event === 'failed') {
    run.error = event.error
  } else if (event.event === 'list') {
    const finding = run?.state === 'finding' ? run : null
    run = { ...event, finder: finding?.finder, search: finding?.search, state: 'running', leads: event.leads.map((l, id) => ({ ...l, id, state: 'waiting', steps: [] })) }
    selected = 0
    picked = false
  } else if (event.event === 'done') {
    run.state = 'done'
  } else {
    const lead = run.leads[event.lead]
    if (event.event === 'start') Object.assign(lead, { state: 'running', began: event.t })
    else if (event.event === 'result') Object.assign(lead, { state: 'done', result: event })
    else if (event.event === 'writing') lead.writing = true
    else if (event.event === 'email') Object.assign(lead, { writing: false, email: event })
    else lead.steps.push(event)
  }
  run.seconds = event.t
}

const compare = (a, b) => a.reduce((found, value, i) => found || value - b[i], 0)
function ranked() {
  const group = { done: 0, running: 1, waiting: 2 }
  return [...run.leads].sort((a, b) => group[a.state] - group[b.state] || (a.result && b.result ? compare(a.result.rank, b.result.rank) : 0) || a.id - b.id)
}
const answersOf = (lead) => (lead.result?.report ? run.criteria.map((c) => lead.result.report.findings.find((f) => f.criterion === c.id)) : [])

function note(lead) {
  if (lead.state === 'waiting') return run.state === 'finding' ? 'Found' : 'Waiting'
  if (lead.state === 'running') return run.state === 'stopped' ? 'Stopped' : lead.steps.length ? stepText(lead.steps.at(-1)) : 'Opening the website'
  if (lead.writing) return 'Writing the email'
  const yes = answersOf(lead).filter((f) => f.answer === 'yes').length
  return `${VERDICT[lead.result.verdict]}, ${yes} of ${run.criteria.length} yes`
}

function drawFinding(criterion, finding) {
  const unknown = finding.answer === 'unknown'
  return el('div', { className: 'finding' },
    el('h3', {}, criterion.question + ' ', el('span', { className: `answer ${finding.answer}` }, capital(finding.answer))),
    unknown ? el('p', { className: 'muted' }, 'The pages it read do not prove an answer.') : el('blockquote', {}, el('mark', {}, finding.quote)),
    /^https?:/.test(finding.url) && !unknown && el('p', { className: 'muted' }, el('a', { href: finding.url, target: '_blank', rel: 'noopener' }, shortUrl(finding.url))))
}

function drawEmail(lead) {
  if (lead.writing) return el('section', { className: 'email' }, el('h3', {}, 'First email'), el('p', { className: 'muted' }, 'Writing and checking the email.'))
  const email = lead.email?.email
  if (email) {
    const copy = el('button', { type: 'button', className: 'button' }, 'Copy email')
    copy.onclick = () => navigator.clipboard.writeText(`${email.subject}\n\n${email.body}`).then(() => { copy.textContent = 'Copied' }, () => { copy.textContent = 'Could not copy' })
    return el('section', { className: 'email' }, el('h3', {}, 'First email'),
      el('div', { className: 'paper' }, el('p', { className: 'subject' }, email.subject), el('p', {}, email.body)),
      copy, el('p', { className: 'muted', style: 'margin-top:8px' }, !run.example ? 'Uses proven quotes only. Nothing has been sent.' : `Example draft for a made-up seller: "${run.offer}" Nothing was sent.`))
  }
  if (lead.email) return el('section', { className: 'email' }, el('h3', {}, 'No email'), el('p', { className: 'muted' }, 'No draft passed the checks:'), ...lead.email.problems.map((p) => el('p', { className: 'muted' }, p)))
  const proven = answersOf(lead).some((f) => f.answer !== 'unknown')
  const offer = $('offer').value.trim()
  if (server?.mode !== 'local' || run.past || !proven || run.state === 'running' || offer.length < 10) return null
  const draft = el('button', { type: 'button', className: 'button' }, 'Draft an email')
  const problem = el('p', { className: 'error' })
  draft.onclick = async () => {
    draft.disabled = true
    draft.textContent = 'Writing the email'
    try {
      const answer = await send('/api/email', { trace: lead.result.trace, company: lead.name || lead.host, offer })
      lead.email = await answer.json()
      draw()
    } catch (error) {
      problem.textContent = error.message
      draft.disabled = false
      draft.textContent = 'Draft an email'
    }
  }
  return el('section', { className: 'email' }, draft, problem)
}

const drawSteps = (steps, start) => el('ol', {}, steps.map((s) => el('li', {}, el('time', {}, `${(s.t - start).toFixed(1)} s`),
  el('div', {}, stepText(s), s.problems && el('ul', {}, s.problems.map((p) => el('li', {}, p.replace(/^q(\d+):/, 'Question $1:'))))))))

function drawFinder() {
  return [
    el('h2', {}, run.error ? 'No companies found' : run.state === 'finding' ? 'Looking for companies' : 'The search was stopped'),
    run.error && el('p', { className: 'error' }, run.error),
    el('section', { className: 'steps' }, drawSteps(run.finder ?? [], 0)),
  ].filter(Boolean)
}

function drawLead(lead) {
  const { result } = lead
  const start = lead.began ?? 0
  const title = result ? `${lead.host}: ${VERDICT[result.verdict].toLowerCase()}` : lead.state === 'waiting' ? `${lead.host} is waiting` : run.state === 'stopped' ? `${lead.host} was stopped` : `Reading ${lead.host}`
  return [
    el('h2', {}, title),
    result?.report && el('p', { className: 'summary' }, result.report.summary),
    result?.error && el('p', { className: 'error' }, result.error),
    ...answersOf(lead).map((finding, i) => drawFinding(run.criteria[i], finding)),
    result && drawEmail(lead),
    lead.state !== 'waiting' && el('section', { className: 'steps' }, el('h3', {}, 'What the agent did'),
      drawSteps(lead.steps, start),
      result && el('p', { className: 'muted' }, `Model: ${run.model}. Model cost: $${(result.cost + (lead.email?.cost ?? 0)).toFixed(4)}.`)),
  ].filter(Boolean)
}

function draw() {
  const leads = ranked()
  const looking = !run.criteria.length
  if (!picked && !looking) selected = (leads.find((l) => l.state === 'done') ?? leads.find((l) => l.state === 'running') ?? leads[0]).id
  const done = run.leads.filter((l) => l.state === 'done').length
  const cost = run.leads.reduce((sum, l) => sum + (l.result?.cost ?? 0) + (l.email?.cost ?? 0), run.find_cost ?? 0)
  $('results').hidden = false
  $('heading').textContent = run.example ? `Example: ${run.search}` : run.search || 'Your list'
  $('progress').textContent = looking ? (run.error ? 'Nothing to research' : `Looking for companies. ${run.leads.length} of ${run.wanted} found so far`) : run.state === 'done'
    ? `${done} ${done === 1 ? 'company' : 'companies'} in ${Math.round(run.seconds)} seconds${server?.mode === 'local' ? `, $${cost.toFixed(2)} of model use` : ''}`
    : run.state === 'stopped' ? `Stopped after ${done} of ${run.leads.length}` : `Reading their websites. ${done} of ${run.leads.length} done`
  $('stop').hidden = !(!run.example && ['running', 'finding'].includes(run.state))
  $('replay').hidden = !run.example
  $('replay').textContent = ['running', 'finding'].includes(run.state) ? 'Skip to the end' : 'Watch it work'
  $('download').disabled = !done
  const focused = document.activeElement?.dataset?.lead
  $('leads').replaceChildren(...leads.map((lead, i) => {
    const button = el('button', { type: 'button' }, el('span', { className: 'place' }, lead.state === 'done' ? `${i + 1}` : ''), el('strong', {}, lead.host), el('small', {}, note(lead)))
    button.dataset.lead = lead.id
    button.setAttribute('aria-pressed', lead.id === selected)
    button.disabled = looking
    button.onclick = () => {
      selected = lead.id
      picked = true
      draw()
      if (matchMedia('(max-width: 820px)').matches) $('lead').scrollIntoView()
    }
    return button
  }))
  if (focused !== undefined) $('leads').querySelector(`[data-lead="${focused}"]`)?.focus({ preventScroll: true })
  const open = $('lead').querySelector('details')?.open
  $('lead').replaceChildren(...(looking ? drawFinder() : drawLead(run.leads[selected])))
  if (!looking && run.finder) $('lead').append(el('details', { className: 'steps', open: !!open }, el('summary', {}, 'How it found these companies'), el('p', { className: 'muted' }, run.search), drawSteps(run.finder, 0)))
}

function download() {
  // A leading =, +, - or @ would run as a formula in a spreadsheet, and quotes come from strangers.
  const cell = (value) => `"${String(value).replace(/^[=+\-@\t\r]/, "'$&").replaceAll('"', '""')}"`
  const rows = [['Rank', 'Website', 'Company', 'Result', ...run.criteria.flatMap((c) => [c.question, 'Quote', 'Page']), 'Email subject', 'Email']]
  ranked().filter((l) => l.result).forEach((lead, i) => rows.push([i + 1, lead.host, lead.name, VERDICT[lead.result.verdict],
    ...run.criteria.flatMap((_, n) => { const f = answersOf(lead)[n]; return [f?.answer ?? 'unknown', f?.quote ?? '', f?.url ?? ''] }),
    lead.email?.email?.subject ?? '', lead.email?.email?.body ?? '']))
  const link = el('a', { download: 'ranked-leads.csv', href: URL.createObjectURL(new Blob(['\ufeff' + rows.map((r) => r.map(cell).join(',')).join('\r\n')], { type: 'text/csv' })) })
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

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

function addQuestion(question = '', must = false) {
  const text = el('textarea', { rows: 1, value: question, maxLength: 300, placeholder: 'A yes or no question, such as: Do they hire remotely?' })
  text.setAttribute('aria-label', 'Question')
  text.onkeydown = (e) => { if (e.key === 'Enter') e.preventDefault() }
  const box = el('input', { type: 'checkbox', checked: must })
  const remove = el('button', { type: 'button', title: 'Remove this question' }, '×')
  remove.setAttribute('aria-label', 'Remove this question')
  const row = el('div', { className: 'question' }, text, el('label', {}, box, 'Must be yes'), remove)
  remove.onclick = () => { row.remove(); limitQuestions() }
  $('questions').append(row)
  limitQuestions()
  return text
}
const askedQuestions = () => [...$('questions').children].map((row) => ({ question: row.querySelector('textarea').value.trim(), must: row.querySelector('[type=checkbox]').checked })).filter((q) => q.question)
const sayChecks = () => { $('checks').textContent = `Now: ${askedQuestions().map((q) => q.question.split('?')[0] + '?').join(' ')}` }
function limitQuestions() {
  const rows = $('questions').children
  $('add').disabled = rows.length >= (server?.max_questions ?? 4)
  for (const row of rows) row.querySelector('button').disabled = rows.length === 1
  sayChecks()
}

async function start(event) {
  event.preventDefault()
  $('problem').textContent = ''
  const questions = askedQuestions()
  const search = finding() ? $('search').value.trim() : ''
  if (finding() && search.length < 10) return void ($('problem').textContent = 'Describe the companies you want in a few more words.')
  if (finding() && !$('wanted').checkValidity()) return void ($('problem').textContent = `Choose between 1 and ${server.max_leads} companies.`)
  if (!finding() && !$('companies').value.trim()) return void ($('problem').textContent = 'Add at least one company website.')
  if (!questions.length) return void ($('problem').textContent = 'Add at least one question.')
  if (questions.some((q) => q.question.length < 8)) return void ($('problem').textContent = 'Write each question as a full yes or no question.')
  timers.forEach(clearTimeout)
  $('start').disabled = $('again').disabled = true
  $('start').textContent = 'Working'
  $('promise').textContent = 'Keep this page open while it works.'
  stopper = new AbortController()
  let finished = false
  try {
    const answer = await send('/api/research', { companies: search ? '' : $('companies').value, search, wanted: Number($('wanted').value), questions, offer: $('offer').value.trim() }, stopper.signal)
    const reader = answer.body.pipeThrough(new TextDecoderStream()).getReader()
    let rest = ''
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      const lines = (rest + value).split('\n')
      rest = lines.pop()
      for (const line of lines) {
        const item = JSON.parse(line)
        apply(item)
        if (item.event === 'finding' || (item.event === 'list' && !search)) { draw(); $('results').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }) }
        if (item.event === 'done') finished = true
      }
      draw()
    }
    if (!finished) throw new Error('The connection was lost before the list was finished.')
  } catch (error) {
    if (error.name !== 'AbortError') $('problem').textContent = error.message
    if (['running', 'finding'].includes(run?.state)) { run.state = 'stopped'; run.leads.forEach((l) => { l.writing = false }); draw() }
  } finally {
    $('start').disabled = $('again').disabled = false
    chooseSource()
    if (server.mode === 'local') pastLists()
  }
}

const finding = () => document.querySelector('[name=source]:checked').value === 'find'
function chooseSource() {
  $('describe').hidden = $('ideas').hidden = $('many').hidden = !finding()
  $('drop').hidden = finding()
  if ($('start').disabled) return
  $('start').textContent = $('again').textContent = finding() ? 'Find companies' : 'Check my list'
  $('promise').textContent = server.mode === 'local' ? '' : `Free, no account. ${finding() ? '' : `Up to ${server.max_leads} companies. `}Usually takes about a minute.`
}

async function pastLists() {
  const lists = await (await fetch('/api/lists')).json()
  $('past').hidden = !lists.length
  const when = (id) => `${id.slice(6, 8)}/${id.slice(4, 6)} at ${id.slice(9, 11)}:${id.slice(11, 13)}`
  $('lists').replaceChildren(el('option', { value: '' }, 'Choose one'), ...lists.map((l) => el('option', { value: l.id }, `${when(l.id)}: ${l.title.slice(0, 70)}`)))
}
async function openList() {
  if (!$('lists').value) return
  if ($('start').disabled) return void ($('problem').textContent = 'Stop the current run before opening a past list.')
  const events = await (await fetch(`/api/lists/${$('lists').value}`)).json()
  events.forEach(apply)
  run.past = true
  if (run.state !== 'done') run.state = 'stopped'
  draw()
}

let checking = 0
async function countCompanies() {
  const mine = ++checking
  const companies = $('companies').value
  if (!companies.trim() || server.mode !== 'local') return void ($('found').textContent = '')
  try {
    const { count, skipped } = await (await send('/api/check', { companies })).json()
    if (mine === checking) $('found').textContent = `${count} ${count === 1 ? 'company' : 'companies'} found${skipped ? `, ${skipped} ${skipped === 1 ? 'row' : 'rows'} without a website` : ''}`
  } catch (error) {
    if (mine === checking) $('found').textContent = error.message
  }
}
async function useFile(file) {
  if (!file) return
  if (file.size > 2_000_000) return void ($('found').textContent = 'That file is too large. The limit is 2 MB.')
  $('companies').value = await file.text()
  countCompanies()
}

function closed() {
  $('form').hidden = true
  $('closed').hidden = false
}

async function open() {
  const answer = await fetch('/api/setup')
  if (!answer.ok) throw new Error()
  const setup = await answer.json()
  if (!setup.open) return closed()
  server = setup
  setup.criteria.forEach((c) => addQuestion(c.question, c.must))
  const local = setup.mode === 'local'
  $('wanted').max = setup.max_leads
  $('wanted').value = Math.min(10, setup.max_leads)
  if (local) $('search').maxLength = $('offer').maxLength = 600
  $('links').hidden = $('footer').hidden = local
  $('start').disabled = $('again').disabled = false
  $('form').onsubmit = start
  $('search').onkeydown = (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); $('form').requestSubmit() } }
  document.querySelectorAll('[name=source]').forEach((r) => { r.onchange = chooseSource })
  document.querySelectorAll('#ideas button').forEach((b) => { b.onclick = () => { $('search').value = b.textContent; $('search').focus() } })
  chooseSource()
  $('questions').addEventListener('input', sayChecks)
  $('add').onclick = () => addQuestion().focus()
  $('stop').onclick = () => stopper.abort()
  $('choose').onclick = () => $('file').click()
  $('file').onchange = () => { useFile($('file').files[0]); $('file').value = '' }
  let wait
  $('companies').oninput = () => { clearTimeout(wait); wait = setTimeout(countCompanies, 300) }
  const drop = $('drop')
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over') }
  drop.ondragleave = () => drop.classList.remove('over')
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); useFile(e.dataTransfer.files[0]) }
  if (local) {
    $('lists').onchange = openList
    await pastLists()
  }
}

async function example() {
  const answer = await fetch('data.json')
  if (!answer.ok) throw new Error()
  const data = await answer.json()
  const show = (event) => { apply(event); run.example = true }
  const finish = () => { timers.forEach(clearTimeout); timers = []; data.events.forEach(show); draw() }
  $('replay').onclick = () => {
    if (['running', 'finding'].includes(run.state)) return finish()
    timers = data.events.map((e) => setTimeout(() => { show(e); draw() }, (e.t * 1000) / SPEED))
  }
  if (!run) finish() // a visitor may already have started their own search
  const { real, made_up: madeUp, judge, match } = data.scores
  const of = (text) => text.replace('/', ' of ')
  const rows = [
    ['20 real companies, all questions', of(real.correct)],
    ['The same, only questions with one right answer', of(real.correct_strict)],
    ['Wrong yes or no answers on real companies', real.false_claims],
    ['8 made-up websites, 4 runs each', of(madeUp.correct)],
    ['Evidence judge tested alone, 26 quotes 3 times', `${judge.correct} of ${judge.checks}`],
    ['Right company check tested alone, 14 homepages 3 times', `${match.correct} of ${match.checks}`],
    ['Average time and model cost, real companies', `${real.average_seconds} s, $${real.average_cost_usd}`],
  ]
  $('scores').append(...rows.flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, String(v))]))
  $('scorenote').textContent = data.scores.note
  $('tested').hidden = false
}

$('download').onclick = download
const here = ['localhost', '127.0.0.1'].includes(location.hostname)
open().catch(() => {
  if (here && !server) return void ($('broken').textContent = 'The app could not start. Check Terminal, then refresh.')
  closed()
}).then(() => server?.mode !== 'local' && example().catch(() => { $('broken').textContent = 'The example could not be loaded. Please refresh the page.' }))
