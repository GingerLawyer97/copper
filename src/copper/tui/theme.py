"""Copper colours. Fresh metal marks what you can act on; patina marks what's alive or done."""

from textual.theme import Theme

COPPER = Theme(
    name="copper", dark=True,
    primary="#d97a53", secondary="#4fb3a0", accent="#d97a53", foreground="#dde2e4",
    background="#111416", surface="#181c1f", panel="#22282c",
    success="#4fb3a0", warning="#e3b266", error="#e5677a",
    variables={
        "border": "#d97a53", "border-blurred": "#30383d", "footer-key-foreground": "#d97a53",
        "footer-background": "#181c1f", "input-selection-background": "#d97a53 35%",
        "block-cursor-foreground": "#111416", "block-cursor-text-style": "none", "muted": "#8d989d",
        "button-focus-text-style": "bold underline", "scrollbar": "#3a444a", "scrollbar-hover": "#4d5a61",
        "scrollbar-active": "#d97a53", "scrollbar-background": "#1d2225", "scrollbar-background-hover": "#1d2225",
        "scrollbar-background-active": "#1d2225",
    },
)
COPPER_LIGHT = Theme(
    name="copper-light", dark=False,
    primary="#a94f2b", secondary="#20796a", accent="#a94f2b", foreground="#23292c",
    background="#eef0ef", surface="#f8f9f8", panel="#dde2e1",
    success="#20796a", warning="#8f6210", error="#b3334a",
    variables={
        "border": "#a94f2b", "border-blurred": "#c0c8c7", "footer-key-foreground": "#a94f2b",
        "footer-background": "#dde2e1", "block-cursor-foreground": "#f8f9f8", "block-cursor-text-style": "none",
        "muted": "#5c676b", "button-focus-text-style": "bold underline", "scrollbar": "#b3bcbb", "scrollbar-hover": "#98a3a2",
        "scrollbar-active": "#a94f2b", "scrollbar-background": "#e8ebea", "scrollbar-background-hover": "#e8ebea",
        "scrollbar-background-active": "#e8ebea",
    },
)
AMETHYST = Theme(
    name="amethyst", dark=True,
    primary="#b78ae6", secondary="#5ec4a8", accent="#b78ae6", foreground="#e4e0eb",
    background="#121017", surface="#1a1622", panel="#262032",
    success="#5ec4a8", warning="#e6be6a", error="#e86e8a",
    variables={
        "border": "#b78ae6", "border-blurred": "#382f48", "footer-key-foreground": "#b78ae6",
        "footer-background": "#1a1622", "input-selection-background": "#b78ae6 35%",
        "block-cursor-foreground": "#121017", "block-cursor-text-style": "none", "muted": "#958ca6",
        "button-focus-text-style": "bold underline", "scrollbar": "#423756", "scrollbar-hover": "#574870",
        "scrollbar-active": "#b78ae6", "scrollbar-background": "#1f1b28", "scrollbar-background-hover": "#1f1b28",
        "scrollbar-background-active": "#1f1b28",
    },
)
EMERALD = Theme(
    name="emerald", dark=True,
    primary="#42be84", secondary="#e5b85c", accent="#42be84", foreground="#dde6e1",
    background="#0f1512", surface="#151e1a", panel="#1f2c26",
    success="#42be84", warning="#e5b85c", error="#e56e78",
    variables={
        "border": "#42be84", "border-blurred": "#2d3f37", "footer-key-foreground": "#42be84",
        "footer-background": "#151e1a", "input-selection-background": "#42be84 35%",
        "block-cursor-foreground": "#0f1512", "block-cursor-text-style": "none", "muted": "#879c92",
        "button-focus-text-style": "bold underline", "scrollbar": "#354a40", "scrollbar-hover": "#476356",
        "scrollbar-active": "#42be84", "scrollbar-background": "#1a2520", "scrollbar-background-hover": "#1a2520",
        "scrollbar-background-active": "#1a2520",
    },
)
NETHER = Theme(
    name="nether", dark=True,
    primary="#e0624f", secondary="#e8ad52", accent="#e0624f", foreground="#e8dfdc",
    background="#150f10", surface="#1e1516", panel="#2b1e20",
    success="#5eb592", warning="#e8ad52", error="#f06878",
    variables={
        "border": "#e0624f", "border-blurred": "#422e30", "footer-key-foreground": "#e0624f",
        "footer-background": "#1e1516", "input-selection-background": "#e0624f 35%",
        "block-cursor-foreground": "#150f10", "block-cursor-text-style": "none", "muted": "#9f8a87",
        "button-focus-text-style": "bold underline", "scrollbar": "#4d3639", "scrollbar-hover": "#65474b",
        "scrollbar-active": "#e0624f", "scrollbar-background": "#23181a", "scrollbar-background-hover": "#23181a",
        "scrollbar-background-active": "#23181a",
    },
)
COBALT = Theme(
    name="cobalt", dark=True,
    primary="#5e9bf2", secondary="#4fc7bd", accent="#5e9bf2", foreground="#dce3ee",
    background="#0f131a", surface="#151b26", panel="#1f2838",
    success="#4fc7bd", warning="#e3b664", error="#e86b82",
    variables={
        "border": "#5e9bf2", "border-blurred": "#2d3a50", "footer-key-foreground": "#5e9bf2",
        "footer-background": "#151b26", "input-selection-background": "#5e9bf2 35%",
        "block-cursor-foreground": "#0f131a", "block-cursor-text-style": "none", "muted": "#8796ad",
        "button-focus-text-style": "bold underline", "scrollbar": "#364660", "scrollbar-hover": "#485d80",
        "scrollbar-active": "#5e9bf2", "scrollbar-background": "#1a2230", "scrollbar-background-hover": "#1a2230",
        "scrollbar-background-active": "#1a2230",
    },
)
OBSIDIAN = Theme(
    name="obsidian", dark=True,
    primary="#7dd3c0", secondary="#93b4f5", accent="#7dd3c0", foreground="#e5e9ec",
    background="#090b0d", surface="#101316", panel="#1a1f24",
    success="#63cc98", warning="#e5be6a", error="#eb6f80",
    variables={
        "border": "#7dd3c0", "border-blurred": "#272e35", "footer-key-foreground": "#7dd3c0",
        "footer-background": "#101316", "input-selection-background": "#7dd3c0 35%",
        "block-cursor-foreground": "#090b0d", "block-cursor-text-style": "none", "muted": "#869099",
        "button-focus-text-style": "bold underline", "scrollbar": "#303840", "scrollbar-hover": "#424d58",
        "scrollbar-active": "#7dd3c0", "scrollbar-background": "#14181c", "scrollbar-background-hover": "#14181c",
        "scrollbar-background-active": "#14181c",
    },
)
SANDSTONE = Theme(
    name="sandstone", dark=False,
    primary="#a85a2a", secondary="#2f7d68", accent="#a85a2a", foreground="#2b251e",
    background="#f2ece1", surface="#faf6ef", panel="#e3dacb",
    success="#2f7d68", warning="#94620d", error="#b53445",
    variables={
        "border": "#a85a2a", "border-blurred": "#c9beac", "footer-key-foreground": "#a85a2a",
        "footer-background": "#e3dacb", "block-cursor-foreground": "#faf6ef", "block-cursor-text-style": "none",
        "muted": "#6e6456", "button-focus-text-style": "bold underline", "scrollbar": "#bfb3a0", "scrollbar-hover": "#a69882",
        "scrollbar-active": "#a85a2a", "scrollbar-background": "#ece5d8", "scrollbar-background-hover": "#ece5d8",
        "scrollbar-background-active": "#ece5d8",
    },
)

THEMES = [COPPER, COPPER_LIGHT, AMETHYST, EMERALD, NETHER, COBALT, OBSIDIAN, SANDSTONE]

# state -> (glyph, theme colour, words)
STATES = {
    "running": ("●", "$success", "Running"),
    "starting": ("◐", "$warning", "Starting"),
    "stopping": ("◐", "$warning", "Stopping"),
    "detached": ("◐", "$warning", "Running without its console"),
    "crashed": ("✖", "$error", "Crashed"),
    "stopped": ("○", "$muted", "Stopped"),
}
