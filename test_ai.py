import base64, json
from ai import chunk_text, error_text, is_chat_vision, request_body, user_message
import urllib.error

msgs = [user_message('뭐야?', b'\x89PNG'), {'role': 'assistant', 'content': '창'}, user_message('더 자세히')]
b = json.loads(request_body(msgs))
assert b['model'] == 'gemma4:12b' and json.loads(request_body([], 'qwen3.6:35b'))['model'] == 'qwen3.6:35b' and b['stream'] is True and b['think'] is False and json.loads(request_body([], think=True))['think'] is True
assert b['messages'] == [{'role': 'user', 'content': '뭐야?', 'images': [base64.b64encode(b'\x89PNG').decode()]},
                         {'role': 'assistant', 'content': '창'}, {'role': 'user', 'content': '더 자세히'}]  # image only once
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
# conversation history: a failed question is dropped, a stopped answer is kept as far as it got
import os, tempfile
from ai import AskWindow
png = os.path.join(tempfile.mkdtemp(), 'a.png')
open(png, 'wb').write(b'\x89PNG')
w = AskWindow(None, png)
w.messages.append(user_message('q1', w.png))
w.answer = 'a1'
w.finish(None)
w.messages.append(user_message('q2'))
w.finish('ollama 오류: boom')
assert [m['role'] for m in w.messages] == ['user', 'assistant'] and w.messages[1]['content'] == 'a1'
w.messages.append(user_message('q3'))
w.answer, w.stop = 'half', True
w.finish(None)
assert [m['content'] for m in w.messages] == ['q1', 'a1', 'q3', 'half'] and not w.busy
buf = w.view.get_buffer()
assert '[ollama 오류: boom]' in buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
w.destroy()
print('ok')
