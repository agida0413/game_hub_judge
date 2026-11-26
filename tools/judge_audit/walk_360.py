"""

[최후의 변론 360px 계측 도구 — 2026-11-24 품질 2라운드]
  화면마다 14px 미만 글자(tiny) · 44px 미만 누름 자리(taps) · 가로 넘침(overflow)을 재서 log_<tag>.json 에 남긴다. summarize.py 로 자리별 요약.
  실행: 로컬 게임 서버(LLM_PROVIDER=mock, 운영 사건 덤프 카탈로그) + 빌드한 화면(/out/dist) + Playwright 컨테이너. walk.sh 참고.
  FAST=1 이면 법정부터, CASE · SPOTS(make_spots.py 로 만든 단서 좌표) · ARG(변론 글) 로 다른 사건. 실제 LLM 은 부르지 않는다.
처음 온 손님이 첫 사건(탕비실 게이샤 원두 분쇄 사건)을 끝까지 — 360x780 촬영
  사건 소개 → 편 고르기 → 현장 조사 → 법정(증거 제출 · 모두진술) → 변론(첫 문장 칩 · 보기에서 고르기) → 판결 뒤 한 화면 → 다음 사건

  게임 서버: GAME (로컬 · AI mock · 메모리 저장소 · 운영 사건 덤프) / 화면: /out/dist 를 이 컨테이너 안에서 localhost:8080 으로
  손님 토큰: 인증 서비스 대신 같은 비밀로 만든 손님 토큰 (/api/v1/auth/guest 가로채기) — 사진은 운영 공개 주소에서 읽기만
  python walk.py <tag> [role]
"""
import base64, hashlib, hmac, json, os, secrets, subprocess, sys, time, urllib.request
from playwright.sync_api import sync_playwright

TAG = sys.argv[1] if len(sys.argv) > 1 else 'w'
ROLE = sys.argv[2] if len(sys.argv) > 2 else 'defense'
OUT = os.environ.get('OUT', '/shots')
GAME = os.environ.get('GAME', 'http://jqa-srv:4001')
SECRET = os.environ.get('SECRET', 'jqa-local-only-secret-0123456789abcdef0123').encode()
CASE = os.environ.get('CASE', 'geisha-coffee')
SPOTS = os.environ.get('SPOTS', '/jqa/prod/geisha_spots.json')
ARG = os.environ.get('ARG', '이름표 없는 병은 공용 선반에서 공용품으로 보일 수밖에 없었습니다. 수칙도 그렇게 정합니다.')
LOG = {'tag': TAG, 'steps': {}, 'notes': [], 'lines': []}
N = [0]
os.makedirs(OUT, exist_ok=True)


def b64(d):
    return base64.urlsafe_b64encode(d).rstrip(b'=').decode()


def guest_token():
    now = int(time.time())
    gid = 'g_' + secrets.token_hex(16)
    h = b64(json.dumps({'alg': 'HS256', 'typ': 'JWT'}).encode())
    p = b64(json.dumps({'sub': gid, 'typ': 'guest', 'iss': 'makgan-auth', 'aud': 'makgan-guest', 'iat': now, 'exp': now + 86400 * 30}).encode())
    s = b64(hmac.new(SECRET, f'{h}.{p}'.encode(), hashlib.sha256).digest())
    return gid, f'{h}.{p}.{s}'


GID, GTOKEN = guest_token()
MEDIA = {}


def route(r):
    url = r.request.url
    path = '/' + url.split('://', 1)[1].split('/', 1)[1]
    p = path.split('?')[0]
    J = lambda body, status=200: r.fulfill(status=status, content_type='application/json', body=json.dumps(body, ensure_ascii=False))
    if p == '/api/auth/challenge':
        return J({'challenge': 'x', 'bits': 0})
    if p in ('/api/v1/auth/guest', '/api/v1/auth/guest/refresh'):
        return J({'guestToken': GTOKEN, 'guestId': GID, 'expiresIn': 86400 * 30})
    if p.startswith('/api/auth') or p.startswith('/api/v1/auth') or p == '/api/me' or p.startswith('/api/me/') or p.startswith('/api/v1/me'):
        return J({'detail': {'code': 'no', 'message': 'no'}}, 401)
    if p.startswith('/api/xp') or p.startswith('/api/ranks') or p.startswith('/api/hub') or p.startswith('/api/missions') \
            or p.startswith('/api/funnel') or p.startswith('/api/analytics') or p.startswith('/api/v1/events'):
        return J({'ok': True})
    if p.startswith('/api/media/'):
        if p not in MEDIA:
            try:
                with urllib.request.urlopen('https://example.com' + p, timeout=20) as resp:   # 공개 사진 읽기만 (GET)
                    MEDIA[p] = (resp.status, resp.headers.get('content-type', 'image/webp'), resp.read())
            except Exception:
                MEDIA[p] = (404, 'application/json', b'{}')
        st, ct, body = MEDIA[p]
        return r.fulfill(status=st, content_type=ct, body=body, headers={'Cache-Control': 'max-age=3600'})
    if p.startswith('/api/'):
        return r.continue_(url=GAME + path)
    return r.continue_()


AUDIT_JS = r"""() => {
  const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && el.checkVisibility({opacityProperty: true, visibilityProperty: true}) }
  const sig = (el) => { const cls = (e) => String(e.className && e.className.baseVal !== undefined ? e.className.baseVal : e.className).trim().split(/\s+/)[0]; const p = el.parentElement; const g = p && p.parentElement; return `${g ? cls(g) + ">" : ""}${p ? cls(p) + ">" : ""}${el.tagName.toLowerCase()}.${String(el.className).slice(0, 30)}` }
  const tiny = [], taps = []
  for (const el of document.querySelectorAll('body *')) {
    if (!shown(el)) continue
    if (el.closest('svg')) continue
    const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())
    if (own) {
      const fs = parseFloat(getComputedStyle(el).fontSize)
      if (fs < 14) tiny.push(`${sig(el)}:${fs}:${el.textContent.trim().slice(0, 12)}`)
    }
    if (el.matches('button, a[href], [role=button], [role=tab], input, textarea, select') && !el.disabled) {
      const r = el.getBoundingClientRect()
      if (r.width < 44 || r.height < 44) taps.push(`${sig(el)}:${Math.round(r.width)}x${Math.round(r.height)}:${(el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 10)}`)
    }
  }
  const dt = document.querySelector('.dialogue-text')
  const dlg = dt ? { lines: Math.round(dt.getBoundingClientRect().height / parseFloat(getComputedStyle(dt).lineHeight || 24)), sh: dt.scrollHeight, ch: dt.clientHeight, chars: dt.textContent.length } : null
  return { tinyN: tiny.length, tiny, tapsN: taps.length, taps, overflow: document.documentElement.scrollWidth - innerWidth, dlg }
}"""


def shot(page, name, audit=True):
    N[0] += 1
    fn = f'{TAG}_{N[0]:02d}_{name}.png'
    try:
        page.screenshot(path=f'{OUT}/{fn}')
    except Exception as e:
        LOG['notes'].append(f'shot {name}: {e}')
    if audit:
        try:
            LOG['steps'][fn] = page.evaluate(AUDIT_JS)
        except Exception as e:
            LOG['steps'][fn] = {'error': str(e)[:80]}
    return fn


def vis(page, sel):
    try:
        return page.locator(sel).count() > 0 and page.locator(sel).first.is_visible()
    except Exception:
        return False


def click(page, sel, timeout=4000):
    page.locator(sel).first.click(timeout=timeout)


def text(page, sel):
    try:
        return page.locator(sel).first.inner_text(timeout=800)
    except Exception:
        return ''


def advance_lines(page, maxn=80, tag=None, stop='.commands.show'):
    """대사를 눌러 넘긴다 — 명령 줄(또는 stop)이 뜨면 끝. 대사마다 말한 사람 · 글자 수 · 넘침을 기록"""
    got = []
    last = None
    for i in range(maxn):
        page.wait_for_timeout(260)
        if vis(page, stop):
            break
        t = text(page, '.dialogue-text').strip()
        who = text(page, '.namebox b').strip()
        if t and t != last:
            over = page.evaluate("() => { const d = document.querySelector('.dialogue-text'); return d ? d.scrollHeight - d.clientHeight : 0 }")
            got.append({'who': who, 'text': t, 'chars': len(t), 'over': over})
            if tag and (len(got) in (1, 3) or over > 2 or 'submit' in str(page.evaluate("() => document.querySelector('.opp-submit') ? 'submit' : ''"))):
                shot(page, f'{tag}_line{len(got)}')
            last = t
        for sel in ('.reveal-pop .btn.ghost', '.cli-foot .btn.primary', '.judge-card .btn.primary'):
            if vis(page, sel):
                try:
                    click(page, sel, 1500)
                except Exception:
                    pass
        page.mouse.click(180, 300)
    LOG['lines'] += got
    return got


def investigate(page):
    """현장 조사 — 장소 탭마다 사진의 단서 자리를 알맞은 도구로 누른다 (단서 자리는 운영 사건 덤프에서)"""
    sys.path.insert(0, '/jqa')
    spots = json.load(open(SPOTS)) if os.path.exists(SPOTS) else {}
    tabs = page.locator('.sim-tabs [role=tab]')
    n = tabs.count()
    LOG['notes'].append(f'tabs {n}')
    first = True
    for i in range(n):
        tab = tabs.nth(i)
        label = tab.inner_text().strip()
        if 'evidence' in (tab.get_attribute('class') or '') or '증거' in label:
            continue
        tab.click()
        page.wait_for_timeout(1500)
        for sel in ('.scene-arrive .btn', '.reveal-backdrop .btn.ghost'):
            if vis(page, sel):
                click(page, sel)
                page.wait_for_timeout(300)
        loc_id = page.evaluate("() => document.querySelector('.sim-tabs [aria-selected=true]')?.dataset?.loc || ''")
        shot(page, f'inv_tab{i}')
        for sp in spots.get(f'L{i + 1}', []):
            tool = sp['tool']
            idx = {'look': 0, 'search': 1, 'light': 2, 'uv': 3}.get(tool, 0)
            try:
                page.locator('.toolbelt .tool-btn').nth(idx).click()
                box = page.locator('.scene-content').first.bounding_box()
                page.mouse.click(box['x'] + box['width'] * sp['x'] / 100, box['y'] + box['height'] * sp['y'] / 100)
                page.wait_for_timeout(1300)
                if first:
                    shot(page, 'inv_found')
                    first = False
                for sel in ('.clue-card .btn.ghost', '.lock-card .btn.primary', '.reveal-backdrop .btn.ghost'):
                    if vis(page, sel):
                        click(page, sel)
                        page.wait_for_timeout(400)
            except Exception as e:
                LOG['notes'].append(f'spot {sp}: {str(e)[:100]}')
        # 자물쇠(상대 증거) 하나 눌러 보기
        locks = page.locator('.side-locked, .lock-pin, [aria-label*="자물쇠"]')
        if locks.count() and i == 0:
            try:
                locks.first.click(timeout=1500)
                page.wait_for_timeout(700)
                shot(page, 'inv_lock')
                if vis(page, '.lock-card .btn.primary'):
                    click(page, '.lock-card .btn.primary')
            except Exception as e:
                LOG['notes'].append(f'lock: {str(e)[:80]}')


def play():
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        ctx = b.new_context(viewport={'width': 360, 'height': 780}, device_scale_factor=2, is_mobile=True, has_touch=True, locale='ko-KR')
        ctx.add_init_script("localStorage.setItem('mg.settings', JSON.stringify({textSpeed:'instant', reduceMotion:true, sound:false, muted:true}));")
        ctx.route('**/*', route)
        page = ctx.new_page()
        page.on('pageerror', lambda e: LOG['notes'].append(f'pageerror {str(e)[:200]}'))
        page.on('response', lambda r: LOG['notes'].append(f'{r.status} {r.request.method} {r.url[-60:]}') if r.status >= 400 and '/api/' in r.url else None)
        page.goto('http://localhost:8080/')
        page.wait_for_timeout(4000)
        if os.environ.get('FAST'):
            # 허브 · 사건 소개 · 현장 조사는 API 로 건너뛰고 법정부터 (같은 손님 토큰 · 같은 사건)
            spots = json.load(open(SPOTS))
            tid = page.evaluate("""async ([tok, cid, role, spots]) => {
              const h = {'Content-Type': 'application/json', Authorization: 'Bearer ' + tok}
              const post = (u, b) => fetch(u, {method: 'POST', headers: h, body: JSON.stringify(b)}).then((r) => r.json())
              const v = await post('/api/trials', {caseId: cid, role})
              const id = v.trial.id
              for (const [loc, rows] of Object.entries(spots)) {
                await post('/api/trials/' + id + '/investigate', {action: 'visit', locationId: loc})
                for (const s of rows) if (s.favors === role || s.favors === 'neutral')
                  await post('/api/trials/' + id + '/investigate', {action: 'search', locationId: loc, x: s.x, y: s.y, aspect: 16 / 9, tool: s.tool})
              }
              await post('/api/trials/' + id + '/investigate', {action: 'finish', subpoena: []})
              return id
            }""", [GTOKEN, CASE, ROLE, spots])
            LOG['notes'].append(f'fast trial {tid}')
            page.goto(f'http://localhost:8080/#/trial/{tid}')
            page.wait_for_timeout(4000)
            for _ in range(10):
                for sel in ('.ev-review-skip', '.cli-foot .btn.primary', '.judge-card .btn.primary', '.mode-card.mode-standard'):
                    if vis(page, sel):
                        click(page, sel)
                        page.wait_for_timeout(500)
                if vis(page, '.court-game') and not vis(page, '.cli-backdrop'):
                    break
                page.wait_for_timeout(800)
            return court(page, b)
        shot(page, 'hub')
        # 허브 → 최후의 변론
        for sel in ('a[href*="archive"]', 'text=최후의 변론'):
            try:
                page.locator(sel).first.click(timeout=3000)
                break
            except Exception:
                continue
        page.wait_for_timeout(3000)
        shot(page, 'judge_home')
        page.goto(f'http://localhost:8080/#/case/{CASE}')
        page.wait_for_timeout(3500)
        shot(page, 'case_first')
        # 사건 소개 (시네마틱이면 끝까지)
        for _ in range(30):
            if vis(page, '.overview'):
                break
            if vis(page, '.cine-end button'):
                click(page, '.cine-end button')
            elif vis(page, '.cine .tool-tg'):
                try:
                    click(page, '.cine .tool-tg', 1500)
                except Exception:
                    pass
            page.mouse.click(180, 400)
            page.wait_for_timeout(700)
        page.wait_for_timeout(800)
        shot(page, 'case_intro')
        page.evaluate("() => { const s = document.querySelector('.ov-scroll, .overview'); if (s) s.scrollTo(0, s.scrollHeight) }")
        page.wait_for_timeout(400)
        shot(page, 'case_intro_bottom')
        # 편 고르기
        page.locator('.ov-foot .btn.primary.big, .ov-actions .btn.primary.big').first.click()
        page.wait_for_timeout(1200)
        shot(page, 'side_pick')
        page.locator(f'.side-btn.{ROLE}').first.click()
        for _ in range(30):
            page.wait_for_timeout(600)
            if page.evaluate("location.hash.startsWith('#/trial/')"):
                break
        page.wait_for_timeout(2500)
        shot(page, 'trial_start')
        # 의뢰인 면담 · 안내 창
        for _ in range(12):
            done = True
            for sel in ('.cli-foot .btn.primary', '.judge-card .btn.primary', '.mode-card.mode-standard', '.first-guide .btn.primary'):
                if vis(page, sel):
                    if sel == '.cli-foot .btn.primary' and _ == 0:
                        shot(page, 'interview')
                    click(page, sel)
                    page.wait_for_timeout(500)
                    done = False
            if done:
                break
        page.wait_for_timeout(800)
        shot(page, 'investigation')
        investigate(page)
        # 증거 탭 · 출두
        try:
            page.locator('.sim-tabs .ev-tab').first.click(timeout=2000)
            page.wait_for_timeout(700)
            shot(page, 'inv_evidence')
        except Exception as e:
            LOG['notes'].append(f'ev tab: {str(e)[:80]}')
        try:
            click(page, '.inq-go')
            page.wait_for_timeout(800)
            shot(page, 'inv_confirm')
            for sel in ('.modal-actions .btn.primary.big', '.modal-actions .btn.ghost'):
                if vis(page, sel) and '출두' in text(page, sel):
                    click(page, sel)
                    break
        except Exception as e:
            LOG['notes'].append(f'finish: {str(e)[:80]}')
        page.wait_for_timeout(2500)
        shot(page, 'review')
        for _ in range(8):
            if vis(page, '.ev-review-skip'):
                click(page, '.ev-review-skip')
            elif vis(page, '.ev-review .btn.primary'):
                click(page, '.ev-review .btn.primary')
            page.wait_for_timeout(600)
            if vis(page, '.court-game'):
                break
        return court(page, b)


def court(page, b):
    if True:
        page.wait_for_selector('.court-game', timeout=25000)
        page.wait_for_timeout(3000)
        shot(page, 'court_enter')
        advance_lines(page, tag='open')
        shot(page, 'commands')
        for rnd in range(4):
            if not vis(page, '.cmd.primary'):
                break
            label = text(page, '.cmd.primary')
            if '판결 선고' in label:
                break
            click(page, '.cmd.primary')
            page.wait_for_selector('.plea', timeout=8000)
            page.wait_for_timeout(700)
            shot(page, f'argue{rnd + 1}_sheet')
            if rnd == 0:
                page.wait_for_timeout(15500)
                shot(page, 'argue1_after15s')
                chips = page.locator('.plea-start-chip')
                LOG['chips'] = chips.count()
                if chips.count():
                    chips.first.click()
                    page.wait_for_timeout(400)
                    shot(page, 'argue1_chip')
                if vis(page, '.plea-pick-btn'):
                    click(page, '.plea-pick-btn')
                    page.wait_for_timeout(500)
                    shot(page, 'argue1_pick')
                    if vis(page, '.plea-pick .plea-option'):
                        page.locator('.plea-pick .plea-option').first.click()
                        page.wait_for_timeout(400)
                        shot(page, 'argue1_picked')
            ta = page.locator('.plea textarea')
            cur = ta.input_value() if ta.count() else ''
            if ta.count() and len(cur.strip()) < 20:
                ta.fill((cur + ' ' if cur else '') + ARG)
            click(page, '.plea-submit')
            page.wait_for_timeout(600)
            if vis(page, '.plea-nudge-btns'):
                page.locator('.plea-nudge-btns .btn.ghost').first.click()
            advance_lines(page, tag=f'r{rnd + 1}')
            shot(page, f'r{rnd + 1}_after')
        # 판결
        page.locator('.cmd.primary.big, .cmd.primary').first.click()
        page.wait_for_selector('.verdict-backdrop', timeout=15000)
        for _ in range(60):
            page.wait_for_timeout(500)
            if vis(page, '.vf-hero') or vis(page, '.verdict-actions'):
                break
        page.wait_for_timeout(1500)
        shot(page, 'verdict')
        for k in range(5):
            page.evaluate(f"() => {{ const s = document.querySelector('.vf-scroll'); if (s) s.scrollTo(0, {k + 1} * 600) }}")
            page.wait_for_timeout(500)
            shot(page, f'verdict_scroll{k + 1}')
        if vis(page, '.vf-truth'):
            click(page, '.vf-truth')
            page.wait_for_timeout(1500)
            for _ in range(20):
                if vis(page, '.truth-read') or vis(page, '.truth-actions'):
                    break
                if vis(page, '.cine-end button'):
                    click(page, '.cine-end button')
                page.mouse.click(180, 400)
                page.wait_for_timeout(600)
            shot(page, 'truth')
            try:
                click(page, '.truth-actions .btn.primary')
            except Exception as e:
                LOG['notes'].append(f'truth close: {str(e)[:80]}')
            page.wait_for_timeout(1500)
            shot(page, 'after_truth')
        LOG['body'] = page.evaluate('document.body.innerText')[:1500]
        # 다음 사건
        for sel in ('.vf-next .btn.primary', '.vf-next a', 'text=다음 사건'):
            try:
                page.locator(sel).first.click(timeout=2500)
                page.wait_for_timeout(3000)
                shot(page, 'next_case')
                break
            except Exception:
                continue
        b.close()


srv = subprocess.Popen([sys.executable, '-m', 'http.server', '8080', '-d', '/out/dist'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)
try:
    play()
except Exception as e:
    LOG['notes'].append(f'FAIL {type(e).__name__}: {str(e)[:400]}')
finally:
    srv.terminate()
    json.dump(LOG, open(f'{OUT}/log_{TAG}.json', 'w'), ensure_ascii=False, indent=1)
    print(TAG, json.dumps({k: v for k, v in LOG.items() if k in ('notes', 'chips')}, ensure_ascii=False)[:1500])
