import os, tempfile
from takescreen import alpha_bbox, crop_margins, unique

assert crop_margins(1920, 1080) == (0, 0, 0, 0)
assert crop_margins(1921, 1081) == (0, 0, 1, 1)  # odd window -> trimmed to even
assert crop_margins(1920, 1080, (100, 50, 301, 201)) == (100, 50, 1520, 830)
assert crop_margins(1920, 1080, (1900, 1070, 500, 500)) == (1900, 1070, 0, 0)  # clipped to frame
assert crop_margins(1920, 1080, (-10, -10, 1, 1)) == (0, 0, 1918, 1078)  # min 2x2
px = bytearray(4 * 4 * 3)  # 4x3 RGBA, all transparent
assert alpha_bbox(bytes(px), 4, 3, 16) is None
px[1 * 16 + 1 * 4 + 3] = px[1 * 16 + 2 * 4 + 3] = 255  # opaque (1,1) and (2,1)
assert alpha_bbox(bytes(px), 4, 3, 16) == (1, 1, 2, 1)
px[1 * 16 + 3 * 4 + 3] = 128  # half-transparent shadow is cut off too
assert alpha_bbox(bytes(px), 4, 3, 16) == (1, 1, 2, 1)
d = tempfile.mkdtemp()
a = os.path.join(d, 'x.png')
assert unique(a) == a
open(a, 'w').close()
assert unique(a) == os.path.join(d, 'x_2.png')
open(os.path.join(d, 'x_2.png'), 'w').close()
assert unique(a) == os.path.join(d, 'x_3.png')
from gi.repository import GdkPixbuf
from mosaic import pixelate, to_image
assert to_image((0, 150, 400, 100), 200, 100, 400, 400) == (0, 25, 200, 50)  # letterboxed: image sits at y 100..300, scale 2
assert to_image((0, 0, 400, 90), 200, 100, 400, 400) is None  # only the black bar
assert to_image((350, 250, 100, 100), 200, 100, 400, 400) == (175, 75, 25, 25)  # clipped at the image edge
px = bytearray(i * 7 % 256 for i in range(40 * 30 * 3))  # 40x30 RGB noise
pix = GdkPixbuf.Pixbuf.new_from_data(bytes(px), GdkPixbuf.Colorspace.RGB, False, 8, 40, 30, 120).copy()
before = pix.get_pixels()
pixelate(pix, (10, 5, 20, 20), 10)
after, at = pix.get_pixels(), lambda b, x, y: b[y * pix.get_rowstride() + x * 3:][:3]
assert len({at(after, x, y) for x in range(10, 20) for y in range(5, 15)}) == 1  # one block = one color
assert at(after, 10, 5) != at(after, 20, 5)  # neighbour blocks differ
assert all(at(after, x, y) == at(before, x, y) for x in range(40) for y in range(30)
           if not (10 <= x < 30 and 5 <= y < 25))  # outside untouched
import gifsave
from gi.repository import GLib, Gst
if Gst.ElementFactory.find('x264enc'):  # GIF: 3 s of 642x362 mp4 (RGB rows not 4-byte aligned), made like the recorder does
    mp4, gif = os.path.join(d, 't.mp4'), os.path.join(d, 't.gif')
    p = Gst.parse_launch(f'videotestsrc num-buffers=90 pattern=smpte ! video/x-raw,width=642,height=362,framerate=30/1 ! '
                         f'videoconvert ! video/x-raw,format=I420 ! x264enc ! mp4mux ! filesink location={mp4}')
    p.set_state(Gst.State.PLAYING)
    p.get_bus().timed_pop_filtered(10 * Gst.SECOND, Gst.MessageType.EOS)
    p.set_state(Gst.State.NULL)
    from PIL import Image
    assert gifsave.to_gif(mp4, gif) == 30
    im = Image.open(gif)
    assert (im.format, im.size, im.n_frames, im.info['duration'], im.info['loop']) == ('GIF', (642, 362), 30, 100, 0)
    rgb = im.convert('RGB')
    for x in range(45, 642, 92):  # middle of each colour bar: same colour at top and lower down, so no stride shear
        assert max(abs(a - b) for a, b in zip(rgb.getpixel((x, 5)), rgb.getpixel((x, 200)))) < 40, x
    gifsave.MAX_SEC = 1  # cap: only the first second, reported through say() on the main loop
    said, loop = [], GLib.MainLoop()
    gifsave.save_gif(mp4, gif, lambda t: said.append(t) or (t.startswith('GIF 저장') and loop.quit()))
    loop.run()
    assert said[-1] == f'GIF 저장됨 (앞 1초만): {gif}' and Image.open(gif).n_frames == 10, said
from replay import keep_newest
parts = list('abcdefghi')
assert keep_newest(parts, 7) == ['a', 'b'] and parts == list('cdefghi')
assert keep_newest(parts, 7) == [] and len(parts) == 7
if Gst.ElementFactory.find('x264enc'):  # replay: three 2 s parts joined without re-encoding -> one 6 s mp4
    from replay import concat
    from takescreen import wait_eos
    parts = []
    for i, pattern in enumerate(('smpte', 'ball', 'snow')):
        parts.append(os.path.join(d, f'part{i}.mp4'))
        p = Gst.parse_launch(f'videotestsrc num-buffers=60 pattern={pattern} ! video/x-raw,width=320,height=240,framerate=30/1 ! '
                             f'videoconvert ! video/x-raw,format=I420 ! x264enc ! mp4mux ! filesink location={parts[-1]}')
        p.set_state(Gst.State.PLAYING)
        wait_eos(p, 10)
    joined = os.path.join(d, 'replay.mp4')
    wait_eos(concat(parts, joined), 10)
    p = Gst.parse_launch(f'filesrc location={joined} ! qtdemux ! fakesink')
    p.set_state(Gst.State.PAUSED)
    p.get_state(5 * Gst.SECOND)
    ok, dur = p.query_duration(Gst.Format.TIME)
    p.set_state(Gst.State.NULL)
    assert ok and abs(dur / Gst.SECOND - 6) < 0.2, dur / Gst.SECOND
print('ok')
