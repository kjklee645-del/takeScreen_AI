import base64, json
from ai import chunk_text, error_text, request_body
import urllib.error

b = json.loads(request_body('뭐야?', b'\x89PNG'))
assert b['model'] == 'gemma4:12b' and b['stream'] is True
assert b['messages'] == [{'role': 'user', 'content': '뭐야?', 'images': [base64.b64encode(b'\x89PNG').decode()]}]
assert chunk_text('{"message":{"role":"assistant","content":"안녕"},"done":false}\n'.encode()) == '안녕'
assert chunk_text(b'{"done":true}') == ''
try:
    chunk_text(b'{"error":"model not found"}')
    assert False
except RuntimeError as e:
    assert str(e) == 'model not found'
assert '연결할 수 없습니다' in error_text(urllib.error.URLError('refused'))
print('ok')
