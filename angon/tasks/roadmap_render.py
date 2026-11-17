"""Text renderers for a roadmap Doc (see angon.tasks.roadmap): box-drawing text fitted to a width, or Markdown.

Doc = list of blocks, no layout, no width:
  ("title", text) | ("heading", text) | ("text", text) | ("field", label, value)
  | ("table", headers, rows, flex_col, maxw)      rows = list[list[str]]; maxw = {col: max width}
  | ("toc", [(anchor, label)])                    links to the sections below (HTML only; text and Markdown skip it)
  | ("details", anchor, summary, open, subdoc)    a collapsible section holding a Doc (text and Markdown: heading + subdoc)
A task cell may start with a sub-task lead "  " * (depth - 1) + "└ "; Markdown writes it as "└─" * depth + " ".
Nothing here knows about tasks.
"""
import html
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
        elif kind == "details":
            lines += ["", block[2], render_text(block[4], total)]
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
        elif kind == "details":
            lines += ["", f"## {block[2]}", render_md(block[4])]
    return "\n".join(line.rstrip() for line in lines)


CSS = """
:root { --bg:#fff; --fg:#1f2328; --muted:#656d76; --line:#d0d7de; --head:#f6f8fa; --accent:#0969da; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#0d1117; --fg:#e6edf3; --muted:#8b949e; --line:#30363d; --head:#161b22; --accent:#58a6ff; }
}
body { background:var(--bg); color:var(--fg); font:15px/1.5 system-ui, sans-serif; margin:0 auto; max-width:72rem;
  padding:1rem 16px 3rem; }
a { color:var(--accent); }
nav a { margin-right:1rem; }
details { border:1px solid var(--line); border-radius:6px; margin:1rem 0; padding:0 1rem; }
summary { cursor:pointer; font-weight:600; padding:.6rem 0; }
table { border-collapse:collapse; margin:.5rem 0 1rem; width:100%; }
th, td { border:1px solid var(--line); padding:.3rem .6rem; text-align:left; vertical-align:top; }
th { background:var(--head); }
.wrap { overflow-x:auto; }
footer { color:var(--muted); font-size:13px; margin-top:2rem; }
"""
SCRIPT = """
try {
  var o = "roadmap-open", s = JSON.parse(sessionStorage.getItem(o) || "{}");
  document.querySelectorAll("details").forEach(function (d) {
    if (d.id in s) d.open = s[d.id];
    d.addEventListener("toggle", function () { s[d.id] = d.open; sessionStorage.setItem(o, JSON.stringify(s)); });
  });
  var k = "roadmap-scroll", y = sessionStorage.getItem(k);
  if (y) window.scrollTo(0, +y);
  window.addEventListener("scroll", function () { sessionStorage.setItem(k, window.scrollY); });
} catch (e) {}
"""
REFRESH_SECONDS = 30


def esc(text):
    return html.escape(str(text), quote=True)


def html_cell(cell):
    """Escaped cell; a sub-task lead ('  └ ') becomes an indent."""
    cell = str(cell)
    m = LEAD_RE.match(cell)
    if not m:
        return esc(cell)
    indent = len(m.group(1)) // 2 + 1
    return f'<span style="margin-left:{indent * 1.2:g}em">└ </span>{esc(cell[m.end():])}'


def html_blocks(doc, level=2):
    out = []
    for block in doc:
        kind = block[0]
        if kind == "title":
            out.append(f"<h{level}>{esc(block[1])}</h{level}>")
        elif kind == "heading":
            out.append(f"<h{level + 1}>{esc(block[1])}</h{level + 1}>")
        elif kind == "text":
            if block[1].strip():
                out.append(f"<p>{esc(block[1])}</p>")
        elif kind == "field":
            out.append(f"<p><b>{esc(block[1])}:</b> {esc(block[2])}</p>")
        elif kind == "table":
            _, headers, rows, _flex, _maxw = block
            head = "".join(f"<th>{esc(h)}</th>" for h in headers)
            body = "".join("<tr>" + "".join(f"<td>{html_cell(c)}</td>" for c in r) + "</tr>" for r in rows)
            out.append(f'<div class="wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')
        elif kind == "toc":
            out.append("<nav>" + "".join(f'<a href="#{esc(a)}">{esc(label)}</a>' for a, label in block[1]) + "</nav>")
        elif kind == "details":
            _, anchor, summary, is_open, sub = block
            out.append(f'<details id="{esc(anchor)}"{" open" if is_open else ""}><summary>{esc(summary)}</summary>'
                       + "".join(html_blocks(sub, level + 1)) + "</details>")
    return out


def render_html(doc, generated_at, title="Roadmap"):
    """Doc -> one self-contained HTML page: inline style (light/dark), refresh every REFRESH_SECONDS, scroll position
    kept in sessionStorage, every text escaped, footer 'generated at <generated_at>'."""
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<meta http-equiv="refresh" content="{REFRESH_SECONDS}"><title>{esc(title)}</title>'
            f"<style>{CSS}</style></head><body><h1>{esc(title)}</h1>\n" + "\n".join(html_blocks(doc))
            + f"\n<footer>generated at {esc(generated_at)}</footer>\n<script>{SCRIPT}</script></body></html>\n")
