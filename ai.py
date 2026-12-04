"""AI에게 묻기: sends a screenshot to the local ollama server (vision model) and streams the answer."""
import base64
import json
import threading
import urllib.error
import urllib.request

import gi
gi.require_version('Gtk', '4.0')
from gi.repository import GLib, Gtk  # noqa: E402

from config import read_config, write_config  # noqa: E402

BASE = 'http://localhost:11434'
URL, DEFAULT_MODEL = BASE + '/api/chat', 'gemma4:12b'
PRESETS = {'설명': '이 화면을 설명해줘', '번역': '화면의 글자를 한국어로 번역해줘',
           '에러 원인': '화면에 보이는 에러의 원인과 해결 방법을 알려줘'}


def get_json(path, body=None):
    data = body and json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(BASE + path, data), timeout=10) as r:
        return json.load(r)


def is_chat_vision(caps):
    return 'vision' in caps and 'completion' in caps  # embedding models also report 'vision'


def vision_models():
    """Blocking: installed ollama models that can chat about an image."""
    names = [m['name'] for m in get_json('/api/tags')['models']]
    return [n for n in names if is_chat_vision(get_json('/api/show', {'model': n}).get('capabilities', []))]


def user_message(question, png=None):
    """png only on the first question: the model keeps seeing it through the history."""
    m = {'role': 'user', 'content': question}
    if png is not None:
        m['images'] = [base64.b64encode(png).decode()]
    return m


def request_body(messages, model=DEFAULT_MODEL, think=False):
    # think off by default: thinking models otherwise write ~700 hidden tokens first (first word 10 s -> 1 s on gemma4:12b)
    return json.dumps({'model': model, 'stream': True, 'think': think, 'messages': messages}).encode()


def preload(model):
    """Blocking: loads the model into memory (a chat with no messages), so the first question skips the load."""
    req = urllib.request.Request(URL, json.dumps({'model': model, 'stream': False}).encode())
    urllib.request.urlopen(req, timeout=300).close()


def chunk_text(line):
    """Text piece of one ollama stream line (one JSON object per line); raises on an error line."""
    d = json.loads(line)
    if 'error' in d:
        raise RuntimeError(d['error'])
    return d.get('message', {}).get('content', '')


def ask(messages, on_text, model=DEFAULT_MODEL, stop=lambda: False, think=False):
    """Blocking: call from a thread. on_text(piece) per streamed chunk. Returns early once stop() is true:
    closing the connection makes ollama stop generating."""
    req = urllib.request.Request(URL, request_body(messages, model, think), {'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=300) as r:  # first token can be slow while the model loads
        for line in r:
            if stop():
                return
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
    """A conversation about one screenshot: each question is sent with the earlier questions and answers."""

    def __init__(self, parent, path):
        # application: keeps takeScreen running while this window is open
        super().__init__(title='AI에게 묻기', transient_for=parent, application=parent and parent.get_application(),
                         default_width=560, default_height=480)
        with open(path, 'rb') as f:  # read now: Preview deletes the temp file when it closes
            self.png = f.read()
        self.messages, self.answer, self.busy, self.stop = [], '', False, False
        self.connect('close-request', lambda w: setattr(self, 'stop', True))  # don't keep the GPU busy for nobody
        self.entry = Gtk.Entry(text=PRESETS['설명'], hexpand=True)
        self.entry.connect('activate', self.send)
        self.send_btn = Gtk.Button(label='묻기')
        self.send_btn.add_css_class('suggested-action')
        self.send_btn.connect('clicked', lambda b: self.stop_answer() if self.busy else self.send())
        presets = Gtk.Box(spacing=6)
        for name, q in PRESETS.items():
            b = Gtk.Button(label=name)
            b.connect('clicked', lambda b, q=q: (self.entry.set_text(q), self.send()))
            presets.append(b)
        self.model = read_config('model') or DEFAULT_MODEL
        self.models = Gtk.StringList.new([self.model])
        self.picker = Gtk.DropDown(model=self.models, hexpand=True, halign=Gtk.Align.END,
                                   tooltip_text='비전 모델 고르기')
        self.picker.connect('notify::selected', self.pick)
        self.think = Gtk.CheckButton(label='깊게 생각', tooltip_text='더 따져 보고 답합니다. 느려집니다(첫 글자까지 10초 안팎)')
        presets.append(self.think)
        presets.append(self.picker)
        threading.Thread(target=self.load_models, daemon=True).start()
        row = Gtk.Box(spacing=6)
        row.append(self.entry)
        row.append(self.send_btn)
        self.view = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR, cursor_visible=False)
        buf = self.view.get_buffer()
        self.end = buf.create_mark(None, buf.get_end_iter(), False)  # right gravity: stays at the end for scrolling
        scroll = Gtk.ScrolledWindow(child=self.view, vexpand=True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10, margin_bottom=10,
                      margin_start=10, margin_end=10)
        for w in (presets, row, scroll):
            box.append(w)
        self.set_child(box)
        self.present()

    def send(self, *_):
        if self.busy:  # one question at a time; Enter or a preset must not stop the running answer
            return
        question = self.entry.get_text().strip() or PRESETS['설명']
        self.entry.set_text('')
        self.busy, self.stop = True, False
        self.send_btn.set_label('■ 중지')
        self.messages.append(user_message(question, None if self.messages else self.png))
        self.answer = ''
        self.append(f'{"" if len(self.messages) == 1 else chr(10) * 2}나: {question}\n\nAI: ')
        threading.Thread(target=self.run, args=(list(self.messages), self.model, self.think.get_active()),
                         daemon=True).start()

    def run(self, messages, model, think):
        try:
            ask(messages, lambda t: GLib.idle_add(self.append, t, True), model, lambda: self.stop, think)
            GLib.idle_add(self.finish, None)  # idle callbacks run in order: after every append
        except Exception as e:
            GLib.idle_add(self.finish, error_text(e))

    def load_models(self):
        try:
            names = vision_models()
        except Exception:
            return  # ollama down: keep the saved model; asking shows the connection error
        GLib.idle_add(self.fill_models, names)
        GLib.idle_add(self.warm_up)  # after fill_models: it may switch to an installed model

    def warm_up(self):
        threading.Thread(target=lambda m=self.model: self.quietly(preload, m), daemon=True).start()

    @staticmethod
    def quietly(fn, *args):
        try:
            fn(*args)
        except Exception:
            pass  # only a head start: a real question reports the error

    def stop_answer(self):
        self.stop = True
        self.send_btn.set_sensitive(False)  # until the stream notices and finish() runs

    def fill_models(self, names):
        if self.model not in names and names and not read_config('model'):
            self.model = names[0]  # default model not installed: use one that is, until the user picks
        if self.model not in names:
            names = [self.model] + names  # keep showing the saved one even if it was removed
        self.models.splice(0, self.models.get_n_items(), names)
        self.picker.set_selected(names.index(self.model))

    def pick(self, *_):
        item = self.picker.get_selected_item()
        if item and item.get_string() != self.model:
            self.model = item.get_string()
            write_config('model', self.model)
            self.warm_up()

    def append(self, text, answer=False):
        if answer:
            self.answer += text
        buf = self.view.get_buffer()
        buf.insert(buf.get_end_iter(), text)
        self.view.scroll_to_mark(self.end, 0, False, 0, 0)

    def finish(self, error):
        if error:  # forget the failed question, so the next one isn't sent after it
            self.messages.pop()
            self.append(f'\n[{error}]')
        else:  # a stopped answer stays in the history as far as it got
            self.messages.append({'role': 'assistant', 'content': self.answer})
            if self.stop:
                self.append(' [중지됨]')
        self.busy = False
        self.send_btn.set_label('묻기')
        self.send_btn.set_sensitive(True)
