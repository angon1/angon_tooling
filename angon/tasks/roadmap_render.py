"""Text renderers for a roadmap Doc (see angon.tasks.roadmap): box-drawing text fitted to a width, or Markdown.

Doc = list of blocks, no layout, no width:
  ("title", text) | ("heading", text) | ("text", text) | ("field", label, value)
  | ("table", headers, rows, flex_col, maxw)      rows = list[list[str]]; maxw = {col: max width}
A task cell may start with a sub-task lead "  " * (depth - 1) + "└ "; Markdown writes it as "└─" * depth + " ".
Nothing here knows about tasks.
"""
import re
import shutil
import unicodedata

MIN_WIDTH, MAX_WIDTH = 80, 140
FLEX_MIN = 30  # the wrapped text column keeps at least this width while other columns can shrink
LEAD_RE = re.compile(r"^( *)└ ")


def width(s):
    """Terminal display width: wide/fullwidth chars and emoji count 2; combining marks, VS16 and ZWJ count 0."""
    w = 0
    for ch in s:
        if unicodedata.combining(ch) or ch in "️‍":
            continue
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") or ord(ch) >= 0x1F000 else 1
    return w


def pad(s, n):
    return s + " " * max(0, n - width(s))


def center(s, n):
    left = (n - width(s)) // 2
    return " " * left + s + " " * (n - width(s) - left)


def terminal_width():
    """Terminal columns clamped to MIN_WIDTH..MAX_WIDTH (120 when unknown)."""
    return min(MAX_WIDTH, max(MIN_WIDTH, shutil.get_terminal_size((120, 24)).columns))


def wrap_cell(text, w):
    """Word-wrap by display width. A leading '  └ ' prefix becomes the hanging indent of the continuation lines."""
    m = re.match(r"^(\s*└\s|\s+)", text)
    prefix = m.group(1) if m else ""
    hang = " " * width(prefix)
    lines, cur = [], prefix
    for word in text[len(prefix):].split():
        while width(word) > w - width(hang):  # hard-break a word longer than the column
            room = w - width(cur) - (1 if cur.strip() else 0)
            if room < 1:
                lines.append(cur)
                cur = hang
                continue
            cut = 0
            while cut < len(word) and width(word[:cut + 1]) <= room:
                cut += 1
            lines.append((cur + " " if cur.strip() else cur) + word[:cut])
            cur, word = hang, word[cut:]
        sep = " " if cur.strip() and not cur.endswith(" ") else ""
        if width(cur) + len(sep) + width(word) <= w:
            cur += sep + word
        else:
            lines.append(cur)
            cur = hang + word
    lines.append(cur)
    return lines


def box(headers, rows, flex, maxw, total):
    """Box-drawing table at most `total` columns wide: cells word-wrap inside their column, a rule between rows;
    column `flex` takes the remaining width."""
    n = len(headers)
    widths = [max([width(headers[i])] + [max(width(w) for w in (str(r[i]).split() or [""])) for r in rows])
              for i in range(n)]  # at least the longest word
    natural = [max([width(headers[i])] + [width(str(r[i])) for r in rows]) for i in range(n)]
    for i in range(n):
        widths[i] = max(widths[i], min(natural[i], maxw.get(i, natural[i])))
    widths[flex] = natural[flex]
    budget = total - (3 * n + 1)
    while sum(widths) > budget:  # shrink the flex column down to FLEX_MIN first, then the widest other one
        others = [k for k in range(n) if k != flex and widths[k] > max(8, width(headers[k]))]
        if widths[flex] > FLEX_MIN or not others:
            if widths[flex] <= 8:
                break
            widths[flex] -= 1
        else:
            widths[max(others, key=lambda k: widths[k])] -= 1

    def rule(left, mid, right):
        return left + mid.join("─" * (w + 2) for w in widths) + right

    out = [rule("┌", "┬", "┐"), "│" + "│".join(f" {center(h, w)} " for h, w in zip(headers, widths)) + "│"]
    for row in rows:
        out.append(rule("├", "┼", "┤"))
        cells = [wrap_cell(str(c), w) for c, w in zip(row, widths)]
        for k in range(max(len(c) for c in cells)):
            out.append("│" + "│".join(f" {pad(c[k] if k < len(c) else '', w)} " for c, w in zip(cells, widths)) + "│")
    out.append(rule("└", "┴", "┘"))
    return out


def render_text(doc, total=120):
    """Doc -> box-drawing text, every line at most `total` columns wide."""
    lines = []
    for block in doc:
        kind = block[0]
        if kind == "title":
            lines.append(block[1])
        elif kind == "text":
            lines += wrap_cell(block[1], total)
        elif kind == "heading":
            lines += ["", block[1]]
        elif kind == "field":
            n = len(block[1]) + 2  # continuation lines start under the value
            lines += [(f"{block[1]}: " if k == 0 else " " * n) + ln
                      for k, ln in enumerate(wrap_cell(block[2], total - n))]
        elif kind == "table":
            _, headers, rows, flex, maxw = block
            lines += box(headers, rows, flex, maxw, total)
    return "\n".join(line.rstrip() for line in lines)


def md_cell(cell):
    cell = LEAD_RE.sub(lambda m: "└─" * (len(m.group(1)) // 2 + 1) + " ", str(cell))
    return cell.replace("|", "\\|")


def render_md(doc):
    """Doc -> Markdown: no wrapping, `|` escaped in cells."""
    lines = []
    for block in doc:
        kind = block[0]
        if kind == "title":
            lines.append(f"**{block[1]}**")
        elif kind == "text":
            lines.append(block[1])
        elif kind == "heading":
            lines += ["", f"### {block[1]}"]
        elif kind == "field":
            lines.append(f"**{block[1]}:** {block[2]}")
        elif kind == "table":
            _, headers, rows, _flex, _maxw = block
            lines += ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
            lines += ["| " + " | ".join(md_cell(c) for c in r) + " |" for r in rows]
    return "\n".join(line.rstrip() for line in lines)
