#!/usr/bin/env python3
"""takeScreen: screenshot / screen recording (full screen, one window, or a region).
Linux GNOME Wayland: xdg-desktop-portal ScreenCast -> PipeWire -> GStreamer."""
import os
import shutil
import tempfile
import time

import gi

# the default ngl renderer draws big images/videos black on this NVIDIA (aarch64) GPU; GSK_RENDERER still overrides
os.environ.setdefault('GSK_RENDERER', 'gl')
gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('Gst', '1.0')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gst, Gtk

# after gi.require_version: these import Gtk/Gst too
import ai
import gifsave
import mosaic
import replay
import scrollshot
from config import read_config, write_config

Gst.init(None)
V = GLib.Variant
DEST, PATH = 'org.freedesktop.portal.Desktop', '/org/freedesktop/portal/desktop'
SCREENCAST = 'org.freedesktop.portal.ScreenCast'
MONITOR, WINDOW = 1, 2
MODES = ['전체 화면', '창', '영역']  # index 0/1/2
WINDOW_MODE, REGION_MODE = 1, 2


class Cancelled(Exception):
    pass


def crop_margins(w, h, rect=None):
    """videocrop (left, top, right, bottom) for frame w x h. rect=(x, y, rw, rh) in frame pixels, None = whole frame.
    Kept inside the frame and even-sized, because H.264 (I420) rejects odd sizes."""
    x, y, rw, rh = (int(v) for v in (rect or (0, 0, w, h)))
    x, y = max(0, min(x, w - 2)), max(0, min(y, h - 2))
    rw = max(2, min(rw, w - x)) // 2 * 2
    rh = max(2, min(rh, h - y)) // 2 * 2
    return x, y, w - x - rw, h - y - rh


SEE_THROUGH = bytes(range(255))  # every alpha below fully opaque


def alpha_bbox(pixels, w, h, stride):
    """(x, y, w, h) of the fully opaque part of RGBA bytes, None if nothing is opaque.
    GNOME window streams are bigger than the window: transparent padding plus a half-transparent shadow."""
    rows = [pixels[y * stride + 3:y * stride + w * 4:4] for y in range(h)]
    used = [y for y, a in enumerate(rows) if a.strip(SEE_THROUGH)]
    if not used:
        return None
    left = min(len(rows[y]) - len(rows[y].lstrip(SEE_THROUGH)) for y in used)
    right = max(len(rows[y].rstrip(SEE_THROUGH)) for y in used)
    return left, used[0], right - left, used[-1] + 1 - used[0]


def window_box(pix):
    return pix.get_has_alpha() and alpha_bbox(pix.get_pixels(), pix.get_width(), pix.get_height(),
                                              pix.get_rowstride()) or None


class Portal:
    """One ScreenCast session. Portal requests answer through a Request.Response signal, so we wait for it."""

    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.sender = self.bus.get_unique_name()[1:].replace('.', '_')
        self.n, self.session, self.fd, self.node = 0, None, None, None

    def _token(self):
        self.n += 1
        return f'takescreen{self.n}'

    def _request(self, method, sig, args, opts):
        token = self._token()
        box = {}
        sub = self.bus.signal_subscribe(DEST, 'org.freedesktop.portal.Request', 'Response',
                                        f'{PATH}/request/{self.sender}/{token}', None, Gio.DBusSignalFlags.NONE,
                                        lambda *a: box.setdefault('r', a[5].unpack()))
        try:
            self.bus.call_sync(DEST, PATH, SCREENCAST, method,
                               V(sig, (*args, {**opts, 'handle_token': V('s', token)})),
                               None, Gio.DBusCallFlags.NONE, -1, None)
            ctx = GLib.MainContext.default()
            while 'r' not in box:  # the portal dialog needs the main loop running
                ctx.iteration(True)
        finally:
            self.bus.signal_unsubscribe(sub)
        code, results = box['r']
        if code != 0:
            raise Cancelled()
        return results

    def open(self, source):
        """Shows the system picker; returns (pipewire fd, node id)."""
        self.close()
        self.session = self._request('CreateSession', '(a{sv})', (),
                                     {'session_handle_token': V('s', self._token())})['session_handle']
        opts = {'types': V('u', source), 'cursor_mode': V('u', 1)}  # 1 = hidden
        token = source == MONITOR and read_config('token')
        if source == MONITOR:  # remember the chosen screen: next time no picker (portal v4+)
            opts['persist_mode'] = V('u', 2)
        if token:
            opts['restore_token'] = V('s', token)
        self._request('SelectSources', '(oa{sv})', (self.session,), opts)
        started = self._request('Start', '(osa{sv})', (self.session, ''), {})
        if source == MONITOR and started.get('restore_token'):  # tokens are single-use: keep the new one
            write_config('token', started['restore_token'])
        self.node = started['streams'][0][0]
        res, fds = self.bus.call_with_unix_fd_list_sync(
            DEST, PATH, SCREENCAST, 'OpenPipeWireRemote', V('(oa{sv})', (self.session, {})),
            GLib.VariantType('(h)'), Gio.DBusCallFlags.NONE, -1, None, None)
        self.fd = fds.get(res.unpack()[0])
        return self.fd, self.node

    def close(self):
        if self.session:
            try:
                self.bus.call_sync(DEST, self.session, 'org.freedesktop.portal.Session', 'Close',
                                   None, None, Gio.DBusCallFlags.NONE, -1, None)
            except GLib.Error:
                pass  # GNOME already closed it (e.g. "stop sharing" in the top bar); nothing left to close
            self.session = None
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def source(fd, node):
    # keepalive-time: a still screen sends no frames, so repeat the last one every second
    return f'pipewiresrc fd={fd} path={node} do-timestamp=true keepalive-time=1000 always-copy=true'


def wait_eos(p, timeout=5):
    msg = p.get_bus().timed_pop_filtered(timeout * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    p.set_state(Gst.State.NULL)
    if msg is None:
        raise RuntimeError('시간 초과')
    if msg.type == Gst.MessageType.ERROR:
        raise RuntimeError(msg.parse_error()[0].message)


def grab(fd, node, path):
    """Saves one frame of the stream as PNG."""
    p = Gst.parse_launch(f'{source(fd, node)} num-buffers=1 ! videoconvert ! pngenc ! filesink name=out')
    p.get_by_name('out').props.location = path
    p.set_state(Gst.State.PLAYING)
    wait_eos(p)


def recorder(fd, node, path, rect):
    # shortcut: a window resized mid-recording changes the frame size and mp4mux stops; fine for now
    p = Gst.parse_launch(
        f'{source(fd, node)} ! videocrop name=crop ! videoconvert ! videorate ! '
        'video/x-raw,format=I420,framerate=30/1 ! x264enc tune=zerolatency speed-preset=veryfast ! '
        'mp4mux fragment-duration=1000 ! filesink name=out')  # fragmented: still playable if we crash
    p.get_by_name('out').props.location = path
    crop = p.get_by_name('crop')

    def on_caps(pad, info):  # frame size is known only once caps arrive
        ev = info.get_event()
        if ev.type == Gst.EventType.CAPS:
            s = ev.parse_caps().get_structure(0)
            crop.props.left, crop.props.top, crop.props.right, crop.props.bottom = \
                crop_margins(s.get_value('width'), s.get_value('height'), rect)
        return Gst.PadProbeReturn.OK

    crop.get_static_pad('sink').add_probe(Gst.PadProbeType.EVENT_DOWNSTREAM, on_caps)
    return p


def saved_folder():
    d = read_config('folder')
    return d if d and os.path.isdir(d) else None


def unique(path):
    """path, or path_2, path_3... if taken: two captures in the same second must not overwrite each other."""
    base, ext = os.path.splitext(path)
    n = 1
    while os.path.exists(path):
        n += 1
        path = f'{base}_{n}{ext}'
    return path


def out_path(folder, ext):
    d = saved_folder() or GLib.get_user_special_dir(folder) or GLib.get_home_dir()
    return unique(os.path.join(d, time.strftime(f'takeScreen_%Y%m%d_%H%M%S.{ext}')))


def wait(sec):
    """Lets the UI update (e.g. our window disappear) without returning to the main loop."""
    end, ctx = time.monotonic() + sec, GLib.MainContext.default()
    while time.monotonic() < end:
        ctx.iteration(False)
        time.sleep(0.01)


class Preview(Gtk.Window):
    """Shows a capture (png or mp4) with [저장] / [버리기]. Closing the window discards it."""

    def __init__(self, parent, path, folder, on_saved):
        # application: keeps takeScreen running while a preview is open, even if the main window is closed
        super().__init__(title='미리보기', transient_for=parent, application=parent.get_application(),
                         default_width=960, default_height=640)
        self.path, self.folder, self.on_saved = path, folder, on_saved
        if path.endswith('.mp4'):
            view = Gtk.Video.new_for_filename(path)
            view.set_autoplay(True)
        else:
            view = mosaic.Editor(path)  # drag = 모자이크; rewrites path, so save/copy get the redacted image
        view.set_vexpand(True)
        save, drop = Gtk.Button(label='저장'), Gtk.Button(label='버리기')
        save.add_css_class('suggested-action')
        save.connect('clicked', self.save)
        drop.connect('clicked', lambda b: self.close())
        self.connect('close-request', self.discard)
        row = Gtk.Box(spacing=6, halign=Gtk.Align.END)
        if not path.endswith('.mp4'):
            copy = Gtk.Button(label='복사')
            copy.connect('clicked', self.copy)
            row.append(view.undo_btn)
            row.append(copy)
            ask = Gtk.Button(label='AI에게 묻기')
            ask.connect('clicked', lambda b: ai.AskWindow(self, self.path))
            row.append(ask)
        else:
            gif = Gtk.Button(label='GIF로 저장')  # one GIF per preview: the button stays off after a click
            gif.connect('clicked', lambda b: (b.set_sensitive(False),
                                              gifsave.save_gif(self.path, out_path(self.folder, 'gif'), self.on_saved)))
            row.append(gif)
        row.append(drop)
        row.append(save)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10, margin_bottom=10,
                      margin_start=10, margin_end=10)
        box.append(view)
        box.append(row)
        self.set_child(box)
        self.present()

    def copy(self, _):
        # Wayland: the clipboard is served by this app, so pasting works only while takeScreen is open
        with open(self.path, "rb") as f:  # offer real image/png bytes; a bare texture has no MIME type other apps accept
            self.get_clipboard().set_content(Gdk.ContentProvider.new_for_bytes("image/png", GLib.Bytes.new(f.read())))
        self.on_saved('클립보드에 복사됨')

    def save(self, _):
        dest = out_path(self.folder, self.path.rsplit('.', 1)[1])
        try:
            shutil.move(self.path, dest)  # keeps the temp file if the move fails
        except OSError as e:
            return self.on_saved(f'저장 실패: {e}')
        self.path = None
        self.on_saved(f'저장됨: {dest}')
        self.close()

    def discard(self, _):
        if self.path:
            try:
                os.remove(self.path)
            except OSError:
                pass
            self.on_saved('버림')
        return False


class RegionPicker(Gtk.Window):
    """Full-screen frozen frame; drag a rectangle, Esc cancels. on_done(rect in image pixels or None)."""

    def __init__(self, image_path, on_done):
        super().__init__(title='영역 선택 (드래그, Esc 취소)')
        self.pix = GdkPixbuf.Pixbuf.new_from_file(image_path)
        self.on_done, self.rect, self.chosen = on_done, None, None
        self.area = Gtk.DrawingArea()
        self.area.set_draw_func(self.draw)
        self.area.set_cursor_from_name('crosshair')
        drag = Gtk.GestureDrag()
        drag.connect('drag-begin', lambda g, x, y: self.update(x, y, 0, 0))
        drag.connect('drag-update', lambda g, dx, dy: self.update(*g.get_start_point()[1:], dx, dy))
        drag.connect('drag-end', self.finish)
        self.area.add_controller(drag)
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', lambda c, k, *a: k == Gdk.KEY_Escape and self.done(None))
        self.add_controller(keys)
        self.connect('close-request', lambda w: self.on_done(self.chosen))  # Esc, drag or the window closed otherwise
        self.set_child(self.area)
        self.fullscreen()
        self.present()

    def update(self, x, y, dx, dy):
        self.rect = (min(x, x + dx), min(y, y + dy), abs(dx), abs(dy))
        self.area.queue_draw()

    def draw(self, area, cr, w, h):
        cr.save()
        cr.scale(w / self.pix.get_width(), h / self.pix.get_height())
        Gdk.cairo_set_source_pixbuf(cr, self.pix, 0, 0)
        cr.paint()
        cr.restore()
        cr.set_source_rgba(0, 0, 0, 0.35)  # dim everything outside the selection
        cr.rectangle(0, 0, w, h)
        if self.rect:
            cr.rectangle(*self.rect)
            cr.set_fill_rule(1)  # EVEN_ODD: the selection becomes a hole
        cr.fill()
        if self.rect:
            cr.set_source_rgb(1, 0.2, 0.2)
            cr.set_line_width(2)
            cr.rectangle(*self.rect)
            cr.stroke()

    def finish(self, *_):
        x, y, w, h = self.rect or (0, 0, 0, 0)
        if w < 5 or h < 5:  # a click, not a drag: let the user try again
            self.rect = None
            self.area.queue_draw()
            return
        s = self.pix.get_width() / self.area.get_width()  # widget -> image pixels (HiDPI / scaling)
        self.done((x * s, y * s, w * s, h * s))

    def done(self, rect):
        self.chosen = rect
        self.close()
        return True


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='dev.any.takeScreen')
        self.portal, self.rec, self.rec_path, self.scroll = Portal(), None, None, None
        self.replay, self.replay_portal = None, Portal()  # own session: shots and recordings keep working during replay
        # captures wait here until [저장]; private (0700) because they may show things the user mosaics out later
        self.tmp = tempfile.mkdtemp(prefix='takescreen_')
        self.frame = os.path.join(self.tmp, 'frame.png')  # one still frame: picks a region or finds the window

    def temp_path(self, ext):
        return unique(os.path.join(self.tmp, time.strftime(f'takeScreen_%Y%m%d_%H%M%S.{ext}')))

    def do_shutdown(self):
        if self.replay:
            self.stop_replay('')
        shutil.rmtree(self.tmp, ignore_errors=True)
        Gtk.Application.do_shutdown(self)

    def do_startup(self):
        Gtk.Application.do_startup(self)
        # exported on D-Bus, so the top bar menu (tray.py) can trigger them: shot(mode), record(mode), stop, scroll, replay
        for name, ptype in (('shot', 'i'), ('record', 'i'), ('stop', None), ('scroll', None),
                            ('replay', None), ('replay_save', None)):
            action = Gio.SimpleAction.new(name, ptype and GLib.VariantType(ptype))
            action.connect('activate', self.on_action)
            self.add_action(action)

    def on_action(self, action, param):
        if not hasattr(self, 'win'):
            self.activate()
        name = action.get_name()
        if name in ('replay', 'replay_save'):  # independent of scroll/record: replay has its own portal session
            return self.toggle_replay() if name == 'replay' else self.save_replay()
        if self.scroll:  # scroll capture running: any action ends it, like record's toggle
            return self.safely(self.stop_scroll)
        if name == 'stop':
            return self.rec and self.safely(self.stop_record)
        if self.rec:  # record acts as a toggle, so one shortcut both starts and stops
            return self.safely(self.stop_record) if name == 'record' else self.say('녹화 중입니다. 먼저 정지하세요')
        if self.busy():
            return
        if name == 'scroll':
            return self.safely(self.toggle_scroll)
        self.mode.set_selected(param.unpack())
        self.safely(self.shot if name == 'shot' else self.toggle_record)

    def busy(self):
        """A capture is waiting for the picker or a region: starting another would close its portal session."""
        if self.portal.session and not (self.rec or self.scroll):
            self.say('다른 캡처가 진행 중입니다. 끝날 때까지 기다리거나, 선택 화면이면 Esc로 취소하세요')
            return True
        return False

    def start(self, fn):
        self.busy() or self.safely(fn)

    def do_activate(self):
        if hasattr(self, 'win'):  # launched again while running: just show the window
            return self.win.present()
        self.win = Gtk.ApplicationWindow(application=self, title='takeScreen', resizable=False)
        self.win.connect('close-request', self.on_close)
        self.mode = Gtk.DropDown.new_from_strings(MODES)
        self.shot_btn = Gtk.Button(label='스크린샷')
        self.rec_btn = Gtk.Button(label='녹화')
        self.shot_btn.connect('clicked', lambda b: self.start(self.shot))
        self.rec_btn.connect('clicked', lambda b: self.safely(self.stop_record) if self.rec else self.start(self.toggle_record))
        self.scroll_btn = Gtk.Button(label='스크롤 캡처')
        self.scroll_btn.connect('clicked', lambda b: self.safely(self.stop_scroll) if self.scroll else self.start(self.toggle_scroll))
        self.dir_btn = Gtk.Button(label='저장 위치…')
        self.dir_btn.connect('clicked', self.choose_folder)
        self.status = Gtk.Label(label=f'저장 위치: {saved_folder() or "사진 / 비디오 폴더"}', wrap=True, selectable=True, xalign=0)
        row = Gtk.Box(spacing=6)
        for w in (self.mode, self.shot_btn, self.rec_btn, self.scroll_btn, self.dir_btn):
            row.append(w)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=10, margin_bottom=10,
                      margin_start=10, margin_end=10)
        box.append(row)
        box.append(self.status)
        self.win.set_child(box)
        self.win.present()

    def on_close(self, _):
        if self.rec or self.scroll:  # finish it into a preview instead of losing it with the app
            self.safely(self.stop_record if self.rec else self.stop_scroll)
            return True
        if self.busy():  # picker or region selection still open: its callback needs this window
            return True
        if self.replay:  # nobody could save it once the window is gone
            self.stop_replay('리플레이 꺼짐')
        del self.win  # open previews keep the app alive; a tray action builds a new window
        return False

    def choose_folder(self, _):
        dialog = Gtk.FileDialog(title='저장 위치')
        if saved_folder():
            dialog.set_initial_folder(Gio.File.new_for_path(saved_folder()))
        dialog.select_folder(self.win, None, lambda d, res: self.safely(self.set_folder, d, res))

    def set_folder(self, dialog, res):
        try:
            path = dialog.select_folder_finish(res).get_path()
        except GLib.Error:  # dialog closed without choosing
            return
        write_config('folder', path)
        self.say(f'저장 위치: {path}')

    def say(self, text):
        self.status.set_label(text)

    def safely(self, fn, *args):
        try:
            fn(*args)
        except Cancelled:
            self.say('취소됨')
            self.portal.close()
        except Exception as e:
            self.say(f'오류: {e}')
            self.portal.close()
        finally:
            self.win.set_visible(True)

    def open_and_grab(self, path):
        """Picker -> hide our window -> one frame to path. Returns (fd, node)."""
        mode = self.mode.get_selected()
        fd, node = self.portal.open(WINDOW if mode == WINDOW_MODE else MONITOR)
        self.win.set_visible(False)
        wait(0.5)  # let our window and the picker dialog vanish from the screen
        grab(fd, node, path)
        self.win.set_visible(True)
        return fd, node

    def pick_region(self, then):
        self.open_and_grab(self.frame)
        RegionPicker(self.frame, lambda rect: self.safely(then, self.frame, rect) if rect else self.safely(self.cancel))

    def cancel(self):
        raise Cancelled()

    def preview(self, path, folder):
        Preview(self.win, path, folder, self.say)

    def shot(self):
        path = self.temp_path('png')
        if self.mode.get_selected() == REGION_MODE:
            return self.pick_region(self.save_region)
        self.open_and_grab(path)
        self.portal.close()
        pix = GdkPixbuf.Pixbuf.new_from_file(path)
        box = window_box(pix)
        if box and box[2:] != (pix.get_width(), pix.get_height()):
            pix.new_subpixbuf(*box).savev(path, 'png', [], [])
        self.preview(path, GLib.UserDirectory.DIRECTORY_PICTURES)

    def save_region(self, frame, rect):
        self.portal.close()
        pix = GdkPixbuf.Pixbuf.new_from_file(frame)
        w, h = pix.get_width(), pix.get_height()
        l, t, r, b = crop_margins(w, h, rect)
        path = self.temp_path('png')
        pix.new_subpixbuf(l, t, w - l - r, h - t - b).savev(path, 'png', [], [])
        self.preview(path, GLib.UserDirectory.DIRECTORY_PICTURES)

    def toggle_record(self):
        if self.rec:
            return self.stop_record()
        if not Gst.ElementFactory.find('x264enc'):
            raise RuntimeError('MP4 인코더 없음 → sudo apt install gstreamer1.0-plugins-ugly')
        if self.mode.get_selected() == REGION_MODE:
            return self.pick_region(lambda frame, rect: self.start_record(rect))
        if self.mode.get_selected() == WINDOW_MODE:
            self.open_and_grab(self.frame)  # one frame tells where the window sits inside the padded stream
            return self.start_record(window_box(GdkPixbuf.Pixbuf.new_from_file(self.frame)))
        self.portal.open(MONITOR)
        self.start_record(None)

    def start_record(self, rect):
        self.rec_path = self.temp_path('mp4')
        self.rec = recorder(self.portal.fd, self.portal.node, self.rec_path, rect)
        bus = self.rec.get_bus()
        bus.add_signal_watch()
        bus.connect('message::error', lambda b, m: self.safely(self.fail_record, m.parse_error()[0].message))
        self.rec.set_state(Gst.State.PLAYING)
        self.rec_btn.set_label('■ 정지')
        self.shot_btn.set_sensitive(False)
        self.scroll_btn.set_sensitive(False)
        self.say('녹화 중…')

    def stop_record(self):
        p, self.rec = self.rec, None
        self.reset_buttons()
        p.get_bus().remove_signal_watch()
        p.send_event(Gst.Event.new_eos())  # mp4mux finishes the file on EOS
        self.say('녹화 마무리 중…')
        path, end = self.rec_path, time.monotonic() + 60  # the encoder may still be working through a backlog

        def check():  # polled, not waited for: the window stays responsive meanwhile
            msg = p.get_bus().pop_filtered(Gst.MessageType.EOS | Gst.MessageType.ERROR)
            if msg is None and time.monotonic() < end:
                return True
            p.set_state(Gst.State.NULL)
            self.portal.close()  # open until now, so busy() holds off new captures and closing the window
            self.say('녹화 끝' if msg and msg.type == Gst.MessageType.EOS else '녹화 마무리 실패: 지금까지 녹화분을 띄웠습니다')
            self.preview(path, GLib.UserDirectory.DIRECTORY_VIDEOS)  # fragmented mp4: even an unfinished file plays
            return False
        GLib.timeout_add(100, check)

    def fail_record(self, message):
        p, self.rec = self.rec, None
        self.reset_buttons()
        if p:
            p.set_state(Gst.State.NULL)
        self.preview(self.rec_path, GLib.UserDirectory.DIRECTORY_VIDEOS)  # fragmented mp4: what we have still plays
        raise RuntimeError(f'녹화 중단 ({message}). 지금까지 녹화분을 미리보기로 띄웠습니다')

    def reset_buttons(self):
        self.rec_btn.set_label('녹화')
        self.scroll_btn.set_label('스크롤 캡처')
        for b in (self.shot_btn, self.rec_btn, self.scroll_btn):
            b.set_sensitive(True)

    def toggle_scroll(self):
        if self.scroll:
            return self.stop_scroll()
        self.pick_region(self.start_scroll)  # always a region: the part that scrolls, without fixed bars around it

    def start_scroll(self, frame, rect):
        pix = GdkPixbuf.Pixbuf.new_from_file(frame)
        margins = crop_margins(pix.get_width(), pix.get_height(), rect)
        self.scroll = scrollshot.Sampler(source(self.portal.fd, self.portal.node), margins)
        self.scroll_btn.set_label('■ 정지')
        self.shot_btn.set_sensitive(False)
        self.rec_btn.set_sensitive(False)
        self.say('스크롤 캡처 중… 고른 영역 위에서 마우스 휠을 한 칸씩 천천히 내리고(한 번에 화면 절반 이하), 끝까지 가면 [■ 정지]')

    def stop_scroll(self):
        s, self.scroll = self.scroll, None
        self.reset_buttons()
        path = self.temp_path('png')
        s.stop(path, lambda misses, err: self.safely(self.scroll_saved, path, misses, err))
        self.say('긴 이미지 저장 중…')

    def scroll_saved(self, path, misses, err):
        self.portal.close()  # open until now, so busy() holds off new captures and closing the window
        if err:
            raise RuntimeError(f'저장 실패: {err}')
        self.preview(path, GLib.UserDirectory.DIRECTORY_PICTURES)
        self.say(f'겹침을 못 찾은 프레임 {misses}개는 건너뜀 (더 천천히 스크롤하세요)' if misses else '스크롤 캡처 끝')

    # replay errors are handled here, not by safely(): its portal.close() would end a normal recording
    def toggle_replay(self):
        if self.replay:
            return self.stop_replay('리플레이 꺼짐')
        try:
            src = source(*self.replay_portal.open(MONITOR))
            self.replay = replay.Replay(src, lambda m: self.stop_replay(f'리플레이 중단: {m}'))
        except Exception as e:
            self.replay_portal.close()
            return self.say('취소됨' if isinstance(e, Cancelled) else f'오류: {e}')
        self.say(f'리플레이 켜짐: 최근 {replay.PART_SEC * (replay.KEEP - 1)}초를 계속 기록 중')

    def stop_replay(self, text):
        self.replay.stop()
        self.replay = None
        self.replay_portal.close()
        self.say(text)

    def save_replay(self):
        if not self.replay:
            return self.say('리플레이가 꺼져 있습니다')
        self.say('리플레이 저장 중…')
        self.replay.save(self.write_replay)

    def write_replay(self, parts):
        path = self.temp_path('mp4')
        try:
            wait_eos(replay.concat(parts, path), 30)  # remux only: well under a second
        except RuntimeError as e:
            return self.say(f'리플레이 저장 실패: {e}')
        self.say('리플레이 저장됨')
        self.preview(path, GLib.UserDirectory.DIRECTORY_VIDEOS)


if __name__ == '__main__':
    App().run()
