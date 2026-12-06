"""
The interactive picker.

    up/down or j/k   move
    space / enter    tick or untick a stack, or press a button
    a                select all / none
    r                run
    q                quit
"""

import curses
import textwrap

KEY_PRESS = (ord(" "), 10, 13, curses.KEY_ENTER)
KEY_UP = (curses.KEY_UP, ord("k"))
KEY_DOWN = (curses.KEY_DOWN, ord("j"))
KEY_ALL = (ord("a"), ord("A"))
KEY_RUN = (ord("r"), ord("R"))
# Not Escape: arrow keys arrive as escape sequences, and a garbled one
# shouldn't be able to quit the menu.
KEY_QUIT = (ord("q"), ord("Q"))

HELP = "space/enter toggle   a all/none   r run   q quit"


class StackMenu:
    """
    Lists stacks with updates as tickable rows, then Select all and Run buttons.

    The cursor is a position: 0..n-1 are stacks, then the two buttons.
    Changes go straight onto each Stack's .selected.
    """

    def __init__(self, stacks, footnotes, checked_at):
        self.stacks = stacks
        self.footnotes = footnotes   # dim lines under the buttons
        self.checked_at = checked_at
        self.select_all_button = len(stacks)
        self.run_button = len(stacks) + 1
        self.cursor = 0
        self.scroll = 0
        self.message = ""

    def run(self):
        """Show the menu. Returns True to go ahead, False to quit."""
        return curses.wrapper(self._loop)

    # -- main loop -----------------------------------------------------------

    def _loop(self, screen):
        self._set_up_colors()
        curses.curs_set(0)
        while True:
            self._draw(screen)
            decision = self._handle_key(screen.getch())
            if decision is not None:
                return decision

    def _handle_key(self, key):
        """Act on one key. Returns True/False to finish, or None to keep going."""
        self.message = ""
        pressed = key in KEY_PRESS

        positions = self.run_button + 1   # stacks plus the two buttons
        if key in KEY_UP:     # wraps from the top row round to Run
            self.cursor = (self.cursor - 1) % positions
        elif key in KEY_DOWN:  # and from Run back to the top
            self.cursor = (self.cursor + 1) % positions
        elif key in KEY_ALL or (pressed and self.cursor == self.select_all_button):
            self._toggle_all()
        elif pressed and self.cursor < len(self.stacks):
            stack = self.stacks[self.cursor]
            stack.selected = not stack.selected
        elif key in KEY_RUN or (pressed and self.cursor == self.run_button):
            if any(s.selected for s in self.stacks):
                return True
            self.message = "Nothing selected."
        elif key in KEY_QUIT:
            return False
        return None

    def _toggle_all(self):
        turn_on = not self._all_selected()
        for stack in self.stacks:
            stack.selected = turn_on

    def _all_selected(self):
        return all(s.selected for s in self.stacks)

    # -- drawing -------------------------------------------------------------

    def _set_up_colors(self):
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_GREEN, -1)
        curses.init_pair(2, curses.COLOR_YELLOW, -1)
        self.green = curses.color_pair(1)
        self.yellow = curses.color_pair(2)

    def _draw(self, screen):
        height, width = screen.getmaxyx()
        lines = self._lines(width)
        visible_rows = max(1, height - 3)   # minus header, gap and footer
        self._scroll_to_cursor(lines, visible_rows)

        screen.erase()
        _write(screen, 0, self._header(), width, curses.A_BOLD)
        for row, (text, style, position) in enumerate(
                lines[self.scroll:self.scroll + visible_rows]):
            if position == self.cursor:
                style |= curses.A_REVERSE
            _write(screen, row + 2, text, width, style)

        footer_style = self.yellow if self.message else curses.A_DIM
        _write(screen, height - 1, " " + (self.message or HELP), width, footer_style)
        screen.refresh()

    def _header(self):
        chosen = sum(s.selected for s in self.stacks)
        return (f" Container updates: {len(self.stacks)} stacks have new images, "
                f"{chosen} selected   (checked {self.checked_at:%H:%M})")

    def _lines(self, width):
        """Everything below the header, as (text, style, cursor position or None)."""
        lines = []
        for position, stack in enumerate(self.stacks):
            box = "[x]" if stack.selected else "[ ]"
            lines.append((f" {box} {stack.name}", curses.A_BOLD, position))
            for service in stack.outdated:
                change = f"{service.current}  ->  {service.latest}"
                lines.append((f"       {service.name:<24} {change}", 0, None))

        select_label = "Select none" if self._all_selected() else "Select all"
        lines += [
            ("", 0, None),
            (f"     [ {select_label} ]", 0, self.select_all_button),
            ("     [ Run ]", self.green | curses.A_BOLD, self.run_button),
            ("", 0, None),
        ]
        for note in self.footnotes:   # wrap long notes instead of cutting them off
            indent = " " * (len(note) - len(note.lstrip()) + 3)
            for part in textwrap.wrap(note, max(20, width - 2), initial_indent=" ",
                                      subsequent_indent=indent):
                lines.append((part, curses.A_DIM, None))
        return lines

    def _scroll_to_cursor(self, lines, visible_rows):
        cursor_line = next(i for i, line in enumerate(lines) if line[2] == self.cursor)
        if cursor_line < self.scroll:
            self.scroll = cursor_line
        elif cursor_line >= self.scroll + visible_rows:
            self.scroll = cursor_line - visible_rows + 1


def _write(screen, row, text, width, style=0):
    try:
        screen.addnstr(row, 0, text, width - 1, style)
    except curses.error:
        pass   # curses raises when writing to the screen's last cell; harmless
