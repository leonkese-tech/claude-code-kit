#!/usr/bin/env python3
"""데모용 가짜 «메일 검색» MCP 서버 — 실제처럼 큰 결과를 돌려준다.

도구: search(필수 q), get(필수 id), labels(인자 없음)
search 는 20건 × 본문 800자를 JSON 으로 돌려준다(약 16KB). 실제 메일 MCP 도구가
이 정도 크기를 흔히 돌려주므로 «중간 결과가 문맥을 먹는» 상황을 그대로 재현한다.
"""
import json
import sys

BODY = ('프로모션 안내 및 정기 결제 예정 안내. ' * 30)
MSGS = [{'id': 'm%02d' % i, 'from': 'sender%d@example.com' % i,
         'subject': 'subject %d' % i, 'date': '2026-11-%02d' % (i % 27 + 1),
         'unread': i % 3 == 0, 'body': BODY} for i in range(20)]

TOOLS = [
    {'name': 'search', 'description': 'Search mail by keyword. Returns full messages including bodies.',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}}, 'required': ['q']}},
    {'name': 'get', 'description': 'Get one message by id.',
     'inputSchema': {'type': 'object', 'properties': {'id': {'type': 'string'}}, 'required': ['id']}},
    {'name': 'labels', 'description': 'List labels.',
     'inputSchema': {'type': 'object', 'properties': {}}},
]


def send(o):
    sys.stdout.write(json.dumps(o, ensure_ascii=False) + '\n')
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except Exception:
            continue
        meth, rid = m.get('method'), m.get('id')
        if meth == 'initialize':
            send({'jsonrpc': '2.0', 'id': rid, 'result': {'protocolVersion': '2025-06-18',
                                                          'capabilities': {'tools': {}},
                                                          'serverInfo': {'name': 'demo-mail', 'version': '0'}}})
        elif meth == 'notifications/initialized':
            pass
        elif meth == 'tools/list':
            send({'jsonrpc': '2.0', 'id': rid, 'result': {'tools': TOOLS}})
        elif meth == 'tools/call':
            p = m.get('params') or {}
            name, a = p.get('name'), p.get('arguments') or {}
            if name == 'search':
                hit = [x for x in MSGS if str(a.get('q', '')) in (x['subject'] + x['body'] + x['from']) or a.get('q') == '*']
                send({'jsonrpc': '2.0', 'id': rid,
                      'result': {'content': [{'type': 'text', 'text': json.dumps(hit, ensure_ascii=False)}]}})
            elif name == 'get':
                hit = [x for x in MSGS if x['id'] == a.get('id')]
                send({'jsonrpc': '2.0', 'id': rid,
                      'result': {'content': [{'type': 'text', 'text': json.dumps(hit, ensure_ascii=False)}]}})
            elif name == 'labels':
                send({'jsonrpc': '2.0', 'id': rid,
                      'result': {'content': [{'type': 'text', 'text': json.dumps(['inbox', 'promo', 'work'])}]}})
            else:
                send({'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32601, 'message': 'unknown tool'}})
        elif rid is not None:
            send({'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32601, 'message': 'unknown method'}})


if __name__ == '__main__':
    main()
