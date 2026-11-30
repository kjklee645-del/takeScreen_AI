"""리플레이 (instant replay): records the screen nonstop in short mp4 parts and keeps only the newest ones,
so the last ~30 s can be saved at any moment."""
import os
import shutil
import tempfile

from gi.repository import Gst

PART_SEC, KEEP = 5, 7  # 6 full parts + the one cut short by save = 30-35 s


def keep_newest(parts, n=KEEP):
    """Drops (and returns) the oldest parts beyond n."""
    old = parts[:-n] if len(parts) > n else []
    del parts[:len(old)]
    return old


class Replay:
    def __init__(self, src, on_error):
        self.parts, self.on_closed = [], None
        # key-int-max: splitmuxsink can only cut at a keyframe, so one every second keeps parts near PART_SEC
        self.p = Gst.parse_launch(
            f'{src} ! videoconvert ! videorate ! video/x-raw,format=I420,framerate=30/1 ! '
            'x264enc tune=zerolatency speed-preset=veryfast key-int-max=30 ! '
            f'splitmuxsink name=sink max-size-time={PART_SEC * Gst.SECOND}')
        self.sink = self.p.get_by_name('sink')
        self.dir = tempfile.mkdtemp(prefix='takescreen_replay_')
        self.sink.props.location = os.path.join(self.dir, '%06d.mp4')  # no max-files: it would reuse names; we delete ourselves
        bus = self.p.get_bus()
        bus.add_signal_watch()
        bus.connect('message::element', self.on_message)
        bus.connect('message::error', lambda b, m: on_error(m.parse_error()[0].message))
        self.p.set_state(Gst.State.PLAYING)

    def on_message(self, bus, msg):
        s = msg.get_structure()
        if s.get_name() != 'splitmuxsink-fragment-closed':
            return
        self.parts.append(s.get_string('location'))
        for old in keep_newest(self.parts):
            os.remove(old)
        if self.on_closed:
            done, self.on_closed = self.on_closed, None
            done(list(self.parts))

    def save(self, done):
        """Closes the current part early, then calls done(parts, oldest first) from the main loop."""
        self.on_closed = done
        self.sink.emit('split-now')  # cuts at the next keyframe, at most 1 s away

    def stop(self):
        self.p.get_bus().remove_signal_watch()
        self.p.set_state(Gst.State.NULL)
        shutil.rmtree(self.dir, ignore_errors=True)


def concat(parts, path):
    """Joins the parts into one mp4 without re-encoding; returns the running pipeline (wait for EOS)."""
    # caps filter: else gst-launch asks mp4mux for an audio pad, as concat's caps are still unknown
    p = Gst.parse_launch('concat name=c ! video/x-h264 ! mp4mux ! filesink name=out')
    p.get_by_name('out').props.location = path
    c = p.get_by_name('c')
    for x in parts:  # linked by hand: gst-launch syntax can't link qtdemux's late pad to a concat request pad
        src, demux = Gst.ElementFactory.make('filesrc'), Gst.ElementFactory.make('qtdemux')
        src.props.location = x
        p.add(src)
        p.add(demux)
        src.link(demux)
        pad = c.request_pad_simple('sink_%u')  # requested now, so concat keeps the parts' order
        demux.connect('pad-added', lambda d, out, pad=pad: out.link(pad))
    p.set_state(Gst.State.PLAYING)
    return p
