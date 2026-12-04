import os, random, tempfile
import takescreen  # noqa: F401  Gst.init + gi versions
from gi.repository import GdkPixbuf, GLib, Gst
from scrollshot import Sampler, Stitcher, find_scroll

random.seed(1)
W, H, FH = 40, 900, 120  # row width in bytes, page height, frame height
page = [bytes(random.randrange(256) for _ in range(W)) for _ in range(H)]
page[300:340] = [bytes(W)] * 40  # a blank band: many candidate offsets (overlaps below stay longer than it)


def frames(rows, header=()):
    y, out = 0, []
    while y + FH - len(header) <= len(rows):
        out.append(list(header) + rows[y:y + FH - len(header)])
        y += random.choice([0, 0, 1, 7, 30, 61, FH - len(header) - 50])  # incl. no movement
    return out + [list(header) + rows[-(FH - len(header)):]]


st = Stitcher()
for f in frames(page):
    st.add(f)
assert st.rows == page and st.misses == 0

hdr = [b'\x01' * W] * 15  # sticky header stays on top of every frame
st = Stitcher()
for f in frames(page, hdr):
    st.add(f)
assert st.rows == hdr + page and st.misses == 0

st = Stitcher()
st.add(page[:FH])
st.add(page[500:500 + FH])  # scrolled too far: no overlap -> skipped
st.add(page[FH - 20:2 * FH - 20])  # still matches the last accepted frame
assert st.rows == page[:2 * FH - 20] and st.misses == 1
assert find_scroll([1, 2, 3], [1, 2, 3]) == 0

# real screens: the scrollbar thumb moves and a caret blinks, so overlapping rows are never all identical
def noisy(f, y):
    f = [r[:-4] + b'\0\0\0\0' for r in f]  # scrollbar track
    thumb = y * FH // H
    f[thumb:thumb + 20] = [r[:-4] + b'\xff\xff\xff\xff' for r in f[thumb:thumb + 20]]
    k = random.randrange(FH)
    f[k] = bytes([y % 256]) + f[k][1:]  # caret / hover somewhere
    return f


st, y, clean = Stitcher(), 0, Stitcher()
while y + FH <= H:
    st.add(noisy(page[y:y + FH], y))
    y += random.choice([0, 5, 23, 40])
assert st.misses == 0, st.misses
assert [r[1:-4] for r in st.rows] == [r[1:-4] for r in page[:len(st.rows)]]  # stitched content in order, nothing doubled
assert find_scroll([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], [10, 11, 12, 13, 14, 15, 16, 17, 18, 19]) is None  # 1 row: too little
assert find_scroll(list(range(20)), list(range(12, 32))) == 12  # minimal overlap (8 rows) still found

# a real screenshot cut into overlapping frames (one with few repeated rows: uniform areas are ambiguous)
png = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'test', 'takeScreen_20261123_112027.png')
if os.path.exists(png):
    pix = GdkPixbuf.Pixbuf.new_from_file(png)
    n, data = pix.get_rowstride(), pix.get_pixels()
    rows = [data[y * n:y * n + pix.get_width() * pix.get_n_channels()] for y in range(pix.get_height())]
    st = Stitcher()
    for y in list(range(0, len(rows) - 300, 97)) + [len(rows) - 300]:
        st.add(rows[y:y + 300])
    assert st.rows == rows, (len(st.rows), len(rows))

# pipeline: appsrc feeds the page scrolling down (videotestsrc cannot scroll vertically); W bytes = W/4 RGBA pixels
s = Sampler(f'appsrc name=src format=time caps=video/x-raw,format=RGBA,width={W // 4},height={FH},framerate=0/1',
            (2, 10, 2, 10))
ctx = GLib.MainContext.default()
for y in list(range(0, H - FH, 37)) + [H - FH] * 2:  # last one twice: no movement
    s.p.get_by_name('src').emit('push-buffer', Gst.Buffer.new_wrapped(b''.join(page[y:y + FH])))
    end = GLib.get_monotonic_time() + 150_000  # > one 100 ms tick
    while GLib.get_monotonic_time() < end:
        ctx.iteration(False)
out = os.path.join(tempfile.mkdtemp(), 'long.png')
result, loop = [], GLib.MainLoop()
s.stop(out, lambda misses, err: result.append((misses, err)) or loop.quit())
loop.run()
assert result == [(0, None)], result
got = GdkPixbuf.Pixbuf.new_from_file(out)
gw, gn, gd = got.get_width(), got.get_rowstride(), got.get_pixels()
assert (gw, got.get_height()) == (W // 4 - 4, H - 20)
assert all(gd[y * gn:(y + 1) * gn][:gw * 4] == page[y + 10][8:W - 8] for y in range(H - 20))
print('ok')
