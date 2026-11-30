"""모자이크: drag rectangles over a screenshot in the Preview window to pixelate them."""
import math

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Gdk, GdkPixbuf, Gtk

BLOCK = 14  # mosaic block size in image pixels


def fit(img_w, img_h, area_w, area_h):
    """(scale, left, top) of an image drawn aspect-fit and centered in the area (like ContentFit.CONTAIN)."""
    s = min(area_w / img_w, area_h / img_h)
    return s, (area_w - img_w * s) / 2, (area_h - img_h * s) / 2


def to_image(rect, img_w, img_h, area_w, area_h):
    """Widget rect (x, y, w, h) -> image pixel rect, clipped to the image; None if it misses the image."""
    s, ox, oy = fit(img_w, img_h, area_w, area_h)
    x, y, w, h = rect
    x0, y0 = max(0, math.floor((x - ox) / s)), max(0, math.floor((y - oy) / s))
    x1, y1 = min(img_w, math.ceil((x + w - ox) / s)), min(img_h, math.ceil((y + h - oy) / s))
    return (x0, y0, x1 - x0, y1 - y0) if x1 > x0 and y1 > y0 else None


def pixelate(pix, rect, block=BLOCK):
    """Pixelates rect of pix in place: shrink it, then blow it back up with NEAREST into the same pixels."""
    x, y, w, h = rect
    sub = pix.new_subpixbuf(x, y, w, h)  # shares pixels with pix
    small = sub.scale_simple(math.ceil(w / block), math.ceil(h / block), GdkPixbuf.InterpType.BILINEAR)
    small.scale(sub, 0, 0, w, h, 0, 0, block, block, GdkPixbuf.InterpType.NEAREST)


class Editor(Gtk.DrawingArea):
    """Shows the png; each drag pixelates a rectangle and rewrites the file. undo_btn removes the last one."""

    def __init__(self, path):
        super().__init__(hexpand=True, vexpand=True, tooltip_text='드래그해서 모자이크')
        self.path, self.orig, self.rects, self.drag = path, GdkPixbuf.Pixbuf.new_from_file(path), [], None
        self.pix = self.orig
        self.set_draw_func(self.draw)
        self.set_cursor_from_name('crosshair')
        g = Gtk.GestureDrag()
        g.connect('drag-update', lambda g, dx, dy: self.update(*g.get_start_point()[1:], dx, dy))
        g.connect('drag-end', self.finish)
        self.add_controller(g)
        self.undo_btn = Gtk.Button(label='되돌리기', sensitive=False)
        self.undo_btn.connect('clicked', lambda b: self.render(self.rects[:-1]))

    def update(self, x, y, dx, dy):
        self.drag = (min(x, x + dx), min(y, y + dy), abs(dx), abs(dy))
        self.queue_draw()

    def draw(self, area, cr, w, h):
        s, ox, oy = fit(self.pix.get_width(), self.pix.get_height(), w, h)
        cr.save()
        cr.translate(ox, oy)
        cr.scale(s, s)
        Gdk.cairo_set_source_pixbuf(cr, self.pix, 0, 0)
        cr.paint()
        cr.restore()
        if self.drag:
            cr.set_source_rgb(1, 0.2, 0.2)
            cr.set_line_width(2)
            cr.rectangle(*self.drag)
            cr.stroke()

    def finish(self, *_):
        drag, self.drag = self.drag, None
        # widget sizes are logical pixels on both sides, so HiDPI scale cancels out
        rect = drag and drag[2] >= 3 and drag[3] >= 3 and to_image(
            drag, self.orig.get_width(), self.orig.get_height(), self.get_width(), self.get_height())
        if rect:
            self.render(self.rects + [rect])
        self.queue_draw()

    def render(self, rects):
        """Re-applies every rect to a fresh copy of the original, so undo is just dropping the last one."""
        self.rects, self.pix = rects, self.orig.copy()
        for r in rects:
            pixelate(self.pix, r)
        self.pix.savev(self.path, 'png', [], [])  # save / copy read the file
        self.undo_btn.set_sensitive(bool(rects))
        self.queue_draw()
