"""Colored terminal output (plain text when output isn't a terminal)."""

import sys

_USE_COLOR = sys.stdout.isatty()


def _paint(text, code):
    return f"\033[{code}m{text}\033[0m" if _USE_COLOR else text


def bold(text):
    return _paint(text, "1")


def dim(text):
    return _paint(text, "2")


def green(text):
    return _paint(text, "32")


def yellow(text):
    return _paint(text, "33")


def red(text):
    return _paint(text, "31")


def show_progress(done, total):
    """Overwrite one line with a running count, e.g. 'checked 12/26 images'."""
    end = "\n" if done == total else ""
    print(f"\r  checked {done}/{total} images", end=end, flush=True)
