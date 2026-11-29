"""새 도구 두 개의 테스트 — `python -I -m unittest` 로 돈다(저장소 규칙과 같게).

mcp-cli 는 실제 프로세스를 띄워 stdio JSON-RPC 를 주고받는다(가짜 서버 사용).
turn_budget 은 고정 fixture 세션 파일을 읽어 집계 값과 «사용자 글 미출력» 을 확인한다.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CLI = os.path.join(ROOT, 'bin', 'mcp-cli.py')
STUB = os.path.join(HERE, 'stub_mcp_server.py')
TURN = os.path.join(ROOT, 'tools', 'turn_budget.py')
FIXTURE_DIR = os.path.join(HERE, 'fixtures')


def run(args, cwd=None):
    p = subprocess.run([sys.executable] + args, capture_output=True, text=True,
                       encoding='utf-8', errors='replace', cwd=cwd)
    return p.stdout, p.stderr, p.returncode


class McpCli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.cfg = os.path.join(cls.tmp, 'mcp.json')
        with open(cls.cfg, 'w', encoding='utf-8') as f:
            json.dump({'mcpServers': {'stub': {'command': sys.executable, 'args': [STUB]}}}, f)

    def cli(self, *a):
        return run([CLI, '--config', self.cfg] + list(a))

    def test_servers_lists_stdio(self):
        out, err, rc = self.cli('servers')
        self.assertEqual(rc, 0, err)
        self.assertIn('stub', out)
        self.assertIn('stdio', out)

    def test_index_follows_cursor_pagination(self):
        out, err, rc = self.cli('index')
        self.assertEqual(rc, 0, err)
        for name in ('stub.echo', 'stub.add', 'stub.big'):   # big 은 2페이지에 있다
            self.assertIn(name, out)

    def test_index_search_filters(self):
        out, err, rc = self.cli('index', '--search', 'add')
        self.assertEqual(rc, 0, err)
        self.assertIn('stub.add', out)
        self.assertNotIn('stub.echo', out)

    def test_weigh_counts_all_tools(self):
        out, err, rc = self.cli('weigh', '--json')
        self.assertEqual(rc, 0, err)
        j = json.loads(out)
        self.assertEqual(j['servers'][0]['tools'], 3)
        self.assertGreater(j['total_chars'], 0)

    def test_call_returns_text_and_skips_non_text(self):
        out, err, rc = self.cli('call', 'stub', 'add', '--json-args', '{"a":2,"b":3}')
        self.assertEqual(rc, 0, err)
        self.assertIn('5', out)
        self.assertIn('[image 생략]', out)

    def test_call_truncates_with_notice_never_silently(self):
        out, err, rc = self.cli('call', 'stub', 'big', '--json-args', '{"n":100}', '--max-chars', '20')
        self.assertEqual(rc, 0, err)
        self.assertIn('자 잘림', out)
        self.assertIn('전체 100자', out)

    def test_call_error_exit_codes(self):
        out, err, rc = self.cli('call', 'stub', 'nope')
        self.assertEqual(rc, 2)
        out, err, rc = self.cli('call', 'stub', 'echo', '--json-args', '{}')
        self.assertEqual(rc, 1)          # 도구가 isError 로 응답

    def test_bad_json_args_rejected(self):
        out, err, rc = self.cli('call', 'stub', 'echo', '--json-args', '{oops')
        self.assertEqual(rc, 2)

    def test_missing_server_is_an_error_not_silence(self):
        out, err, rc = self.cli('call', 'ghost', 'x')
        self.assertEqual(rc, 2)
        self.assertIn('서버 없음', err)


class TurnBudget(unittest.TestCase):
    def test_aggregates_and_excludes_sidechain(self):
        out, err, rc = run([TURN, '--dir', FIXTURE_DIR, '--days', '36500', '--json'])
        self.assertEqual(rc, 0, err)
        j = json.loads(out)
        s = j['summary']
        # fixture: 1턴 4호출(300+40000+35000+120), 2턴 2호출(240+5000), 서브에이전트 9000자는 제외
        self.assertEqual(s['tool_calls'], 6)
        self.assertEqual(s['result_chars'], 80660)
        self.assertEqual(s['intermediate_chars'], 75540)
        self.assertEqual(s['compactions'], 1)

    def test_never_prints_user_text(self):
        out, err, rc = run([TURN, '--dir', FIXTURE_DIR, '--days', '36500'])
        self.assertEqual(rc, 0, err)
        self.assertNotIn('find and fix', out)
        self.assertNotIn('run tests', out)
        self.assertIn('관찰이지 절감액이 아니다', out)

    def test_empty_dir_is_an_error(self):
        tmp = tempfile.mkdtemp()
        out, err, rc = run([TURN, '--dir', tmp])
        self.assertEqual(rc, 2)
        self.assertIn('분석 대상 없음', err)


if __name__ == '__main__':
    unittest.main()
