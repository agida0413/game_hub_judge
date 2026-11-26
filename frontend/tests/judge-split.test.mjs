// 최후의 변론 분리 (2026-11-26) — games/judge 는 자기 폴더 · platform/ 만 가져온다. 공용(api · storage · sound · 계정 화면 …)은
//   platform/<같은 길> 다시 내보내기(공용 약속)를 거친다. 진짜 사건 API 없이 화면 코드 수준에서 연결이 그대로인지 본다
import assert from 'node:assert/strict'
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { join, dirname, resolve, relative, sep } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const J = join(SRC, 'games', 'judge')
const walk = (d, o = []) => { for (const n of readdirSync(d)) { const p = join(d, n); if (statSync(p).isDirectory()) walk(p, o); else if (/\.(jsx?|mjs|css)$/.test(n)) o.push(p) } return o }
const IMPORT = /(?:import|export)\s[^'"`;]*?from\s*['"]([^'"]+)['"]|(?:^|\n)\s*import\s*['"]([^'"]+)['"]|import\(\s*['"]([^'"]+)['"]\s*\)/g
const specs = (f) => [...readFileSync(f, 'utf8').replace(/\/\*[\s\S]*?\*\//g, '').matchAll(IMPORT)].map((m) => m[1] || m[2] || m[3]).filter((s) => s.startsWith('.'))
const rel = (p) => relative(SRC, p).split(sep).join('/')

const FACADE_NOTE = '공용 약속 — 최후의 변론 등 게임은 이 길로만 부른다'
const facades = walk(join(SRC, 'platform')).filter((f) => readFileSync(f, 'utf8').includes(FACADE_NOTE))

test('공용 약속(다시 내보내기)은 같은 길의 공용 모듈을 가리키고, 그 모듈의 기본 내보내기도 넘긴다', () => {
  assert.ok(facades.length >= 20, `다시 내보내기 ${facades.length}`)
  for (const f of facades) {
    const t = readFileSync(f, 'utf8')
    const target = resolve(dirname(f), /export \* from '([^']+)'/.exec(t)[1])
    assert.equal(rel(target), rel(f).replace(/^platform\//, ''), `${rel(f)} 는 같은 길을 가리킨다`)
    assert.ok(existsSync(target), rel(target))
    const hasDefault = /^export default\b/m.test(readFileSync(target, 'utf8'))
    assert.equal(/export \{ default \}/.test(t), hasDefault, `${rel(f)} 기본 내보내기`)
  }
})

test('최후의 변론의 모든 import 가 실제 파일을 가리킨다 (옮긴 뒤 끊긴 길 없음) · 자기 폴더 아니면 platform/', () => {
  const files = walk(J).filter((f) => !f.endsWith('.css'))
  assert.ok(files.length >= 60, `최후의 변론 파일 ${files.length}`)
  for (const f of files) {
    for (const s of specs(f)) {
      const to = resolve(dirname(f), s)
      assert.ok(existsSync(to), `${rel(f)}: ${s} 없음`)
      const r = rel(to)
      assert.ok(r.startsWith('games/judge/') || r.startsWith('platform/'), `${rel(f)}: ${s}`)
    }
  }
})

test('최후의 변론 전용으로 옮긴 것 — media(사진 조사 · 영상 · 문서) · 전용 CSS 는 games/judge 안에만 있고 밖에서 가져오지 않는다', () => {
  for (const p of ['media/MediaView.jsx', 'media/PhotoInspector.jsx', 'media/scenes.jsx', 'styles/judge-rev.css', 'styles/realcourt.css', 'styles/resume.css']) {
    assert.ok(existsSync(join(J, p)), p)
    assert.ok(!existsSync(join(SRC, p)), `옛 자리 ${p}`)
  }
  for (const f of walk(SRC).filter((x) => !x.startsWith(J) && !x.endsWith('.css'))) {
    for (const s of specs(f)) {
      const r = rel(resolve(dirname(f), s))
      if (!r.startsWith('games/judge/')) continue
      assert.ok(rel(f) === 'App.jsx' || rel(f).startsWith('games/judge/'), `${rel(f)} 가 최후의 변론 안쪽(${r})을 가져온다 — App.jsx 만 화면 입구로`)
    }
  }
})

test('App.jsx 는 최후의 변론 화면을 GameShell 로 감싸고 법정에서 나가면 휴정으로 저장한다 · 화면 입구는 그대로', () => {
  const app = readFileSync(join(SRC, 'App.jsx'), 'utf8')
  for (const c of ['Archive', 'Courtroom', 'Dossier', 'Records', 'RealCourt']) assert.match(app, new RegExp(`import ${c} from '\./games/judge/components/${c}\.jsx'`), c)
  assert.match(app, /<GameShell meta=\{judgeMeta\} onLeave=\{leaveCourt\}>/)
  assert.match(app, /const leaveCourt = \(\) => \{ if \(route\.name === 'trial'\) recessOnLeave\(route\.id\) \}/)
})

test('최후의 변론 저장 키는 게임 id(judge.*)로 — 옛 이름(aij.*)은 계정 합치기 · 기기 이사가 읽고, 공용 aij.* 는 그대로 (2026-11-26)', () => {
  const prog = readFileSync(join(J, 'judgeProgress.js'), 'utf8')
  assert.ok(prog.includes("export const PROGRESS_KEY = 'judge.progress'"))
  assert.ok(prog.includes("export const LEGACY_PROGRESS_KEY = 'aij.progress'"))
  assert.ok(prog.includes('data[PROGRESS_KEY] ?? data[LEGACY_PROGRESS_KEY]'))
  assert.ok(prog.includes("export const OPENED_KEY = 'judge.opened'"))
  // judge 폴더에 남은 aij. 글자는 옛 이름 상수 · 공용 키뿐
  for (const f of walk(J).filter((x) => /\.jsx?$/.test(x))) {
    const left = [...readFileSync(f, 'utf8').matchAll(/['"`]aij\.([A-Za-z.]+)/g)].map((m) => m[1])
    assert.deepEqual(left.filter((k) => !['progress', 'opened', 'settings', 'playerId', 'session', 'guest', 'src', 'entry', 'invite', 'invite.from', 'challenge', 'recovery.todo', 'moved'].includes(k)), [], rel(f))
  }
})

test("게임 안 '사건 목록으로 · 처음으로 · 뒤로' 는 허브가 아니라 그 게임 목록(/archive → /g/judge)으로 — go('/') 없음 (2026-11-26 단독 실행 원칙)", async () => {
  const { urlFor } = await import('../src/routes.js')
  assert.equal(urlFor('/archive'), '/g/judge')
  for (const f of walk(J).filter((x) => /\.jsx?$/.test(x))) {
    const t = readFileSync(f, 'utf8')
    assert.ok(!/\bgo\(\s*['"]\/['"]\s*[,)]/.test(t), `${rel(f)}: go('/') 는 허브(첫 화면)로 간다 — go('/archive')`)
    assert.ok(!/back="\/"/.test(t), `${rel(f)}: back="/"`)
  }
  for (const [f, n] of [['components/Dossier.jsx', 1], ['components/Records.jsx', 2], ['components/Courtroom.jsx', 1]]) {
    assert.ok((readFileSync(join(J, f), 'utf8').match(/go\('\/archive'\)/g) || []).length >= n, f)
  }
})

