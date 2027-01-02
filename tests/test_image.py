import sys
from io import StringIO

import pytest
import textual_image.renderable.tgp as tgp_mod
from PIL import Image as PILImage
from rich.console import Console
from textual_image._terminal import TerminalError
from textual_image.renderable import TGPImage

from mastui.image import build_tgp_sequence, wrap_tmux_passthrough


def test_wrap_tmux_passthrough_doubles_esc():
    raw = "\x1b_Ga=p,i=1\x1b\\"
    assert wrap_tmux_passthrough(raw) == "\x1bPtmux;\x1b\x1b_Ga=p,i=1\x1b\x1b\\\x1b\\"


def test_build_tgp_sequence_unwrapped_when_not_in_tmux(monkeypatch):
    monkeypatch.delenv("TMUX", raising=False)
    seq = build_tgp_sequence(i=42, m=0, f=100, payload="AAAA", q=2)
    assert seq == "\x1b_Gi=42,m=0,f=100,q=2;AAAA\x1b\\"


def test_build_tgp_sequence_unwrapped_when_tmux_empty(monkeypatch):
    monkeypatch.setenv("TMUX", "")
    seq = build_tgp_sequence(a="d", I=42)
    assert seq == "\x1b_Ga=d,I=42\x1b\\"


def test_build_tgp_sequence_wrapped_when_in_tmux(monkeypatch):
    monkeypatch.setenv("TMUX", "/tmp/tmux-1000/default,1234,0")
    seq = build_tgp_sequence(i=42, m=0, f=100, payload="AAAA", q=2)
    assert seq == "\x1bPtmux;\x1b\x1b_Gi=42,m=0,f=100,q=2;AAAA\x1b\x1b\\\x1b\\"


def test_send_tgp_message_respects_tmux_env(monkeypatch):
    buf = StringIO()
    monkeypatch.setattr(sys, "__stdout__", buf)

    monkeypatch.delenv("TMUX", raising=False)
    tgp_mod._send_tgp_message(a="p", i=7, c=4, r=2)
    assert buf.getvalue() == "\x1b_Ga=p,i=7,c=4,r=2\x1b\\"

    buf.seek(0)
    buf.truncate(0)

    monkeypatch.setenv("TMUX", "/tmp/tmux-1000/default,1234,0")
    tgp_mod._send_tgp_message(a="p", i=7, c=4, r=2)
    assert buf.getvalue() == "\x1bPtmux;\x1b\x1b_Ga=p,i=7,c=4,r=2\x1b\x1b\\\x1b\\"


def test_send_tgp_message_raises_without_stdout(monkeypatch):
    monkeypatch.setattr(sys, "__stdout__", None)
    with pytest.raises(TerminalError):
        tgp_mod._send_tgp_message(a="d", I=1)


def test_tgp_image_render_wraps_in_tmux(monkeypatch):
    img = PILImage.new("RGB", (10, 10), color="red")
    console = Console(file=StringIO(), force_terminal=True, width=40, height=20)

    # Unwrapped outside tmux
    stdout_plain = StringIO()
    monkeypatch.setattr(sys, "__stdout__", stdout_plain)
    monkeypatch.delenv("TMUX", raising=False)
    renderable_plain = TGPImage(img, width=4, height="auto")
    list(console.render(renderable_plain))
    out_plain = stdout_plain.getvalue()
    assert "\x1b_G" in out_plain
    assert "\x1bPtmux;" not in out_plain

    # Wrapped inside tmux
    stdout_tmux = StringIO()
    monkeypatch.setattr(sys, "__stdout__", stdout_tmux)
    monkeypatch.setenv("TMUX", "/tmp/tmux-1000/default,1234,0")
    renderable_tmux = TGPImage(img, width=4, height="auto")
    list(console.render(renderable_tmux))
    out_tmux = stdout_tmux.getvalue()
    assert out_tmux.startswith("\x1bPtmux;\x1b\x1b_G")
    assert out_tmux.endswith("\x1b\x1b\\\x1b\\")
