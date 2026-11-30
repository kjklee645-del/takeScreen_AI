"""AI에게 묻기: sends a screenshot to the local ollama server (vision model) and streams the answer."""
import base64
import json
import threading
import urllib.error
import urllib.request

import gi
gi.require_version('Gtk', '4.0')
from gi.repository import GLib, Gtk  # noqa: E402

URL, MODEL = 'http://localhost:11434/api/chat', 'gemma4:12b'
PRESETS = {'설명': '이 화면을 설명해줘', '번역': '화면의 글자를 한국어로 번역해줘',
           '에러 원인': '화면에 보이는 에러의 원인과 해결 방법을 알려줘'}


def request_body(question, png):
    return json.dumps({'model': MODEL, 'stream': True, 'messages': [
        {'role': 'user', 'content': question, 'images': [base64.b64encode(png).decode()]}]}).encode()


def chunk_text(line):
    """Text piece of one ollama stream line (one JSON object per line); raises on an error line."""
    d = json.loads(line)
    if 'error' in d:
        raise RuntimeError(d['error'])
    return d.get('message', {}).get('content', '')


def ask(question, png, on_text):
    """Blocking: call from a thread. on_text(piece) per streamed chunk."""
    req = urllib.request.Request(URL, request_body(question, png), {'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=300) as r:  # first token can be slow while the model loads
        for line in r:
            if line.strip():
                on_text(chunk_text(line))


def error_text(e):
    if isinstance(e, urllib.error.HTTPError):  # ollama puts the reason (e.g. model not found) in the body
        try:
            return f'ollama 오류: {json.loads(e.read())["error"]}'
        except Exception:
            return f'ollama 오류: HTTP {e.code}'
    if isinstance(e, urllib.error.URLError):
        return 'ollama에 연결할 수 없습니다. `ollama serve`가 실행 중인지 확인하세요'
    return f'오류: {e}'


class AskWindow(Gtk.Window):
    def __init__(self, parent, path):
        super().__init__(title='AI에게 묻기', transient_for=parent, default_width=560, default_height=480)
        with open(path, 'rb') as f:  # read now: Preview deletes the temp file when it closes
            self.png = f.read()
        self.entry = Gtk.Entry(text=PRESETS['설명'], hexpand=True)
        self.entry.connect('activate', self.send)
        self.send_btn = Gtk.Button(label='묻기')
        self.send_btn.add_css_class('suggested-action')
        self.send_btn.connect('clicked', self.send)
        presets = Gtk.Box(spacing=6)
        for name, q in PRESETS.items():
            b = Gtk.Button(label=name)
            b.connect('clicked', lambda b, q=q: (self.entry.set_text(q), self.send()))
            presets.append(b)
        row = Gtk.Box(spacing=6)
        row.append(self.entry)
        row.append(self.send_btn)
        self.view = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR, cursor_visible=False)
        scroll = Gtk.ScrolledWindow(child=self.view, vexpand=True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10, margin_bottom=10,
                      margin_start=10, margin_end=10)
        for w in (presets, row, scroll):
            box.append(w)
        self.set_child(box)
        self.present()

    def send(self, *_):
        if not self.send_btn.get_sensitive():  # one question at a time
            return
        self.send_btn.set_sensitive(False)
        self.view.get_buffer().set_text('생각 중…')
        self.first = True
        threading.Thread(target=self.run, args=(self.entry.get_text().strip() or PRESETS['설명'],),
                         daemon=True).start()

    def run(self, question):
        try:
            ask(question, self.png, lambda t: GLib.idle_add(self.append, t))
        except Exception as e:
            GLib.idle_add(self.show_error, error_text(e))
        GLib.idle_add(self.send_btn.set_sensitive, True)

    def append(self, text):
        buf = self.view.get_buffer()
        if self.first:  # replace the "생각 중…" placeholder
            buf.set_text('')
            self.first = False
        buf.insert(buf.get_end_iter(), text)

    def show_error(self, text):
        self.view.get_buffer().set_text(text)
