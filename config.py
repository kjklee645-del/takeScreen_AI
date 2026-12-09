"""Settings: one small text file per setting in ~/.config/takeScreen/ (folder, token, model)."""
import os

from gi.repository import GLib

CONFIG_DIR = os.path.join(GLib.get_user_config_dir(), 'takeScreen')


def read_config(name):
    try:
        with open(os.path.join(CONFIG_DIR, name)) as f:
            return f.read().strip() or None
    except OSError:
        return None


def write_config(name, value):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(os.path.join(CONFIG_DIR, name), 'w') as f:
        f.write(value)
