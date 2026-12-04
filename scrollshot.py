"""Scroll capture (long screenshot): sample a region of the stream while the user scrolls down, stitch vertically."""
import threading
from collections import Counter

import gi
gi.require_version('Gst', '1.0')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import GdkPixbuf, GLib, Gst

MIN_OVERLAP = 8  # rows a new frame must share with the previous one to count as a match
SCROLLBAR = 24  # px at the right edge left out of the comparison: the scrollbar thumb moves with the content
SAME = 0.7  # share of overlapping rows that must be identical: scrollbar thumb, caret, hover highlight change between frames


def find_scroll(prev, new):
    """Rows the content moved up between two frames (lists of row hashes): 0 = no movement, None = no overlap.
    Rows that occur once in prev vote for an offset; the best offsets are then checked over the whole overlap."""
    h = len(new)
    if prev == new:
        return 0
    count = Counter(prev)
    at = {x: i for i, x in enumerate(prev) if count[x] == 1}  # repeated rows (blank areas) say nothing about the offset
    votes = Counter(at[x] - j for j, x in enumerate(new) if x in at and at[x] >= j)  # >= : scrolling up is ignored
    for dy, _ in votes.most_common(3):
        overlap = h - dy
        if overlap >= MIN_OVERLAP and sum(a == b for a, b in zip(prev[dy:], new[:overlap])) >= SAME * overlap:
            return dy
    return None


class Stitcher:
    """Keeps the stitched rows plus the last accepted frame; a frame with no overlap is skipped (counted in misses)."""

    def __init__(self):
        self.rows, self.prev, self.misses = [], None, 0

    def add(self, rows):
        cut = len(rows[0]) - min(SCROLLBAR, len(rows[0]) // 40) * 4  # RGBA bytes left of the scrollbar
        hs = [hash(r[:cut]) for r in rows]  # compare ints, not whole rows: blank pages give many candidate offsets
        if self.prev is None:
            self.rows = list(rows)
        else:
            dy = None if len(hs) != len(self.prev) or len(rows[0]) != len(self.rows[0]) else find_scroll(self.prev, hs)
            if dy is None:
                self.misses += 1
                return
            self.rows += rows[len(rows) - dy:]
        self.prev = hs


class Sampler:
    """Pulls ~10 frames/s of the cropped stream from the main loop (no threads) into a Stitcher."""

    def __init__(self, src, margins):
        self.p = Gst.parse_launch(f'{src} ! videocrop name=crop ! videoconvert ! video/x-raw,format=RGBA ! '
                                  'appsink name=sink max-buffers=1 drop=true sync=false')
        crop = self.p.get_by_name('crop')
        crop.props.left, crop.props.top, crop.props.right, crop.props.bottom = margins
        self.sink, self.st, self.w = self.p.get_by_name('sink'), Stitcher(), 0
        self.p.set_state(Gst.State.PLAYING)
        self.timer = GLib.timeout_add(100, self.tick)

    def tick(self):
        sample = self.sink.emit('try-pull-sample', 0)  # action signal: no GstApp typelib needed
        if sample:
            s = sample.get_caps().get_structure(0)
            self.w, h = s.get_value('width'), s.get_value('height')
            n = self.w * 4  # RGBA rows have no padding
            data = sample.get_buffer().extract_dup(0, n * h)
            self.st.add([data[i:i + n] for i in range(0, n * h, n)])
        return True

    def stop(self, path, done):
        """Stops sampling, then writes the stitched PNG in a thread (a long page takes seconds to compress).
        done(misses, error) runs on the main loop; misses = frames skipped for lack of overlap."""
        GLib.source_remove(self.timer)
        self.tick()
        err = self.p.get_bus().pop_filtered(Gst.MessageType.ERROR)
        self.p.set_state(Gst.State.NULL)
        rows = self.st.rows
        if not rows:
            raise RuntimeError(err.parse_error()[0].message if err else '캡처된 화면 없음')
        pix = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(b''.join(rows)), GdkPixbuf.Colorspace.RGB, True, 8,
                                              self.w, len(rows), self.w * 4)
        self.st.rows = rows = None  # the joined copy is all we need: halves peak memory on long pages

        def work():
            try:
                pix.savev(path, 'png', [], [])
                GLib.idle_add(done, self.st.misses, None)
            except GLib.Error as e:
                GLib.idle_add(done, self.st.misses, e.message)
        threading.Thread(target=work, daemon=True).start()
