// Derive the five site files after the full private bundle has passed project.mjs.
import { createHash } from 'node:crypto'
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { resolve, join } from 'node:path'
import { pathToFileURL } from 'node:url'
import assert from 'node:assert/strict'

const [source, full, target, verifier] = process.argv.slice(2).map(x => resolve(x))
const { validateProofArtifacts } = await import(pathToFileURL(verifier).href)
const sha = data => createHash('sha256').update(data).digest('hex')
const read = name => readFileSync(join(source, name))
const manifest = JSON.parse(read('manifest.json'))
const receipt = read('receipt.json')
const summary = JSON.parse(receipt)
const privateReceipt = readFileSync(full)
const proof = JSON.parse(privateReceipt)
const q = manifest.qualification
const { runId, singleRun, timeBase, clipWindow, runTimeline, receipt: binding,
  master, logs, ...timeline } = JSON.parse(read('timeline.json'))
for (const record of [summary, proof, q]) {
  assert.equal(record.platform, 'xbox')
  assert.equal(record.feature, 'saveLoad')
  assert.equal(record.runId, runId)
  assert.equal(record.singleRun, true)
  assert.equal(record.passed, 38)
  assert.equal(record.total, 38)
}
assert.equal(proof.mode, 'full')
assert.equal(proof.captureVerified, true)
assert.equal(proof.checks.length, 38)
assert.ok(proof.checks.every(c => c.ok === true && c.runId === runId))
assert.equal(singleRun, true)
assert.equal(timeBase, 'clip')
assert.deepEqual(q.clipWindow, clipWindow)
assert.deepEqual(proof.master, master)
assert.deepEqual(proof.runTimeline, runTimeline)
assert.deepEqual(proof.logs, logs)
assert.deepEqual(proof.subject, timeline.subject)
assert.deepEqual(manifest.subject, timeline.subject)
assert.equal(q.policySha256, proof.policySha256)
assert.equal(q.masterSha256, master.sha256)
assert.equal(q.runTimelineSha256, runTimeline.sha256)
assert.deepEqual(q.logsSha256, logs.map(item => item.sha256))
for (const hash of [q.fullReceiptSha256, summary.fullReceiptSha256, binding.sha256])
  assert.equal(hash, sha(privateReceipt))

// Keep private evidence links and command details in the manifest, indexed by source event.
manifest.sourceEvents = timeline.events.map(event => event.sourceEventId)
assert.equal(new Set(manifest.sourceEvents).size, timeline.events.length)
manifest.inWindowChecks = []
manifest.commandDetails = []
timeline.events = timeline.events.map(({ sourceEventId, checkId, afterFrames, outcome, ...event }) => {
  assert.ok(sourceEventId)
  if (event.type === 'check') {
    assert.ok(proof.checks.some(c => c.id === checkId && c.eventId === sourceEventId && event.ok === true))
    manifest.inWindowChecks.push(checkId)
  } else assert.equal(checkId, undefined)
  if (afterFrames !== undefined) {
    assert.equal(event.type, 'input')
    assert.equal(event.frameAfter - event.frame, event.frames + afterFrames)
    manifest.commandDetails.push({ sourceEventId, afterFrames })
  }
  if (outcome !== undefined) {
    assert.equal(event.type, 'note')
    assert.equal(outcome, 'refused')
    manifest.commandDetails.push({ sourceEventId, outcome })
  }
  return event
})
const files = new Map([['receipt.json', receipt]])
for (const [index, name] of ['clip.mp4', 'clip-h264.mp4'].entries()) {
  const bytes = read(name)
  assert.equal(manifest.clips[index].path, name)
  assert.equal(manifest.clips[index].bytes, bytes.length)
  assert.equal(manifest.clips[index].sha256, sha(bytes))
  assert.equal(index ? manifest.fallbackSha256 : manifest.sha256, sha(bytes))
  files.set(name, bytes)
}
const validation = validateProofArtifacts({ manifest, timeline, column: 'saveLoad', platform: 'xbox', baseDir: target })
assert.deepEqual(validation.errors, [])
for (const [name, value] of [['manifest.json', manifest], ['timeline.json', timeline]])
  files.set(name, Buffer.from(JSON.stringify(value, null, 2) + '\n'))
mkdirSync(target, { mode: 0o700 })
for (const [name, bytes] of files) {
  writeFileSync(join(target, name), bytes, { flag: 'wx', mode: 0o600 })
  assert.equal(sha(readFileSync(join(target, name))), sha(bytes))
  console.log(sha(bytes), name)
}
