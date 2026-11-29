#!/usr/bin/env python3
"""같은 일을 «MCP 직접 호출» 과 «CLI+코드 실행» 으로 해 보고 문맥에 실리는 글자를 비교한다.

    python tests/demo_compare.py

시나리오: 받은편지함에서 안 읽은 메일 수와 발신자별 건수를 뽑는다.
- A(직접 호출): search 결과 전체가 모델 문맥으로 들어온다 → 모델이 세어야 한다.
- B(코드 실행): 셸 안에서 파이프로 세고, 모델에는 집계 결과만 돌려준다.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CLI = os.path.join(ROOT, 'bin', 'mcp-cli.py')
CFG = os.path.join(HERE, 'demo.mcp.json')


def sh(args, shell_pipe=False):
    p = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', shell=shell_pipe)
    return p.stdout, p.stderr, p.returncode


def main():
    with open(CFG, 'w', encoding='utf-8') as f:
        json.dump({'mcpServers': {'mail': {'command': sys.executable,
                                           'args': [os.path.join(HERE, 'demo_mail_server.py')]}}}, f)

    out_weigh, _, _ = sh([sys.executable, CLI, '--config', CFG, 'weigh'])
    out_a, err_a, rc_a = sh([sys.executable, CLI, '--config', CFG, 'call', 'mail', 'search',
                             '--json-args', '{"q":"*"}', '--max-chars', '100000000'])

    # B: 한 번의 셸 호출 안에서 검색 → 집계. 모델은 마지막 한 줄만 본다.
    py = (
        'import sys,json,collections\n'
        'd=json.load(sys.stdin)\n'
        'c=collections.Counter(m["from"] for m in d)\n'
        'print(json.dumps({"total":len(d),"unread":sum(1 for m in d if m["unread"]),'
        '"by_sender_top3":c.most_common(3)},ensure_ascii=False))\n'
    )
    cmd = '"%s" "%s" --config "%s" call mail search --json-args \'{"q":"*"}\' | "%s" -c %s' % (
        sys.executable, CLI, CFG, sys.executable, shlex_quote(py))
    out_b, err_b, rc_b = sh(cmd, shell_pipe=True)

    a_chars = len(out_a)
    b_chars = len(out_b.strip())
    print('== A) MCP 직접 호출 — 결과 전체가 문맥으로 ==')
    print('   글자 %d (~%d토큰) · exit %d' % (a_chars, round(a_chars / 3.2), rc_a))
    print('   앞부분: %s...' % out_a[:90].replace('\n', ' '))
    print('== B) CLI + 코드 실행 — 집계만 문맥으로 ==')
    print('   글자 %d (~%d토큰) · exit %d' % (b_chars, round(b_chars / 3.2), rc_b))
    print('   출력: %s' % out_b.strip())
    print('== 차이 ==')
    print('   %d자 → %d자 (%.1f%% 감소, ~%d토큰 절약 · 세션마다 반복되는 값은 아님)' % (
        a_chars, b_chars, 100 * (1 - b_chars / max(a_chars, 1)), round((a_chars - b_chars) / 3.2)))
    print('   (A 는 정의 스키마 적재분을 더해야 실제 비용이 된다 — 위 weigh 참고)')
    print(out_weigh.splitlines()[0] if out_weigh else '')
    if err_a.strip():
        print('stderr(A): ' + err_a.strip()[:200], file=sys.stderr)
    if err_b.strip():
        print('stderr(B): ' + err_b.strip()[:200], file=sys.stderr)


def shlex_quote(s):
    return "'" + s.replace("'", "'\"'\"'") + "'"


if __name__ == '__main__':
    main()
