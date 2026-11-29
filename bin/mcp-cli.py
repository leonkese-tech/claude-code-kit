#!/usr/bin/env python3
"""MCP 서버를 «CLI» 로 쓰기 — stdio JSON-RPC 클라이언트 (표준 라이브러리만).

    python mcp-cli.py servers [--config FILE] [--json]
    python mcp-cli.py index   [--server NAME] [--search WORD] [--json]
    python mcp-cli.py weigh   [--server NAME] [--json]
    python mcp-cli.py call SERVER TOOL [--json-args '{"k":v}'] [--max-chars N] [--json]

왜: MCP 도구를 직접 호출하면 (a) 도구 스키마가 매 턴 문맥에 실리고 (b) 중간 결과가 전부
모델을 거친다. 같은 일을 Bash 한 번(`mcp-cli.py call ... | jq ...`)으로 하면 스키마 적재가
0이고, 중간 결과는 셸 안에서만 흐른다. Code Mode / Programmatic Tool Calling 의 로컬 판.

계약:
- 서버 stdout 은 프로토콜 전용. 서버 stderr 는 그대로 통과시키지 않고 마지막 2,000자만 오류에 붙인다.
- 결과는 절대 조용히 자르지 않는다. --max-chars 를 넘으면 잘린 글자 수와 조절 방법을 함께 찍는다.
- 토큰 수는 «추정» 이다(글자/3.2). 실제 토큰 측정이 아니다.
- 도구 정의 크기(weigh)는 문맥에 실릴 양의 하한이다. 클라이언트가 정의를 더 붙일 수 있다.
"""
import argparse
import json
import os
import queue
import subprocess
import sys
import threading

CHARS_PER_TOKEN = 3.2  # code-map/README.md 와 같은 추정 계수(글자/3.2)
DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_CHARS = 8000
PROTOCOL = '2025-06-18'


def _die(msg, code=2):
    print('오류: ' + msg, file=sys.stderr)
    return code


def est_tokens(chars):
    return int(round(chars / CHARS_PER_TOKEN))


class Client:
    """stdio MCP 클라이언트. reader 스레드 + 큐(윈도우 파이프에서도 select 없이 동작)."""

    def __init__(self, cmd, args, env=None, timeout=DEFAULT_TIMEOUT):
        self.timeout = timeout
        e = dict(os.environ)
        e.update(env or {})
        self.proc = subprocess.Popen([cmd] + list(args), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     env=e, text=True, encoding='utf-8', errors='replace',
                                     bufsize=1)
        self.q = queue.Queue()
        self.err = []
        threading.Thread(target=self._pump_stdout, daemon=True).start()
        threading.Thread(target=self._pump_stderr, daemon=True).start()
        self.next_id = 0

    def _pump_stdout(self):
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if line:
                    self.q.put(line)
        except Exception:
            pass
        self.q.put(None)

    def _pump_stderr(self):
        try:
            for line in self.proc.stderr:
                self.err.append(line)
                del self.err[:-80]
        except Exception:
            pass

    def _send(self, obj):
        self.proc.stdin.write(json.dumps(obj, ensure_ascii=False) + '\n')
        self.proc.stdin.flush()

    def notify(self, method, params=None):
        m = {'jsonrpc': '2.0', 'method': method}
        if params is not None:
            m['params'] = params
        self._send(m)

    def request(self, method, params=None):
        self.next_id += 1
        rid = self.next_id
        m = {'jsonrpc': '2.0', 'id': rid, 'method': method}
        if params is not None:
            m['params'] = params
        self._send(m)
        while True:
            try:
                line = self.q.get(timeout=self.timeout)
            except queue.Empty:
                raise TimeoutError('응답 없음 %.0fs (%s)' % (self.timeout, method))
            if line is None:
                raise RuntimeError('서버가 먼저 종료됨 (%s)' % method)
            try:
                o = json.loads(line)
            except Exception:
                continue  # JSON-RPC 가 아닌 stdout 잡음은 버린다
            if isinstance(o, dict) and o.get('id') == rid:
                if 'error' in o:
                    err = o['error']
                    raise RuntimeError('서버 오류 %s: %s' % (err.get('code'), err.get('message')))
                return o.get('result')

    def handshake(self):
        r = self.request('initialize', {'protocolVersion': PROTOCOL, 'capabilities': {},
                                        'clientInfo': {'name': 'mcp-cli', 'version': '0.1'}})
        self.notify('notifications/initialized')
        return r or {}

    def list_tools(self):
        tools, cursor = [], None
        for _ in range(50):                      # 페이지 폭주 방지
            params = {'cursor': cursor} if cursor else {}
            r = self.request('tools/list', params) or {}
            tools.extend(r.get('tools') or [])
            cursor = r.get('nextCursor')
            if not cursor:
                break
        return tools

    def call(self, name, arguments):
        return self.request('tools/call', {'name': name, 'arguments': arguments})

    def close(self):
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


def load_servers(path=None):
    """서버 정의 → {name: {command,args,env} | {type:http,...}}. project > user > local 우선."""
    files = []
    if path:
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        files = [path]
    else:
        home = os.path.expanduser('~')
        for p in (os.path.join(home, '.claude.json'), os.path.join(os.getcwd(), '.mcp.json')):
            if os.path.exists(p):
                files.append(p)

    out = {}
    for f in files:
        try:
            with open(f, 'r', encoding='utf-8-sig', errors='replace') as fh:
                j = json.load(fh)
        except Exception:
            continue
        add = j.get('mcpServers') if isinstance(j, dict) else None
        if isinstance(add, dict):
            out.update(add)
        projs = j.get('projects') if isinstance(j, dict) else None
        if isinstance(projs, dict):
            for p, cfg in projs.items():
                if not isinstance(cfg, dict):
                    continue
                try:
                    same = os.path.abspath(p) == os.getcwd()
                except Exception:
                    same = False
                if same and isinstance(cfg.get('mcpServers'), dict):
                    out.update(cfg['mcpServers'])
    return out


def def_size(tool):
    """도구 정의 하나가 문맥에 실릴 때의 글자 수(이름+설명+inputSchema)."""
    s = (tool.get('name') or '') + '\n' + (tool.get('description') or '')
    return len(s) + len(json.dumps(tool.get('inputSchema') or {}, ensure_ascii=False, sort_keys=True))


def required_fields(tool):
    sch = tool.get('inputSchema') or {}
    req = sch.get('required') or []
    return [str(x) for x in req if isinstance(x, str)]


def connect(name, cfg, timeout):
    if not isinstance(cfg, dict):
        raise ValueError('%s: 설정이 객체가 아니다' % name)
    if cfg.get('type') in ('http', 'sse') or cfg.get('url'):
        raise ValueError('%s: 원격(url) 서버는 이 도구로 못 붙는다 — 로컬 stdio 만 지원' % name)
    cmd = cfg.get('command')
    if not cmd:
        raise ValueError('%s: command 없음' % name)
    return Client(cmd, cfg.get('args') or [], cfg.get('env') or {}, timeout)


def cmd_servers(a):
    s = load_servers(a.config)
    if a.json:
        print(json.dumps(s, ensure_ascii=False, indent=1))
        return 0
    if not s:
        return _die('서버 설정을 찾지 못했다 (~/.claude.json, ./.mcp.json, --config)')
    for n, c in sorted(s.items()):
        kind = 'http' if (c.get('type') in ('http', 'sse') or c.get('url')) else 'stdio'
        print('%-20s %-6s %s' % (n, kind, ' '.join([c.get('command') or c.get('url') or ''] +
                                                   list(c.get('args') or []))))
    return 0


def _index_rows(a, servers):
    names = [a.server] if a.server else sorted(servers)
    rows, errs = [], []
    for n in names:
        if n not in servers:
            errs.append('%s: 설정에 없음' % n)
            continue
        try:
            c = connect(n, servers[n], a.timeout)
            c.handshake()
            tools = c.list_tools()
            c.close()
        except Exception as e:
            errs.append('%s: %s' % (n, e))
            continue
        for t in tools:
            rows.append({'server': n, 'name': str(t.get('name')), 'desc': str(t.get('description') or ''),
                         'required': required_fields(t), 'chars': def_size(t)})
    return rows, errs


def cmd_index(a):
    servers = load_servers(a.config)
    if not servers:
        return _die('서버 설정을 찾지 못했다 (~/.claude.json, ./.mcp.json, --config)')
    rows, errs = _index_rows(a, servers)
    if a.search:
        k = a.search.lower()
        rows = [r for r in rows if k in (r['server'] + ' ' + r['name'] + ' ' + r['desc']).lower()]
    if a.json:
        print(json.dumps({'tools': rows, 'errors': errs}, ensure_ascii=False, indent=1))
        return 0
    for r in rows:
        first = r['desc'].strip().splitlines()[0] if r['desc'].strip() else ''
        print('%s.%s — %s | 필수: %s | ~%d토큰' % (r['server'], r['name'], first[:110],
                                                ','.join(r['required']) or '없음', est_tokens(r['chars'])))
    for e in errs:
        print('경고: ' + e, file=sys.stderr)
    if not rows:
        return _die('도구 0개 (--search 조건 포함) — 정상이 아닐 수 있다')
    return 0


def cmd_weigh(a):
    servers = load_servers(a.config)
    if not servers:
        return _die('서버 설정을 찾지 못했다 (~/.claude.json, ./.mcp.json, --config)')
    rows, errs = _index_rows(a, servers)
    per = {}
    for r in rows:
        p = per.setdefault(r['server'], {'tools': 0, 'chars': 0})
        p['tools'] += 1
        p['chars'] += r['chars']
    table = [{'server': k, 'tools': v['tools'], 'chars': v['chars'], 'est_tokens': est_tokens(v['chars'])}
             for k, v in per.items()]
    table.sort(key=lambda x: x['chars'], reverse=True)
    tot = sum(t['chars'] for t in table)
    if a.json:
        print(json.dumps({'servers': table, 'total_chars': tot, 'total_est_tokens': est_tokens(tot),
                          'errors': errs}, ensure_ascii=False, indent=1))
        return 0
    print('도구 정의 전체 ~%d토큰 (글자 %d / 3.2 추정)' % (est_tokens(tot), tot))
    print('%-20s %6s %10s %8s' % ('서버', '도구', '글자', '~토큰'))
    for t in table:
        print('%-20s %6d %10d %8d' % (t['server'], t['tools'], t['chars'], t['est_tokens']))
    print('\n※ 상한 비교: 도구 검색(tool search)이 켜져 있으면 세션 시작에 실리는 건 이름·서버 설명뿐이고\n'
          '  스키마는 쓰는 순간에 실린다. 이 표는 «모두 실렸을 때» 의 값이므로, 실제 비용은\n'
          '  Claude Code 에서 /context all 로 확인해 이 값과 대조할 것.')
    for e in errs:
        print('경고: ' + e, file=sys.stderr)
    return 0


def _text_of(result):
    if not isinstance(result, dict):
        return json.dumps(result, ensure_ascii=False)[:DEFAULT_MAX_CHARS]
    if result.get('structuredContent') is not None:
        return json.dumps(result['structuredContent'], ensure_ascii=False)
    parts = []
    for b in result.get('content') or []:
        if isinstance(b, dict) and b.get('type') == 'text':
            parts.append(str(b.get('text')))
        elif isinstance(b, dict):
            parts.append('[%s 생략]' % b.get('type'))
    return '\n'.join(parts)


def cmd_call(a):
    servers = load_servers(a.config)
    if a.server not in servers:
        return _die('서버 없음: %s (있는 것: %s)' % (a.server, ', '.join(sorted(servers)) or '없음'))
    try:
        argv = json.loads(a.json_args) if a.json_args else {}
    except Exception:
        return _die('--json-args 가 JSON 이 아니다')
    if not isinstance(argv, dict):
        return _die('--json-args 는 객체여야 한다')
    c = None
    try:
        c = connect(a.server, servers[a.server], a.timeout)
        c.handshake()
        res = c.call(a.tool, argv)
    except Exception as e:
        return _die('%s.%s 호출 실패: %s' % (a.server, a.tool, e))
    finally:
        if c is not None:
            c.close()
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    text = _text_of(res)
    is_err = bool(isinstance(res, dict) and res.get('isError'))
    limit = a.max_chars if a.max_chars is not None else (DEFAULT_MAX_CHARS if sys.stdout.isatty() else 0)
    if limit and len(text) > limit:
        orig = len(text)
        text = text[:limit] + '\n…(+%d자 잘림, 전체 %d자, --max-chars)' % (orig - limit, orig)
    print(text)
    if is_err:
        print('오류: 도구가 isError 로 응답했다', file=sys.stderr)
        return 1
    return 0


def _common(p):
    """전역 옵션을 하위 명령 뒤에도 쓸 수 있게 — 앞/뒤 어느 쪽이든 마지막 값이 이긴다."""
    p.add_argument('--config', default=argparse.SUPPRESS,
                   help='MCP 설정 파일 (기본: ~/.claude.json + ./.mcp.json)')
    p.add_argument('--timeout', type=float, default=argparse.SUPPRESS)
    p.add_argument('--json', action='store_true', default=argparse.SUPPRESS)


def main(argv=None):
    ap = argparse.ArgumentParser(description='MCP 서버를 CLI 로 쓰는 stdio 클라이언트')
    ap.add_argument('--config', help='MCP 설정 파일 (기본: ~/.claude.json + ./.mcp.json)')
    ap.add_argument('--timeout', type=float, default=DEFAULT_TIMEOUT)
    ap.add_argument('--json', action='store_true')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('servers'); _common(p)
    p = sub.add_parser('index'); _common(p)
    p.add_argument('--server')
    p.add_argument('--search')
    p = sub.add_parser('weigh'); _common(p)
    p.add_argument('--server')
    p = sub.add_parser('call'); _common(p)
    p.add_argument('server')
    p.add_argument('tool')
    p.add_argument('--json-args', default='')
    p.add_argument('--max-chars', type=int, default=None,
                   help='결과 글자 상한 (기본: 터미널 %d자, 파이프면 무제한)' % DEFAULT_MAX_CHARS)
    a = ap.parse_args(argv)
    fn = {'servers': cmd_servers, 'index': cmd_index, 'weigh': cmd_weigh, 'call': cmd_call}[a.cmd]
    try:
        return fn(a)
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        return 0
    except Exception as e:
        return _die('%s: %s' % (type(e).__name__, e))


if __name__ == '__main__':
    sys.exit(main())
