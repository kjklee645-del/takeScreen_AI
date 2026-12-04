import base64, json
from ai import chunk_text, error_text, is_chat_vision, request_body
import urllib.error

b = json.loads(request_body('뭐야?', b'\x89PNG'))
assert b['model'] == 'gemma4:12b' and json.loads(request_body('a', b'', 'qwen3.6:35b'))['model'] == 'qwen3.6:35b' and b['stream'] is True
assert b['messages'] == [{'role': 'user', 'content': '뭐야?', 'images': [base64.b64encode(b'\x89PNG').decode()]}]
assert chunk_text('{"message":{"role":"assistant","content":"안녕"},"done":false}\n'.encode()) == '안녕'
assert chunk_text(b'{"done":true}') == ''
try:
    chunk_text(b'{"error":"model not found"}')
    assert False
except RuntimeError as e:
    assert str(e) == 'model not found'
assert '연결할 수 없습니다' in error_text(urllib.error.URLError('refused'))
assert is_chat_vision(['completion', 'vision']) and not is_chat_vision(['embedding', 'vision'])
assert not is_chat_vision(['completion', 'tools'])
print('ok')
