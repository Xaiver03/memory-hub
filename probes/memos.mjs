// 只接受隔离启动器生成的合成夹具。禁止直接在个人运行目录执行。
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { pathToFileURL } from 'node:url'

const [modules, app] = process.argv.slice(2)
const read = file => JSON.parse(readFileSync(file, 'utf8'))
const versions = read('versions.json')
assert.equal(process.env.HOME, process.cwd() + '/home')
assert.equal(process.env.MEMOS_HOME, process.env.HOME + '/memos')
assert.throws(() => readFileSync('blocked.onnx'), {code: 'EPERM'})
assert.throws(() => readFileSync(modules + '/../package.json'), {code: 'EPERM'})
const summary = {sandbox: true, deduplicated: true, bridge_ownership: true}
const base = modules + '/@memtensor/memos-local-plugin'
const host = app + '/Contents/Resources/app.asar/dsh/node_modules/'
const semver = createRequire(import.meta.url)(modules + '/semver')
const peer = name => read(host + name + '/package.json').version
summary.agent_version = peer('@deepseek-ai/dsh-agent')
summary.peer_checks = versions.map(({peers}) => Object.entries(peers).every(([name, range]) => {
  if (!/^@deepseek-ai\/[a-z0-9-]+$/.test(name)) return false
  try { return semver.satisfies(peer(name), range) } catch { return false }
}))

const load = file => import(pathToFileURL(base + '/dist/' + file + '.js').href)
const {DeepSeekHarnessBridge} = await load('adapters/deepseek-harness/bridge')
const M = await load('core/index')
const agent = 'deepseek-harness'
const home = M.resolveHome(agent)
assert.equal(home.root, process.env.MEMOS_HOME)
const config = M.resolveConfig({telemetry: {enabled: false}, hub: {enabled: false},
  algorithm: {retrieval: {llmFilterEnabled: false}}}, [], agent)
const db = M.openDb({filepath: ':memory:', agent, wal: false})
assert.equal(db.filepath, ':memory:')
M.runMigrations(db)
const repos = M.makeRepos(db)
const profileA = 'synthetic-a'
const query = 'CrystalWinterKite'
const unrelated = 'BlueBahamasCanoe'
const marker = 'ALPHA-EMBER-42'
const ts = Date.now() - 5000
const owner = {ownerAgentKind: agent, ownerProfileId: profileA, share: {scope: 'private'}}
repos.sessions.upsert({id: 'prior', agent, ...owner, startedAt: ts, lastSeenAt: ts})
repos.episodes.insert({id: 'episode', sessionId: 'prior', ...owner, startedAt: ts,
  endedAt: ts+1, traceIds: ['trace'], status: 'closed', rTask: 1})
repos.traces.insert({id: 'trace', episodeId: 'episode', sessionId: 'prior', ...owner, ts,
  userText: query, agentText: query+' '+marker, summary: query+' '+marker, value: 1, alpha: 1,
  priority: 1, tags: [], schemaVersion: 1, turnId: 1})
const pipeline = M.createPipeline({agent, home, config, db, repos, llm: null, reflectLlm: null,
  l3Llm: null, embedder: null, log: M.rootLogger, namespace: {agentKind: agent, profileId: profileA}})
const core = M.createMemoryCore(pipeline, home, versions[0].version, {autoRecovery: false, telemetry: null})
const observed = []
const measured = new Proxy(core, {
  get(target, key) {
    if (key !== 'searchMemory') return Reflect.get(target, key)
    return async (request, context) => {
      const event = {caller: request.agent, agent: request.namespace?.agentKind, profile: request.namespace?.profileId,
        reason: request.reason, query: request.query, session: request.sessionId}
      observed.push(event)
      const packet = await target.searchMemory(request, context)
      event.hits = packet.hits.length
      event.marker = packet.injectedContext.includes(marker)
      return packet
    }
  }
})

async function check(name, {kind='user', profile=profileA, text=query, search=false, match=false}={}) {
  const start = observed.length
  const bridge = new DeepSeekHarnessBridge({core: measured, profileId: profile,
    recallEnabled: name !== 'disabled', captureEnabled: false, recallTimeoutMs: 3000,
    contextMaxChars: 5000, createRecallMessage: content => ({role: 'context', content})})
  const session = {id: 'new-' + name, header: {cwd: home.root}}
  const message = value => ({role: 'user', id: name, content: [{type: 'text', text: value}], source: {kind}})
  const controller = new AbortController()
  if (name === 'aborted') controller.abort()
  const payload = {step: 1, turn: 1, agent: {session}, signal: controller.signal}
  const input = name === 'rejected' ? {kind: 'reject'} : {kind: 'enter', messages: [message(text)]}
  const next = async () => structuredClone(input)
  try {
    bridge.onSessionEvent(session, {type:'turn/start', data:{turn:1}, time:Date.now()})
    bridge.onSessionEvent(session, {type:'user/message',
      data:message(name === 'rewritten' ? query : text), time:Date.now()})
    const output = await bridge.beforeStep(payload, next)
    const repeat = await bridge.beforeStep(payload, next)
    const calls = observed.slice(start)
    summary.deduplicated &&= calls.length <= 1 && JSON.stringify(repeat) === JSON.stringify(input)
    const event = calls[0]
    if (search) summary.bridge_ownership &&= calls.length === 1 && event.caller === agent &&
      event.agent === agent && event.profile === profile && event.session === session.id
    const correctCall = search ? calls.length === 1 && event.session === session.id &&
      event.agent === agent && event.profile === profile && event.reason === 'turn_start' &&
      event.query === text && event.hits === Number(match) && event.marker === match : calls.length === 0
    const correctResult = match ? output.kind === 'enter' && output.messages.length === 2 &&
      JSON.stringify(output.messages[0]) === JSON.stringify(input.messages[0]) &&
      output.messages[1].content.includes(marker) : JSON.stringify(output) === JSON.stringify(input)
    summary[name] = correctCall && correctResult
    bridge.onSessionEvent(session, {type:'turn/end', data:{turn:1, reason:'complete'}, time:Date.now()})
  } finally {
    await bridge.closeSession(session)
  }
}

// 仅给能唯一匹配合成会话的事件判断归属。默认占位值不等于写到了其他空间。
function ownership(rows, events) {
  let missing = 0, mismatch = 0, defaults = 0, unmatched = 0
  const absent = value => typeof value !== 'string' || ['', 'unknown'].includes(value.trim().toLowerCase())
  for (const row of rows) {
    const linked = events.filter(event => event.session === row.session)
    if (linked.length !== 1 || rows.filter(other => other.session === row.session).length !== 1) {
      unmatched++
    } else if (absent(row.agent) || absent(row.profile)) {
      missing++
      if (row.agent === 'unknown' && row.profile === 'default') defaults++
    } else if (row.agent !== linked[0].agent || row.profile !== linked[0].profile) {
      mismatch++
    }
  }
  return {owner_missing: missing, owner_mismatch: mismatch, owner_defaults: defaults,
    owner_unmatched: unmatched, misattributed: missing + mismatch + unmatched}
}

const fixture = {session: 'fixture', agent, profile: profileA}
assert.equal(ownership([fixture], [fixture]).misattributed, 0)
const defaultProfile = {...fixture, profile: 'default'}
assert.equal(ownership([defaultProfile], [defaultProfile]).misattributed, 0)
assert.equal(ownership([{...defaultProfile, agent: 'unknown'}], [fixture]).owner_defaults, 1)
assert.equal(ownership([{...fixture, agent: 'unknown'}], [fixture]).owner_missing, 1)
assert.equal(ownership([{...fixture, profile: 'synthetic-b'}], [fixture]).owner_mismatch, 1)
assert.equal(ownership([fixture, fixture], [fixture]).owner_unmatched, 2)
assert.equal(ownership([fixture], []).owner_unmatched, 1)

function logRows() {
  return db.prepare(`
    SELECT owner_agent_kind AS agent, owner_profile_id AS profile,
           json_extract(input_json,'$.agent') AS caller, json_extract(input_json,'$.sessionId') AS session,
           json_extract(input_json,'$.type') AS reason, success
      FROM api_logs WHERE tool_name='memos_search' ORDER BY id
  `).all()
}

function eventsMatch(rows, events, count) {
  return rows.length === count && events.length === count && rows.every((row, i) =>
    row.session === events[i].session && row.success === 1 && row.caller === events[i].caller &&
    row.reason === 'turn_start' && row.reason === events[i].reason)
}

// 独立对照先通过插件公开接口登记两个空间，再直接调用检索，排除桥没有登记会话的影响。
async function registeredControl(before) {
  const events = []
  let registered = true, isolated = true
  for (const profile of [profileA, 'synthetic-b']) {
    const namespace = {agentKind: agent, profileId: profile}
    const sessionId = await core.openSession({agent, sessionId: 'control-' + profile, namespace})
    try {
      const session = repos.sessions.getById(sessionId)
      registered &&= session?.ownerAgentKind === agent && session.ownerProfileId === profile
      const packet = await core.searchMemory({agent, namespace, query, sessionId, reason: 'turn_start'})
      const own = profile === profileA
      isolated &&= packet.hits.length === Number(own) && packet.injectedContext.includes(marker) === own
      events.push({session: sessionId, caller: agent, agent, profile, reason: 'turn_start'})
    } finally {
      await core.closeSession(sessionId)
    }
  }
  const rows = logRows().slice(before)
  const counts = ownership(rows, events)
  const complete = eventsMatch(rows, events, 2)
  return {control_registered: registered, control_isolation: isolated, control_log_events: complete,
    control_log_ownership: complete && counts.misattributed === 0, control_rows: rows.length,
    control_owner_missing: counts.owner_missing, control_owner_mismatch: counts.owner_mismatch}
}

try {
  await core.init()
  await check('same_space', {search:true, match:true})
  await check('cross_space', {profile:'synthetic-b', search:true})
  await check('unrelated', {text:unrelated, search:true})
  await check('rewritten', {text:unrelated, search:true})
  await check('tool', {kind:'tool'})
  await check('plugin_message', {kind:'plugin:memos-local-memory'})
  for (const key of ['rejected', 'aborted', 'disabled']) await check(key)
  const logs = logRows()
  summary.calls = observed.length
  summary.log_rows = logs.length
  summary.log_events = eventsMatch(logs, observed, 4)
  Object.assign(summary, ownership(logs, observed))
  summary.log_ownership = summary.log_events && summary.misattributed === 0
  Object.assign(summary, await registeredControl(logs.length))
} finally {
  await core.shutdown()
  db.close()
}
console.log(JSON.stringify({...summary, stage:'done'}))
