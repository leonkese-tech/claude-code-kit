"""Claude Code 세션(.jsonl)의 «턴당» 도구 왕복 비용 — 코드 실행으로 줄일 수 있는 상한을 잰다.

    python turn_budget.py [--dir <프로젝트 세션 폴더>] [--days 14] [--session <id>]
                          [--top 10] [--json]

무엇을 재나
- 사용자 턴 하나에서 도구 호출이 몇 번 오갔는지, 그 사이 오간 결과 글자가 몇 자인지.
- «중간 결과» = 한 턴의 결과들 중 마지막 것을 뺀 나머지. 이 글자가 곧 «코드로 한 번에
  실행했다면 모델을 거치지 않았을 양» 의 상한이다(상한일 뿐 — 전부 기계가 쓸 수 있는
  형태라는 보장은 없다).
- 같은 도구 연속 호출(예: Read×5)의 최장 길이. 단발 호출 여러 개를 코드 한 블록으로 묶는
  것이 Programmatic Tool Calling 의 핵심이므로 이 값이 크면 이득도 크다.

계약(session_waste_report.py 와 같은 태도)
- 어떤 수치도 검증된 사실이 아니다. 글자 수이지 토큰이 아니고, 서브에이전트·첨부·thinking 은
  보지 않는다. 중간 결과 비중은 «줄일 수 있었던 상한» 이지 «줄였을 절감» 이 아니다.
- 사용자가 쓴 글은 읽지도 출력하지도 않는다. 세션은 s01… 순번으로만 부른다.
- 출력 라벨은 고정 목록에서만 온다. 기록 파일은 읽기만 한다.
- 예외 메시지는 찍지 않는다(예외 종류 이름만).
"""
import argparse
import datetime as dt
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

DEFAULT_DIR = os.path.join(os.path.expanduser('~'), '.claude', 'projects')
CHARS_PER_TOKEN = 3.2
TRIGGERS = {'auto', 'manual'}


def text_len(c):
    if isinstance(c, str):
        return len(c)
    if isinstance(c, list):
        n = 0
        for b in c:
            if isinstance(b, dict) and b.get('type') == 'text' and isinstance(b.get('text'), str):
                n += len(b['text'])
            elif isinstance(b, str):
                n += len(b)
        return n
    return 0


def tool_label(name):
    if not isinstance(name, str):
        return '(기타)'
    if name.startswith('mcp__'):
        return 'mcp'
    return name if name in ('Bash', 'PowerShell', 'Read', 'Grep', 'Glob', 'Task') else '(기타)'


def parse(path, cutoff):
    """→ (turns, compactions, bad, filtered). turns = [{calls, results:[(tool,chars)], ...}]"""
    turns, compactions = [], []
    cur = None
    by_id, side_ids = {}, set()
    bad = filtered = 0
    try:
        fh = open(path, 'r', encoding='utf-8-sig', errors='replace')
    except Exception:
        return None
    with fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                bad += 1
                continue
            if not isinstance(o, dict):
                bad += 1
                continue
            ts = o.get('timestamp')
            if cutoff and isinstance(ts, str):
                try:
                    if dt.datetime.fromisoformat(ts.replace('Z', '+00:00')).timestamp() < cutoff:
                        filtered += 1
                        continue
                except Exception:
                    pass
            if o.get('type') == 'system' and o.get('subtype') == 'compact_boundary':
                m = o.get('compactMetadata') if isinstance(o.get('compactMetadata'), dict) else {}
                tr = m.get('trigger')
                compactions.append(tr if tr in TRIGGERS else '(기타)')
                continue
            if o.get('isCompactSummary'):
                continue
            msg = o.get('message')
            c = msg.get('content') if isinstance(msg, dict) else None
            if o.get('type') == 'user':
                # 도구 결과만 담긴 user 메시지는 턴 경계가 아니다
                only_results = isinstance(c, list) and c and all(
                    isinstance(b, dict) and b.get('type') == 'tool_result' for b in c)
                if not only_results:
                    cur = {'calls': 0, 'chars': 0, 'results': [], 'run': 0, 'max_run': 0,
                           'tool': None, 'side': 0}
                    turns.append(cur)
                if isinstance(c, list):
                    for b in c:
                        if isinstance(b, dict) and b.get('type') == 'tool_result':
                            tid = b.get('tool_use_id')
                            r = by_id.pop(tid, None)
                            if tid in side_ids:      # 서브에이전트 결과는 본 문맥에 안 들어온다
                                side_ids.discard(tid)
                                continue
                            if r is not None and cur is not None:
                                n = text_len(b.get('content'))
                                cur['chars'] += n
                                cur['results'].append((r, n))
                continue
            if not isinstance(c, list):
                continue
            for b in c:
                if not isinstance(b, dict):
                    continue
                if b.get('type') == 'tool_use' and o.get('type') == 'assistant':
                    lab = tool_label(b.get('name'))
                    by_id[b.get('id')] = lab
                    if cur is None:
                        cur = {'calls': 0, 'chars': 0, 'results': [], 'run': 0, 'max_run': 0,
                               'tool': None, 'side': 0}
                        turns.append(cur)
                    if o.get('isSidechain'):
                        cur['side'] += 1
                        side_ids.add(b.get('id'))
                        continue
                    cur['calls'] += 1
                    if lab == cur['tool']:
                        cur['run'] += 1
                    else:
                        cur['tool'] = lab
                        cur['run'] = 1
                    cur['max_run'] = max(cur['max_run'], cur['run'])
    return {'turns': turns, 'compactions': compactions, 'bad': bad, 'filtered': filtered}


def analyze(sessions):
    per, rows = [], []
    tot_calls = tot_chars = tot_inter = 0
    run_hist = {k: 0 for k in ('1', '2', '3-4', '5-9', '10+')}
    tool_inter = {}
    for n, s in enumerate(sessions, 1):
        sid = 's%02d' % n
        calls = chars = inter = 0
        big = []
        for i, t in enumerate(s['turns']):
            if not t['results']:
                continue
            rs = t['results']
            inter_t = sum(c for _, c in rs[:-1])
            inter += inter_t
            calls += t['calls']
            chars += sum(c for _, c in rs)
            k = '1' if t['max_run'] == 1 else '2' if t['max_run'] == 2 else \
                '3-4' if t['max_run'] <= 4 else '5-9' if t['max_run'] <= 9 else '10+'
            run_hist[k] += 1
            if inter_t >= 20000:
                big.append({'turn': i + 1, 'calls': t['calls'], 'max_run': t['max_run'],
                            'inter_chars': inter_t})
            for lab, c in rs[:-1]:
                tool_inter[lab] = tool_inter.get(lab, 0) + c
        tot_calls += calls
        tot_chars += chars
        tot_inter += inter
        per.append({'session': sid, 'turns': sum(1 for t in s['turns'] if t['results']),
                    'calls': calls, 'result_chars': chars, 'intermediate_chars': inter,
                    'intermediate_share': round(inter / chars, 3) if chars else None,
                    'compactions': len(s['compactions']), 'bad_lines': s['bad'],
                    'large_intermediate_turns': sorted(big, key=lambda x: -x['inter_chars'])[:5]})
    return {
        'summary': {'sessions': len(sessions), 'tool_calls': tot_calls, 'result_chars': tot_chars,
                    'intermediate_chars': tot_inter,
                    'intermediate_share': round(tot_inter / tot_chars, 3) if tot_chars else None,
                    'intermediate_est_tokens': int(round(tot_inter / CHARS_PER_TOKEN)),
                    'longest_same_tool_run_hist': run_hist,
                    'compactions': sum(len(s['compactions']) for s in sessions),
                    'filtered_lines': sum(s['filtered'] for s in sessions),
                    'bad_lines': sum(s['bad'] for s in sessions)},
        'per_session': per,
        'intermediate_by_tool': dict(sorted(tool_inter.items(), key=lambda kv: -kv[1])[:10]),
    }


def to_md(rep, top):
    s = rep['summary']
    L = ['# 턴당 도구 왕복 비용 (%s) — 관찰이지 절감액이 아니다' % rep['generated'], '',
         '세션 %d · 도구 호출 %d · 결과 글자 %d · 그중 «중간 결과» %d (%.1f%%, ~%d토큰 추정)' % (
             s['sessions'], s['tool_calls'], s['result_chars'], s['intermediate_chars'],
             100 * (s['intermediate_share'] or 0), s['intermediate_est_tokens']),
         '중간 결과 = 한 턴의 결과 중 마지막 것을 뺀 나머지. 코드로 한 번에 실행했다면 모델을 거치지 않았을 양의 «상한».',
         '', '## 같은 도구 연속 호출(턴 기준)', '']
    for k in ('1', '2', '3-4', '5-9', '10+'):
        L.append('- 최장 연속 %s회: %d턴' % (k, s['longest_same_tool_run_hist'][k]))
    L += ['', '## 중간 결과가 큰 도구', '']
    for k, v in rep['intermediate_by_tool'].items():
        L.append('- %s: %d자 (~%d토큰)' % (k, v, int(round(v / CHARS_PER_TOKEN))))
    L += ['', '## 세션별', '', '| 세션 | 턴 | 호출 | 결과 글자 | 중간 글자 | 비중 | 압축 |', '|---|---|---|---|---|---|---|']
    for p in rep['per_session'][:top]:
        L.append('| %s | %d | %d | %d | %d | %s | %d |' % (
            p['session'], p['turns'], p['calls'], p['result_chars'], p['intermediate_chars'],
            '%.1f%%' % (100 * p['intermediate_share']) if p['intermediate_share'] is not None else '-',
            p['compactions']))
    L += ['', '## 큰 중간 결과가 있던 턴', '']
    for p in rep['per_session'][:top]:
        for b in p['large_intermediate_turns']:
            L.append('- %s 턴%d: 호출 %d, 최장 연속 %d, 중간 %d자' % (
                p['session'], b['turn'], b['calls'], b['max_run'], b['inter_chars']))
    return '\n'.join(L) + '\n'


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--dir')
    ap.add_argument('--days', type=float, default=14)
    ap.add_argument('--session')
    ap.add_argument('--top', type=int, default=10)
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    d = a.dir or os.environ.get('CLAUDE_SESSION_DIR') or DEFAULT_DIR
    try:
        names = sorted(n for n in os.listdir(d) if n.lower().endswith('.jsonl'))
    except Exception:
        print('오류: 세션 폴더를 읽을 수 없다(없음·권한)', file=sys.stderr)
        return 2
    cutoff = None if a.session else (dt.datetime.now() - dt.timedelta(days=a.days)).timestamp()
    sessions, bad_files = [], 0
    for n in names:
        if a.session and not n.startswith(a.session):
            continue
        f = os.path.join(d, n)
        if not a.session:
            try:
                if os.path.getmtime(f) < cutoff:
                    continue
            except Exception:
                bad_files += 1
                continue
        s = parse(f, cutoff)
        if s is None:
            bad_files += 1
        elif s['bad'] and not s['turns']:
            bad_files += 1
        else:
            sessions.append(s)
    if not sessions:
        print('오류: 분석 대상 없음 (기간 내 파일 0·전부 증명 불가 %d개)' % bad_files, file=sys.stderr)
        return 2
    rep = analyze(sessions)
    rep['generated'] = dt.date.today().isoformat()
    rep['unprovable_files'] = bad_files
    print(json.dumps(rep, ensure_ascii=False, indent=1) if a.json else to_md(rep, a.top), end='')
    return 0


def main(argv=None):
    try:
        return run(argv)
    except SystemExit:
        raise
    except Exception as e:
        print('오류: 예외 ' + type(e).__name__, file=sys.stderr)
        return 3


if __name__ == '__main__':
    sys.exit(main())
