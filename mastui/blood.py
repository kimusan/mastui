# Blood and Hemo themes for Textual / Mastui.
# Palettes based on https://github.com/kimusan/blood-theme (palette/blood.json & palette/hemo.json).

from textual.theme import Theme

blood_theme = Theme(
    name="blood",
    primary="#dc1f3a",
    secondary="#b8162e",
    accent="#d1bc8c",
    foreground="#e3e1dd",
    background="#0a0a0a",
    surface="#161616",
    panel="#262626",
    boost="#4b1a26",
    success="#9ccb7e",
    warning="#e2cf9e",
    error="#ff4258",
    dark=True,
    variables={
        "button-color-foreground": "#f2f2f2",
        "block-cursor-background": "#dc1f3a",
        "block-cursor-foreground": "#f2f2f2",
        "input-selection-background": "#4b1a26",
        "footer-key-foreground": "#dc1f3a",
        "footer-background": "#111111",
    },
)

hemo_theme = Theme(
    name="hemo",
    primary="#ff8fb1",
    secondary="#cdb8ff",
    accent="#a8e0ff",
    foreground="#f7e6ee",
    background="#161127",
    surface="#1d1730",
    panel="#544061",
    boost="#352a4a",
    success="#9ff0d0",
    warning="#ffe6a3",
    error="#ff5e90",
    dark=True,
    variables={
        "button-color-foreground": "#2a1626",
        "block-cursor-background": "#ff8fb1",
        "block-cursor-foreground": "#2a1626",
        "input-selection-background": "#352a4a",
        "footer-key-foreground": "#ff8fb1",
        "footer-background": "#120d21",
    },
)
