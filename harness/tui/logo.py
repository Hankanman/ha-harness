"""The house at the top of the terminal UI."""

from __future__ import annotations

from importlib import metadata

from rich.text import Text

#: Home Assistant's blue.
BLUE = "#18bcf2"

#: Block characters, in the Home Assistant house's shape. The lines differ in
#: length; the banner pads them to the widest so it centres as a block.
HOUSE = """
       ▄██▄
     ▄██████▄
   ▄████▀▀████▄
 ▄█████    █████▄
▄██████▄  ▄██████▄
████████  ██▀  ▀██
███▀▀███  ██   ▄██
██    ██  ▀ ▄█████
███▄▄ ▀█  ▄███████
▀█████▄   ███████▀
""".strip("\n").splitlines()

#: The fewest terminal rows the banner is shown on; below it the list needs the room.
MIN_ROWS = 34


def version() -> str:
    """The installed harness version, or ``dev`` when it isn't installed."""
    try:
        return metadata.version("ha-harness")
    except metadata.PackageNotFoundError:
        return "dev"


def banner() -> Text:
    """The house with the harness's name and version beneath it.

    Returns:
        The text to show, in Home Assistant's blue.
    """
    house = max(len(line) for line in HOUSE)
    caption = Text()
    caption.append("ha-harness", style=f"bold {BLUE}")
    caption.append(f" {version()}", style="dim")
    # One block as wide as the wider of the two, so neither is clipped and
    # both stay centred over each other.
    width = max(house, len(caption))
    text = Text()
    for line in HOUSE:
        text.append(line.ljust(house).center(width) + "\n", style=BLUE)
    caption.align("center", width)
    text.append_text(caption)
    return text
