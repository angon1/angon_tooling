"""Shell splitting shared by the shlex-based guards (env, tmp, tooling); git.py has its own parser."""
import re
import shlex

OPERATORS = {";", "&&", "||", "|", "&", "(", ")", ";;", "|&"}
# a heredoc, opener line to delimiter line; group 1 = the opener line (sub(r"\1") keeps its redirects)
HEREDOC_RE = re.compile(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*)\n.*?\n\s*\3[ \t]*(?=\n|$)", re.S)


def simple_commands(command, skip=()):
    """Split a command line on the shell operators into simple commands (lists of words). Words in `skip` are
    dropped at the start of a command. None = unparseable (unbalanced quotes)."""
    lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        tokens = list(lex)
    except ValueError:
        return None
    out, cur = [], []
    for t in tokens:
        if t in OPERATORS:
            if cur:
                out.append(cur)
            cur = []
        elif cur or t not in skip:
            cur.append(t)
    if cur:
        out.append(cur)
    return out
