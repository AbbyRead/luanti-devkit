"""Find where Lua source supplies items, nodes and entities (stdlib only).

A small tokenizer, not a parser: comments are skipped, brackets are matched, and
the arguments of known calls are read. A literal name gives a site; a name built
at run time gives a pattern; anything else is marked opaque.
"""

import re

TOKEN_RE = re.compile(
    r"""
    (?P<comment>--(?:\[(?P<ceq>=*)\[.*?(?:\](?P=ceq)\]|\Z)|[^\n]*))
  | (?P<long>\[(?P<eq>=*)\[.*?\](?P=eq)\])
  | (?P<str>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')
  | (?P<name>[A-Za-z_]\w*)
  | (?P<num>\d+(?:\.\d+)?)
  | (?P<sym>\.\.\.|\.\.|==|~=|<=|>=|::|[^\s])
""",
    re.S | re.X,
)
ITEM_RE = re.compile(r"^:?([A-Za-z0-9_]+:[A-Za-z0-9_]+)(?:\s.*)?$", re.S)
# From the game-side revival scripts: lines that hand things out.
LOOT_RE = re.compile(r"drop|loot|shop|reward|trade|give|add_item|chest|spawn", re.I)

OPEN = {"(": ")", "{": "}", "[": "]"}
GIVE_CALLS = {"add_item", "set_stack", "set_wielded_item", "give_item", "ItemStack"}
# A stack made only to compare or take is no supply.
TAKE_CALLS = {"contains_item", "remove_item", "room_for_item"}
PLACE_CALLS = {"set_node", "swap_node", "add_node", "bulk_set_node", "bulk_swap_node", "place_node"}
DROP_KEYS = {"drop", "drops", "tree_drop"}


def tokenize(text):
    """[(kind, value, line)] without comments; strings lose their quotes."""
    out, line, pos = [], 1, 0
    for m in TOKEN_RE.finditer(text):
        line += text.count("\n", pos, m.start())
        pos = m.start()
        kind = m.lastgroup
        if kind in ("ceq", "eq"):
            kind = "comment" if m.group("comment") else "long"
        if kind == "comment":
            continue
        value = m.group()
        if kind == "str":
            value = value[1:-1]
        elif kind == "long":
            kind, value = "str", value[len(m.group("eq")) + 2 : -len(m.group("eq")) - 2]
        out.append((kind, value, line))
    return out


def brackets(toks):
    """{open index: close index}."""
    stack, match = [], {}
    for i, (kind, value, _) in enumerate(toks):
        if kind != "sym":
            continue
        if value in OPEN:
            stack.append((OPEN[value], i))
        elif stack and value == stack[-1][0]:
            match[stack.pop()[1]] = i
    return match


def constants(toks):
    """{name: string} of locals set once to an item name, or a join of them."""
    sym = lambda i, v: 0 <= i < len(toks) and toks[i][0] == "sym" and toks[i][1] == v
    found, unsafe = {}, set()
    for i, (kind, value, line) in enumerate(toks):
        if value == "function" or value == "for":
            # Parameters and loop variables may shadow a constant.
            j = i + 1
            stop = (")",) if value == "function" else ("=", "in")
            while j < len(toks) and toks[j][1] not in stop:
                if toks[j][0] == "name":
                    unsafe.add(toks[j][1])
                j += 1
        if kind != "name" or not sym(i + 1, "=") or (i and toks[i - 1][1] in (".", ":", ",", "{", ";")):
            continue
        if not (i and toks[i - 1][1] == "local"):
            unsafe.add(value)
            continue
        j, parts = i + 2, []
        while j < len(toks):
            k, v, _ = toks[j]
            if k == "str":
                parts.append(v)
            elif k == "name" and v in found:
                parts.append(found[v])
            else:
                break
            j += 1
            if not sym(j, ".."):
                break
            j += 1
        # The expression has to end with its line.
        whole = parts and not sym(j - 1, "..") and (j >= len(toks) or toks[j][2] > toks[j - 1][2] or sym(j, ";"))
        text = "".join(parts)
        if whole and value not in found and ITEM_RE.match(text):
            found[value] = text
        else:
            unsafe.add(value)
    return {n: v for n, v in found.items() if n not in unsafe}


def substitute(toks):
    """TOKS with every use of a constant replaced by its string."""
    known = constants(toks)
    out = []
    for i, tok in enumerate(toks):
        if (tok[0] == "name" and tok[1] in known and not (i and toks[i - 1][1] in (".", ":", "local"))
                and not (i + 1 < len(toks) and toks[i + 1][1] == "=")):
            tok = ("str", known[tok[1]], tok[2])
        out.append(tok)
    return out


class File:
    def __init__(self, path, text, mod=""):
        self.path = path
        self.toks = substitute(tokenize(text))
        self.match = brackets(self.toks)
        self.lines = text.split("\n")
        self.sites = []  # (kind, name or None, regex or None, gate, line, api)
        self.opaque = set()  # kinds that have a computed target here
        self.mentions = {}  # name -> line, outside registration names
        self.loot = {}  # name -> line, on a line that hands things out
        self.dropping = set()  # registrations that set their own `drop`
        self.flags = set()
        self.stubs = set()  # entities that only remove themselves
        self.mod = mod

    # ------------------------------------------------------------ helpers

    def sym(self, i, value):
        return 0 <= i < len(self.toks) and self.toks[i][0] == "sym" and self.toks[i][1] == value

    def split(self, start, end):
        """Top level comma or semicolon separated ranges inside start..end."""
        out, i, first = [], start, start
        while i < end:
            if i in self.match:
                i = self.match[i] + 1
                continue
            if self.sym(i, ",") or self.sym(i, ";"):
                out.append((first, i))
                first = i + 1
            i += 1
        if first < end:
            out.append((first, end))
        return out

    def fields(self, rng):
        """{key: value range} of the table constructor at RNG."""
        start, end = rng
        if not (self.sym(start, "{") and self.match.get(start) == end - 1):
            return {}
        out = {}
        for a, b in self.split(start + 1, end - 1):
            if b - a > 2 and self.toks[a][0] == "name" and self.sym(a + 1, "="):
                out[self.toks[a][1]] = (a + 2, b)
        return out

    def value_of(self, rng):
        """(name, regex): a literal item name, a pattern, or (None, None)."""
        start, end = rng
        if start >= end:
            return None, None
        toks = self.toks[start:end]
        if len(toks) == 1 and toks[0][0] == "str":
            m = ITEM_RE.match(toks[0][1])
            return (m.group(1), None) if m else (None, None)
        if [t[1] for t in toks[:4]] == ["string", ".", "format", "("] and len(toks) > 4 and toks[4][0] == "str":
            parts = re.split(r"%[-\d.]*[a-zA-Z]", toks[4][1])
            return None, self.pattern(parts)
        pieces, i, first = [], start, start
        while i < end:
            if i in self.match:
                i = self.match[i] + 1
                continue
            if self.sym(i, ".."):
                pieces.append((first, i))
                first = i + 1
            i += 1
        pieces.append((first, end))
        if len(pieces) == 1:
            return None, None
        parts, literal = [""], True
        for a, b in pieces:
            if b - a == 1 and self.toks[a][0] == "str":
                parts[-1] += self.toks[a][1]
            else:
                literal = False
                parts.append("")
        if literal:
            m = ITEM_RE.match(parts[0])
            return (m.group(1), None) if m else (None, None)
        # An item string may end in a count: `name .. " " .. n`.
        for n, part in enumerate(parts):
            if " " in part and ":" in "".join(parts[: n + 1]):
                parts = parts[:n] + [part.split(" ")[0]]
                break
        return None, self.pattern(parts)

    def pattern(self, parts):
        """Regex for literal PARTS with gaps between; None when too open."""
        text = "".join(parts)
        if not re.match(r"^[A-Za-z0-9_:]+$", text) or not text.strip("_:"):
            return None
        body = "[A-Za-z0-9_]*".join(re.escape(p.lstrip(":")) for p in parts)
        if ":" not in text:  # a bare suffix or prefix: keep it to this mod
            body = re.escape(self.mod) + ":" + body
        elif not parts[0]:
            body = "[A-Za-z0-9_]*" + body[len("[A-Za-z0-9_]*") :]
        return body

    def values(self, rng, loose=False):
        """Every (name, regex) in RNG: one value, or the leaves of a table."""
        start, end = rng
        if self.sym(start, "{") and self.match.get(start) == end - 1:
            out = []
            for a, b in self.split(start + 1, end - 1):
                if b - a > 2 and self.toks[a][0] == "name" and self.sym(a + 1, "="):
                    if self.toks[a][1] in ("items", "name", "item", "output"):
                        out += self.values((a + 2, b), loose)
                else:
                    out += self.values((a, b), loose)
            return out
        found = self.value_of(rng)
        if found == (None, None) and loose and any(self.sym(i, "(") for i in range(start, end)):
            # A drop helper: `rarity_drops("mod:name 8", 8)`.
            names = [ITEM_RE.match(t[1]) for t in self.toks[start:end] if t[0] == "str"]
            return [(m.group(1), None) for m in names if m] or [found]
        return [found]

    def add(self, kind, rng, gate, line, api="", deep=True):
        found = self.values(rng, kind == "drop") if deep else [self.value_of(rng)]
        for name, regex in found:
            if name or regex:
                self.sites.append((kind, name, regex, gate, line, api))
            else:
                single = self.toks[rng[0] : rng[1]]
                if not (len(single) == 1 and single[0][0] in ("str", "num")):
                    self.opaque.add("%s:%s" % (kind, api) if api else kind)

    def expression_end(self, start):
        """End of the expression at START: a separator, a closer, or its line's end."""
        toks, stop = self.toks, start
        operators = {"..", "+", "-", "*", "/", "%", "^", ".", ":", "and", "or", "not", "==", "~=", "<=", ">=", "<", ">"}
        while stop < len(toks) and not (toks[stop][0] == "sym" and toks[stop][1] in (",", "}", ";", ")", "]", "=")):
            if stop > start and toks[stop][2] > toks[stop - 1][2]:
                # A statement has no comma to end it.
                if not any(t[0] != "str" and t[1] in operators for t in (toks[stop - 1], toks[stop])):
                    break
            stop = self.match.get(stop, stop) + 1
        return stop

    def removes_itself(self, rng):
        """Is the entity table at RNG only an on_activate that removes the object?"""
        table = self.fields(rng)
        if "on_activate" not in table:
            return False
        functions = [k for k, (a, _) in table.items() if self.toks[a][1] == "function"]
        a, b = table["on_activate"]
        if functions != ["on_activate"] or not (b - a > 3 and self.sym(a + 1, "(") and a + 1 in self.match):
            return False
        body = [t[1] for t in self.toks[self.match[a + 1] + 1 : b - 1] if t[1] != ";"]
        return body == [self.toks[a + 2][1], ".", "object", ":", "remove", "(", ")"]

    def stub_helper(self, calls, i, rng):
        """Names passed to the local helper around call I, whose name argument is RNG."""
        toks = self.toks
        words = [t[1] for t in toks[rng[0] : rng[1]] if t[0] == "name"]
        if len(words) != 1:
            return []
        for k in range(i - 1, 1, -1):
            if toks[k][1] == "function" and toks[k - 1][1] == "local" and self.sym(k + 2, "("):
                close = self.match.get(k + 2, k + 2)
                params = [t[1] for t in toks[k + 3 : close] if t[0] == "name"]
                if close < i and words[0] in params:
                    at = params.index(words[0])
                    found = [self.value_of(args[at])[0] for callee, args, _, _ in calls
                             if callee == toks[k + 1][1] and len(args) > at]
                    return [n for n in found if n]
                return []
        return []

    # ------------------------------------------------------------ scan

    def calls(self):
        """(dotted callee, argument ranges, name index, end index) per call."""
        toks = self.toks
        aliases = {}  # local c = core.get_content_id
        for i in range(len(toks) - 2):
            if toks[i][0] == "name" and self.sym(i + 1, "=") and toks[i + 2][1] in ("core", "minetest"):
                if self.sym(i + 3, ".") and i + 4 < len(toks) and not self.sym(i + 5, "("):
                    aliases[toks[i][1]] = toks[i + 4][1]
        for i, (kind, value, _) in enumerate(toks):
            if kind != "name" or i + 1 >= len(toks) or (i and toks[i - 1][1] == "function"):
                continue
            nxt = toks[i + 1]
            if self.sym(i + 1, "(") and i + 1 in self.match:
                end = self.match[i + 1]
                args = self.split(i + 2, end)
            elif self.sym(i + 1, "{") and i + 1 in self.match:
                end = self.match[i + 1]
                args = [(i + 1, end + 1)]
            elif nxt[0] == "str":
                end, args = i + 1, [(i + 1, i + 2)]
            else:
                continue
            chain, j = [value], i - 1
            while j > 0 and toks[j][1] in (".", ":") and toks[j - 1][0] == "name":
                chain.insert(0, toks[j - 1][1])
                j -= 2
            if len(chain) == 1:
                chain = [aliases.get(value, value)]
            yield ".".join(chain), args, i, end

    def scan(self):
        toks = self.toks
        calls = list(self.calls())
        hidden, gates, reg_names, taken = [], [], set(), []
        for callee, args, i, end in calls:
            last = callee.split(".")[-1]
            if last == "register_chatcommand" and any(t[1] == "privs" for t in toks[i:end]):
                hidden.append((i, end))
            if last in TAKE_CALLS:
                taken.append((i, end))
            if last in ("register_on_generated", "register_mapgen_script"):
                self.flags.add("mapgen")
            if last == "set_data":
                self.flags.add("set_data")
            if last == "register_entity" and len(args) > 1 and self.removes_itself(args[1]):
                self.stubs.update(self.stub_helper(calls, i, args[0]))
            if (last.startswith("register") and len(args) > 1 and not re.search("craft$|alias|recycle|lbm|abm", last)
                    and args[0][1] - args[0][0] == 1 and toks[args[0][0]][0] == "str"):
                m = ITEM_RE.match(toks[args[0][0]][1])
                if m:
                    ns = "entity" if "entity" in last else "item"
                    if ns == "entity" and self.removes_itself(args[1]):
                        self.stubs.add(m.group(1))
                    gates.append((i, end, (ns, m.group(1))))
                    reg_names.add(args[0][0])

        def gate_of(i):
            inside = [g for a, b, g in gates if a <= i <= b]
            return inside[-1] if inside else None

        def skipped(i):
            return any(a <= i <= b for a, b in hidden)

        for callee, args, i, end in calls:
            last = callee.split(".")[-1]
            line = toks[i][2]
            if skipped(i) or not args:
                continue
            gate = gate_of(i)
            if last == "register_craft":
                api = callee.split(".")[0]
                api = "core" if api in ("core", "minetest") else api
                out = self.fields(args[0]).get("output")
                if out:
                    self.add("recipe", out, None, line, api)
                elif not self.sym(args[0][0], "{"):
                    self.opaque.add("recipe:" + api)
            elif last.startswith("register") and "recycle" in last and len(args) > 1:
                items = [n for n, _ in self.values(args[0]) if n]
                gate = ("item", items[0]) if len(items) == 1 else None
                for k in range(args[1][0], args[1][1] - 2):
                    if toks[k][1] == "recycle_into" and self.sym(k + 1, "="):
                        stop = self.match.get(k + 2, k + 2) + 1
                        self.add("recipe", (k + 2, stop), gate, toks[k][2], "recycle")
            elif last in GIVE_CALLS:
                if any(a <= i <= b for a, b in taken):
                    continue
                if last == "ItemStack":
                    self.add("give", args[0], gate, line, deep=False)
                elif last == "set_stack":
                    if len(args) > 2:
                        self.add("give", args[2], gate, line, deep=False)
                else:
                    for arg in args:
                        name, regex = self.value_of(arg)
                        if name or regex:
                            self.sites.append(("give", name, regex, gate, line, ""))
                        elif toks[arg[0]][1] != "ItemStack":
                            self.opaque.add("give")
            elif last == "set_name":
                # Only a written name: a computed one is usually a copy of another stack.
                name, _ = self.value_of(args[0])
                if name:
                    self.sites.append(("give", name, None, gate, line, ""))
            elif last in PLACE_CALLS:
                for k in range(i, end):
                    if toks[k][1] == "name" and self.sym(k + 1, "="):
                        stop = k + 2
                        while stop < end and not (toks[stop][1] in (",", "}") and toks[stop][0] == "sym"):
                            stop = self.match.get(stop, stop) + 1
                        self.add("place", (k + 2, stop), gate, toks[k][2], deep=False)
                        break
                else:
                    self.opaque.add("place")
            elif last == "get_content_id":
                self.add("content_id", args[0], gate, line, deep=False)
            elif last == "add_entity":
                if len(args) > 1:
                    self.add("spawn", args[1], gate, line, deep=False)
            elif last in ("register_ore", "register_decoration"):
                table = self.fields(args[0])
                for key in ("ore", "decoration"):
                    if key in table:
                        self.add("mapgen", table[key], None, line)

        for i, (kind, value, line) in enumerate(toks):
            if skipped(i):
                continue
            if kind == "name" and value in DROP_KEYS and self.sym(i + 1, "=") and i + 2 < len(toks):
                stop = self.expression_end(i + 2)
                gate = gate_of(i)
                if gate:
                    self.dropping.add(gate[1])
                self.add("drop", (i + 2, stop), gate, line)
            elif kind == "str" and i not in reg_names:
                m = ITEM_RE.match(value)
                if m:
                    self.mentions.setdefault(m.group(1), line)
                    # Loot words inside the name itself do not count.
                    text = self.lines[line - 1].replace(value, "")
                    if LOOT_RE.search(text) and "register_" not in text:
                        self.loot.setdefault(m.group(1), line)
        self.toks = self.match = self.lines = None  # keep only the results
        return self


def scan_file(path, text, mod=""):
    return File(path, text, mod).scan()
