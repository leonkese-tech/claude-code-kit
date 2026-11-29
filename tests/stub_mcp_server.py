#!/usr/bin/env python3
"""테스트용 가짜 MCP 서버 (stdio, newline-delimited JSON-RPC).

도구 3개: echo(필수 text), add(필수 a,b), big(선택 n — n자 텍스트 반환).
tools/list 는 nextCursor 로 두 페이지에 나눠 준다(페이지 처리 확인용).
"""
import json
import sys

TOOLS = [
    {'name': 'echo', 'description': 'Echo the text back.\nSecond line is ignored by index.',
     'inputSchema': {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text']}},
    {'name': 'add', 'description': 'Add two integers.',
     'inputSchema': {'type': 'object', 'properties': {'a': {'type': 'integer'}, 'b': {'type': 'integer'}},
                     'required': ['a', 'b']}},
    {'name': 'big', 'description': 'Return n characters of filler.',
     'inputSchema': {'type': 'object', 'properties': {'n': {'type': 'integer'}}}},
]


def send(o):
    sys.stdout.write(json.dumps(o, ensure_ascii=False) + '\n')
    sys.stdout.flush()


def main():
    page = 0
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except Exception:
            continue
        method = m.get('method')
        rid = m.get('id')
        if method == 'initialize':
            send({'jsonrpc': '2.0', 'id': rid,
                  'result': {'protocolVersion': '2025-06-18',
                             'capabilities': {'tools': {}},
                             'serverInfo': {'name': 'stub', 'version': '0'}}})
        elif method == 'notifications/initialized':
            pass
        elif method == 'tools/list':
            cur = (m.get('params') or {}).get('cursor')
            if not cur:
                send({'jsonrpc': '2.0', 'id': rid, 'result': {'tools': TOOLS[:2], 'nextCursor': 'p2'}})
            else:
                send({'jsonrpc': '2.0', 'id': rid, 'result': {'tools': TOOLS[2:]}})
        elif method == 'tools/call':
            p = m.get('params') or {}
            name = p.get('name')
            a = p.get('arguments') or {}
            if name == 'echo':
                if 'text' not in a:
                    send({'jsonrpc': '2.0', 'id': rid,
                          'result': {'content': [{'type': 'text', 'text': 'text is required'}], 'isError': True}})
                else:
                    send({'jsonrpc': '2.0', 'id': rid,
                          'result': {'content': [{'type': 'text', 'text': str(a['text'])}]}})
            elif name == 'add':
                send({'jsonrpc': '2.0', 'id': rid,
                      'result': {'content': [{'type': 'text', 'text': str(int(a.get('a', 0)) + int(a.get('b', 0)))},
                                             {'type': 'image', 'data': 'x'}]}})
            elif name == 'big':
                send({'jsonrpc': '2.0', 'id': rid,
                      'result': {'content': [{'type': 'text', 'text': 'x' * int(a.get('n', 10))}]}})
            else:
                send({'jsonrpc': '2.0', 'id': rid,
                      'error': {'code': -32601, 'message': 'unknown tool'}})
        else:
            if rid is not None:
                send({'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32601, 'message': 'unknown method'}})


if __name__ == '__main__':
    main()
