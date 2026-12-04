#!/usr/bin/env python3
"""takeScreen in the GNOME top bar (no args), or one action for a keyboard shortcut: tray.py shot|record <mode> / stop / replay / replay_save. Runs as its own process: AppIndicator is GTK3, takeScreen is GTK4.
Menu items call takeScreen's D-Bus actions, starting takeScreen first if it is not running.
Needs: sudo apt install gir1.2-ayatanaappindicator3-0.1"""
import os
import subprocess
import sys
import time

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('AyatanaAppIndicator3', '0.1')
from gi.repository import AyatanaAppIndicator3 as AI, Gio, GLib, Gtk

HERE = os.path.dirname(os.path.abspath(__file__))
APP_ID, APP_PATH = 'dev.any.takeScreen', '/dev/any/takeScreen'
MODES = ['전체 화면', '창', '영역']  # same order as takescreen.py
bus = Gio.bus_get_sync(Gio.BusType.SESSION)


def running():
    return bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'NameHasOwner',
                         GLib.Variant('(s)', (APP_ID,)), None, Gio.DBusCallFlags.NONE, -1, None).unpack()[0]


def launch():
    exe = os.path.join(HERE, 'dist', 'takescreen')
    subprocess.Popen([exe] if os.path.isfile(exe) else [sys.executable, os.path.join(HERE, 'takescreen.py')])
    end = time.monotonic() + 15
    while not running():
        if time.monotonic() > end:
            raise RuntimeError('takeScreen did not start')
        time.sleep(0.2)


def act(name, mode=None):
    if not running():
        launch()
    params = [GLib.Variant('i', mode)] if mode is not None else []
    # async: the reply only comes after the capture (picker dialog etc.) is done; don't freeze the menu meanwhile
    bus.call(APP_ID, APP_PATH, 'org.freedesktop.Application', 'ActivateAction',
             GLib.Variant('(sava{sv})', (name, params, {})), None, Gio.DBusCallFlags.NONE, -1, None, None)


def show():
    if not running():
        return launch()
    bus.call_sync(APP_ID, APP_PATH, 'org.freedesktop.Application', 'Activate', GLib.Variant('(a{sv})', ({},)),
                  None, Gio.DBusCallFlags.NONE, -1, None)


def item(menu, text, fn):
    it = Gtk.MenuItem(label=text)
    it.connect('activate', lambda _: fn())
    menu.append(it)


def main():
    ind = AI.Indicator.new('takescreen', APP_ID, AI.IndicatorCategory.APPLICATION_STATUS)
    ind.set_status(AI.IndicatorStatus.ACTIVE)
    menu = Gtk.Menu()
    for i, m in enumerate(MODES):
        item(menu, f'{m} 스크린샷', lambda i=i: act('shot', i))
    menu.append(Gtk.SeparatorMenuItem())
    for i, m in enumerate(MODES):
        item(menu, f'{m} 녹화', lambda i=i: act('record', i))
    item(menu, '■ 녹화 정지', lambda: running() and act('stop'))
    item(menu, '스크롤 캡처 시작/정지', lambda: act('scroll'))
    item(menu, '리플레이 켜기/끄기', lambda: act('replay'))
    item(menu, '리플레이 저장 (최근 30초)', lambda: running() and act('replay_save'))
    menu.append(Gtk.SeparatorMenuItem())
    item(menu, 'takeScreen 창 열기', show)
    item(menu, '상단바에서 빼기', Gtk.main_quit)
    menu.show_all()
    ind.set_menu(menu)
    Gtk.main()


if __name__ == '__main__':
    if len(sys.argv) > 1:  # keyboard shortcuts: tray.py shot 0 | record 0 | stop | replay | replay_save
        name = sys.argv[1]
        mode = int(sys.argv[2]) if len(sys.argv) > 2 else 0 if name in ('shot', 'record') else None  # 0 = 전체 화면
        act(name, mode)
        bus.flush_sync(None)  # the async call must leave before we exit
    else:
        main()
