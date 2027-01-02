"""Guess which boolean settings gate registrations, from Lua source (stdlib only).

Content behind a setting is missing from a dump made without it, so the reports
would call it removed. This reads the source, so a finding is only a "may".
Followed: if branches, early returns, variables holding a setting, and calls to
functions that register. Not followed: dofile, and variables of other files
unless they are dotted globals in the same mod.
"""

import os
import re

import devroot  # noqa: F401
import lua_supply
import paths

REGISTER = {"register_node", "register_craftitem", "register_tool", "register_entity"}
ENGINE = ("core", "minetest")
YES = {"true", "yes", "y", "on", "1"}
UNKNOWN = object()


def is_yes(value):
    return str(value).strip().lower() in YES


def truthy(value):
    """True, False or UNKNOWN, by Lua's rules."""
    return value if value is UNKNOWN else value is not None and value is not False


class Scan:
    def __init__(self, path, text, mod):
        self.path, self.mod = path, mod
        lua = lua_supply.File(path, text, mod)
        self.lua, self.toks, self.match = lua, lua.toks, lua.match
        self.guards = []  # (first, end, condition range, negated)
        self.decls = []  # [name, first, end, [value ranges]]
        self.functions = []  # (name, is local, first, end)
        self.walk()
        self.calls = [c for c in lua.calls() if not self.defines(c[2])]

    def word(self, i):
        """The keyword, name or symbol at I; "" for strings and out of range."""
        return self.toks[i][1] if 0 <= i < len(self.toks) and self.toks[i][0] != "str" else ""

    def chain_start(self, i):
        while self.word(i - 1) in (".", ":"):
            i -= 2
        return i

    def defines(self, i):
        return self.word(self.chain_start(i) - 1) == "function"

    # ------------------------------------------------------------ blocks

    def walk(self):
        """Record what each `if` guards, and where variables and functions live."""
        def frame(kind, i):
            return {"kind": kind, "at": i, "decls": [], "early": [], "conds": [], "body": None, "returns": False}

        def close(f, end):
            for decl in f["decls"]:
                decl[2] = end
            self.guards += [(a, end, cond, True) for a, cond in f["early"]]
            f["decls"], f["early"] = [], []

        def branch(f, end):
            if f["body"] is None:
                return
            # An `else` body has no condition of its own.
            own = f["conds"] if f["else"] else f["conds"][:-1]
            self.guards += [(f["body"], end, c, True) for c in own]
            if not f["else"]:
                self.guards.append((f["body"], end, f["conds"][-1], False))
            close(f, end)

        stack = [frame("file", 0)]
        depth = 0  # of table constructors
        for i in range(len(self.toks)):
            word, top = self.word(i), stack[-1]
            if word in ("{", "}"):
                depth += 1 if word == "{" else -1
            elif word in ("if", "do", "repeat", "function"):
                f = frame(word, i)
                f["else"] = False
                stack.append(f)
                if word == "function":
                    self.function(i, f, stack[-2])
            elif word == "elseif":
                branch(top, i)
                top["body"], top["at"] = None, i
            elif word == "then":
                top["conds"].append((top["at"] + 1, i))
                top["body"] = i + 1
            elif word == "else":
                branch(top, i)
                top["body"], top["else"] = i + 1, True
            elif word == "return":
                for f in reversed(stack):
                    if f["kind"] != "do":
                        f["returns"] = True
                        break
            elif word in ("end", "until") and len(stack) > 1:
                f = stack.pop()
                if f["kind"] == "if":
                    plain = len(f["conds"]) == 1 and not f["else"]
                    branch(f, i)
                    if plain and f["returns"]:
                        stack[-1]["early"].append((i + 1, f["conds"][0]))
                else:
                    close(f, i)
                    if f["kind"] == "function" and f.get("name"):
                        self.functions.append((f["name"], f["local"], f["at"], i))
            elif word == "local" and self.word(i + 1) != "function":
                self.local(i, top)
            elif word == "for":
                j = i + 1
                while self.word(j) not in ("=", "in", ""):
                    self.declare(self.word(j), j, top, None)
                    j += 1
            elif (word == "=" and not depth and self.toks[i - 1][0] == "name"
                  and self.word(self.chain_start(i - 1) - 1) not in ("local", ",")):
                self.assign(i, top)
        while stack:
            close(stack.pop(), len(self.toks))

    def declare(self, name, at, frame, value):
        decl = [name, at, len(self.toks), [value] if value else []]
        self.decls.append(decl)
        frame["decls"].append(decl)

    def local(self, i, frame):
        j, names = i + 1, []
        while j < len(self.toks) and self.toks[j][0] == "name":
            names.append(self.word(j))
            if self.word(j + 1) != ",":
                break
            j += 2
        value = None
        if len(names) == 1 and self.word(j + 1) == "=":
            value = (j + 2, self.lua.expression_end(j + 2))
        for name in names:
            self.declare(name, value[1] if value else j + 1, frame, value)

    def assign(self, i, frame):
        start = self.chain_start(i - 1)
        name = "".join(self.word(k) for k in range(start, i))
        if self.word(i + 1) == "function":
            return
        value = (i + 1, self.lua.expression_end(i + 1))
        decl = self.lookup(name, i)
        if decl:
            decl[3].append(value)
        else:
            self.decls.append([name, 0, len(self.toks), [value]])

    def function(self, i, frame, parent):
        j, name = i + 1, ""
        while self.word(j) not in ("(", ""):
            name += self.word(j)
            j += 1
        local = self.word(i - 1) == "local"
        if not name and self.word(i - 1) == "=":
            name = "".join(self.word(k) for k in range(self.chain_start(i - 2), i - 1))
            local = self.word(self.chain_start(i - 2) - 1) == "local"
        frame["name"], frame["local"] = name, local
        if local and name:
            self.declare(name, i, parent, None)
        for k in range(j + 1, self.match.get(j, j)):
            if self.toks[k][0] == "name":
                self.declare(self.word(k), k, frame, None)

    # ------------------------------------------------------------ values

    def lookup(self, name, at):
        found = [d for d in self.decls if d[0] == name and d[1] <= at < d[2]]
        return max(found, key=lambda d: d[1]) if found else None

    def read_at(self, i):
        """(method, setting, default) of a `core.settings:get*(...)` call at I."""
        if not (self.word(i) in ENGINE and self.word(i + 1) == "." and self.word(i + 2) == "settings"
                and self.word(i + 3) == ":" and self.word(i + 4) in ("get", "get_bool")
                and self.word(i + 5) == "(" and i + 6 < len(self.toks) and self.toks[i + 6][0] == "str"):
            return None
        default = {"true": True, "false": False}.get(self.word(i + 8)) if self.word(i + 7) == "," else None
        return self.word(i + 4), self.toks[i + 6][1], default

    def reads(self, rng, shared, seen=()):
        """{(setting, read with get_bool)} that the value at RNG depends on."""
        out, i = set(), rng[0]
        while i < rng[1]:
            read = self.read_at(i)
            if read:
                out.add((read[1], read[0] == "get_bool"))
            elif self.toks[i][0] == "name" and self.word(i - 1) not in (".", ":"):
                j, name = i, self.word(i)
                while self.word(j + 1) == "." and j + 2 < rng[1]:
                    j += 2
                    name += "." + self.word(j)
                decl = self.lookup(name, i)
                if decl and id(decl) not in seen:
                    for value in decl[3]:
                        out |= self.reads(value, shared, seen + (id(decl),))
                elif not decl:
                    out |= shared.get(name, set())
                i = j
            i += 1
        return out

    def booleans(self, shared):
        """Settings read as text that the code treats as yes or no."""
        out = set()
        for i in range(len(self.toks)):
            if self.word(i) == "is_yes" and i + 1 in self.match:
                out |= self.reads((i + 2, self.match[i + 1]), shared)
            elif self.word(i) in ("==", "~=") and i + 1 < len(self.toks) and self.toks[i + 1][1] in ("true", "false"):
                start = i - 1
                if self.word(start) == ")":
                    opened = [a for a, b in self.match.items() if b == start]
                    start = self.chain_start(opened[0] - 1) if opened else start
                out |= self.reads((start, i), shared)
        return {name for name, _ in out}

    def evaluate(self, rng, conf, seen=()):
        """The value at RNG with the settings of CONF; UNKNOWN when unsure."""
        pos = [rng[0]]

        def peek():
            return self.word(pos[0]) if pos[0] < rng[1] else ""

        def binary_or():
            value = binary_and()
            while peek() == "or":
                pos[0] += 1
                other = binary_and()
                if truthy(value) is False:
                    value = other
                elif value is UNKNOWN:
                    value = True if truthy(other) is True else UNKNOWN
            return value

        def binary_and():
            value = comparison()
            while peek() == "and":
                pos[0] += 1
                other = comparison()
                if truthy(value) is True:
                    value = other
                elif value is UNKNOWN:
                    value = False if truthy(other) is False else UNKNOWN
            return value

        def comparison():
            value = unary()
            while peek() in ("==", "~="):
                negated = peek() == "~="
                pos[0] += 1
                other = unary()
                if value is UNKNOWN or other is UNKNOWN:
                    value = UNKNOWN
                else:
                    value = (type(value) is type(other) and value == other) != negated
            return value

        def unary():
            if peek() != "not":
                return primary()
            pos[0] += 1
            value = truthy(unary())
            return value if value is UNKNOWN else not value

        def primary():
            i = pos[0]
            if i >= rng[1]:
                return UNKNOWN
            if self.toks[i][0] in ("str", "num"):
                pos[0] += 1
                return self.toks[i][1]
            if self.word(i) in ("true", "false", "nil"):
                pos[0] += 1
                return {"true": True, "false": False, "nil": None}[self.word(i)]
            if self.word(i) == "(" and i in self.match:
                pos[0] = self.match[i] + 1
                return self.evaluate((i + 1, self.match[i]), conf, seen)
            read = self.read_at(i)
            if read:
                pos[0] = self.match[i + 5] + 1
                method, name, default = read
                if name not in conf:
                    return default
                return is_yes(conf[name]) if method == "get_bool" else conf[name]
            j, name = i, self.word(i)
            while self.word(j + 1) in (".", ":") and j + 2 < rng[1]:
                name += self.word(j + 1) + self.word(j + 2)
                j += 2
            if self.word(j + 1) == "(" and j + 1 in self.match:
                pos[0] = self.match[j + 1] + 1
                if name.split(".")[-1] != "is_yes":
                    return UNKNOWN
                value = self.evaluate((j + 2, self.match[j + 1]), conf, seen)
                return value if value is UNKNOWN else value is True or is_yes(value)
            pos[0] = j + 1
            decl = self.lookup(name, i)
            # A reassigned variable depends on the path taken.
            if decl and len(decl[3]) == 1 and id(decl) not in seen:
                return self.evaluate(decl[3][0], conf, seen + (id(decl),))
            return UNKNOWN

        value = binary_or()
        return value if pos[0] >= rng[1] else UNKNOWN


def find(files, conf=None):
    """Registrations behind a boolean setting, in FILES of (path, text, mod).

    Each is a dict: settings, path, line, name, regex (both None when computed)
    and taken (whether CONF lets the code run: True, False or UNKNOWN).
    """
    conf = conf or {}
    scans = [Scan(*f) for f in files]
    shared = {}  # mod -> {dotted global: reads}
    for s in scans:
        for name, first, _, values in s.decls:
            if first == 0 and "." in name:
                for value in values:
                    shared.setdefault(s.mod, {}).setdefault(name, set()).update(s.reads(value, {}))
    boolean = set()
    for s in scans:
        boolean |= s.booleans(shared.get(s.mod, {}))

    def engine(callee):
        parts = callee.split(".")
        return len(parts) == 2 and parts[0] in ENGINE and parts[1] in REGISTER

    # Functions that register: calls to them are registrations too.
    helpers, own = set(), {}
    for s in scans:
        for name, local, first, end in s.functions:
            if any(engine(c[0]) and first < c[2] < end for c in s.calls):
                (own.setdefault(s.path, set()) if local else helpers).add(name.replace(":", "."))

    out = []
    for s in scans:
        mine = shared.get(s.mod, {})
        for callee, args, i, _ in s.calls:
            direct = engine(callee)
            if not (direct or callee in helpers or callee in own.get(s.path, ())):
                continue
            settings, taken = set(), True
            for first, end, cond, negated in s.guards:
                if not first <= i < end:
                    continue
                names = {n for n, is_bool in s.reads(cond, mine) if is_bool or n in boolean}
                if not names:
                    continue
                settings |= names
                value = truthy(s.evaluate(cond, conf))
                if value is not UNKNOWN and negated:
                    value = not value
                if value is False or taken is False:
                    taken = False
                elif value is UNKNOWN:
                    taken = UNKNOWN
            if settings:
                name, regex = s.lua.value_of(args[0]) if direct and args else (None, None)
                out.append({"settings": sorted(settings), "path": s.path, "line": s.toks[i][2],
                            "name": name, "regex": regex, "taken": taken})
    return out


def suspects(sites, registered, conf, matching):
    """{setting: ["path:line"]} of the SITES whose content may be missing.

    A readable name is checked against REGISTERED, the dump's names. A computed
    one cannot be, so CONF decides. MATCHING(regex) lists the names that match.
    """
    out = {}
    for site in sites:
        # The project's own values rule this code out, so its absence is chosen.
        if site["taken"] is False and all(n in conf for n in site["settings"]):
            continue
        if site["name"]:
            missing = site["name"] not in registered
        elif site["regex"]:
            missing = not matching(site["regex"])
        else:
            enabled = any(is_yes(conf.get(n, "")) for n in site["settings"])
            missing = site["taken"] is False or (site["taken"] is UNKNOWN and not enabled)
        if missing:
            for name in site["settings"]:
                out.setdefault(name, []).append("%s:%d" % (site["path"], site["line"]))
    return out


def read_conf(project, env=None):
    """{key: value} the dumps' server gets from the project, later lines winning."""
    texts = []
    for path in project.layers("headless_conf"):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                texts.append(f.read())
        except OSError:
            pass
    texts.append(paths.getenv("HEADLESS_CONF", env))
    pairs = (line.split("=", 1) for text in texts for line in text.splitlines() if "=" in line)
    return {k.strip(): v.strip() for k, v in pairs if not k.strip().startswith("#")}


def warnings(game_repo, commit, registered):
    """Warning lines about the source at COMMIT, whose dump registers REGISTERED."""
    import survival  # it imports this module

    try:
        project = paths.load(game_repo=game_repo)
        skip = survival.Config(project.survival).ignore_mods | {os.path.basename(project.baked_mod)}
    except (OSError, ValueError):
        return []
    mods = project.rel(project.mods_dir)
    files = survival.Source(game_repo, mods, skip).texts(commit)
    conf = read_conf(project)
    found = suspects(find(files or [], conf), registered, conf,
                     lambda rx: [n for n in registered if re.fullmatch(rx, n)])
    target = project.rel(project.headless_conf)
    out = []
    for name, places in sorted(found.items()):
        where = ", ".join(places[:3]) + (" and %d more" % (len(places) - 3) if len(places) > 3 else "")
        out.append("The setting `%s` may gate registrations (%s), so names behind it may look removed "
                   "when they are not. To check, set it in `%s` and dump again "
                   "(docs/migration/SURVIVAL.md, Setting-Gated Content)." % (name, where, target))
    return out
