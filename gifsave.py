"""Recording (mp4) -> animated GIF. GStreamer decodes the frames, Pillow writes the GIF (no gifenc/ffmpeg needed)."""
import threading

import gi
gi.require_version('Gst', '1.0')
from gi.repository import GLib, Gst

Gst.init(None)  # no-op when takescreen already did it; needed when used on its own (tests)

FPS, MAX_W, MAX_SEC = 10, 800, 30  # 10 fps = exactly 100 ms per frame (GIF counts in 1/100 s)


def to_gif(src, dest, progress=lambda sec: None):
    """Writes dest; returns the frame count. Stops after MAX_SEC, because every frame stays in memory until save."""
    from PIL import Image  # imported here so takescreen still starts without Pillow
    p = Gst.parse_launch(f'filesrc name=in ! decodebin ! videoconvert ! videorate ! '
                         f'video/x-raw,format=RGB,framerate={FPS}/1 ! appsink name=out sync=false')
    p.get_by_name('in').props.location = src
    sink = p.get_by_name('out')
    frames = []
    p.set_state(Gst.State.PLAYING)
    try:
        while len(frames) < FPS * MAX_SEC:
            sample = sink.emit('try-pull-sample', 10 * Gst.SECOND)  # action signal: no GstApp typelib needed
            if sample is None:  # EOS (or a stuck decoder)
                break
            s = sample.get_caps().get_structure(0)
            w, h = s.get_value('width'), s.get_value('height')
            buf = sample.get_buffer()
            data = buf.extract_dup(0, buf.get_size())
            im = Image.frombuffer('RGB', (w, h), data, 'raw', 'RGB', (w * 3 + 3) // 4 * 4, 1)  # GStreamer pads RGB rows to 4 bytes
            if w > MAX_W:
                im = im.resize((MAX_W, max(1, h * MAX_W // w)), Image.LANCZOS)
            frames.append(im.quantize(256))  # own palette per frame: better colours than one shared palette
            if len(frames) % FPS == 0:
                progress(len(frames) // FPS)
        msg = p.get_bus().pop_filtered(Gst.MessageType.ERROR)
        if not frames:
            raise RuntimeError(msg.parse_error()[0].message if msg else '프레임 없음')
    finally:
        p.set_state(Gst.State.NULL)
    frames[0].save(dest, save_all=True, append_images=frames[1:], duration=1000 // FPS, loop=0)
    return len(frames)


def save_gif(src, dest, say):
    """Converts in a thread so the UI keeps running; reports through say() on the main loop."""
    def work():
        try:
            n = to_gif(src, dest, lambda sec: GLib.idle_add(say, f'GIF 변환 중… {sec}초'))
            cut = f' (앞 {MAX_SEC}초만)' if n >= FPS * MAX_SEC else ''
            GLib.idle_add(say, f'GIF 저장됨{cut}: {dest}')
        except ImportError:
            GLib.idle_add(say, 'GIF 저장 실패: Pillow 필요 → sudo apt install python3-pil')
        except Exception as e:
            GLib.idle_add(say, f'GIF 저장 실패: {e}')
    say('GIF 변환 중…')
    threading.Thread(target=work, daemon=True).start()
