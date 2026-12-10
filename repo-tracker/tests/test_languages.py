from __future__ import annotations

import pytest

from repo_tracker.graph.codeowners import owners_of, parse_rules
from repo_tracker.graph.languages import is_test_file, language_of, parse


def symbols(facts):
    return [(s.kind, s.qualname) for s in facts.symbols]


def test_python():
    f = parse("pkg/tests/test_a.py", b"""import os, a.b as c
from . import x
from ..m import (p, q as r)
from z import *
class T:
    @dec
    def test_one(self):
        helper(1).go()
    def setup(self): pass
def test_two():
    def inner(): os.path.join()
    inner()
print('x')
""")
    assert f.lang == "python" and f.namespace is None
    assert symbols(f) == [("class", "T"), ("test", "T.test_one"), ("method", "T.setup"), ("test", "test_two"),
                          ("function", "test_two.inner")]
    assert f.imports == {"os", "a.b", ".x", "..m.p", "..m.q", "z"}
    assert f.calls == {("", "print"), ("T.test_one", "helper"), ("T.test_one", "go"), ("test_two", "inner"),
                       ("test_two.inner", "join")}
    t = f.symbols[1]
    assert (t.name, t.line_start, t.line_end) == ("test_one", 7, 8) and len(t.digest) == 16
    # test-like names outside test files are ordinary functions
    assert symbols(parse("pkg/core.py", b"def test_mode(): pass\n")) == [("function", "test_mode")]


def test_javascript_and_typescript():
    f = parse("web/a.test.ts", b"""import {f} from './f';
export {g} from './g';
const r = require('./h');
describe('math', () => { it('adds 1.5', () => { f(1); }); });
export const k = async (x) => new Thing(x);
const n = 5;
class A { m() { this.h() } }
function plain() { obj.go(); }
""")
    assert f.lang == "typescript"
    assert symbols(f) == [("test", "math.adds 1 5"), ("function", "k"), ("class", "A"), ("method", "A.m"),
                          ("function", "plain")]
    assert f.imports == {"./f", "./g", "./h"}
    assert ("math.adds 1 5", "f") in f.calls and ("k", "Thing") in f.calls and ("plain", "go") in f.calls
    assert parse("ui/App.tsx", b"export function App() { return <div onClick={() => go()} />; }").lang == "tsx"
    assert parse("x.mjs", b"export default function () {}").symbols == []


def test_java():
    f = parse("src/test/java/a/b/CTest.java", b"""package a.b;
import static a.b.C.m;
import a.b.*;
class CTest {
  @Test void t() { foo(); new Bar<X>(); }
  CTest() {}
  void o(int a) {} void o() {}
}""")
    assert f.namespace == "a.b" and f.imports == {"a.b.C.m", "a.b.*"}
    assert symbols(f) == [("class", "CTest"), ("test", "CTest.t"), ("method", "CTest.CTest"), ("method", "CTest.o"),
                          ("method", "CTest.o#2")]
    assert f.symbols[-1].name == "o"
    assert f.calls == {("CTest.t", "foo"), ("CTest.t", "Bar")}


def test_csharp():
    f = parse("src/C.cs", b"""using System.IO; using X = A.B;
namespace N.M { public class C { [Fact] public void T() { Foo(); obj.Bar<int>(); new Baz(); }
  void Local() { int Sq(int v) => v * v; Sq(2); } } }""")
    assert f.namespace == "N.M" and f.imports == {"System.IO", "A.B"}
    assert symbols(f) == [("class", "C"), ("test", "C.T"), ("method", "C.Local"), ("function", "C.Local.Sq")]
    assert f.calls == {("C.T", "Foo"), ("C.T", "Bar"), ("C.T", "Baz"), ("C.Local", "Sq")}


def test_cpp():
    f = parse("app/k.cpp", b"""#include "a.hpp"
#include <vector>
namespace n { class K { void m(); }; void K::m() { f(); o.g(); ns::h(); } struct F; }
int main() { return run(); }
""")
    assert f.imports == {"a.hpp", "vector"}
    assert symbols(f) == [("class", "K"), ("method", "K.m"), ("function", "main")]
    assert f.calls == {("K.m", "f"), ("K.m", "g"), ("K.m", "h"), ("main", "run")}


def test_languages_and_test_files():
    assert parse("README.md", b"# hi") is None
    assert language_of("a/B.H") == "cpp" and language_of("Makefile") is None
    for path in ("tests/x.py", "a/test_x.py", "a/x_test.py", "web/a.spec.ts", "src/FooTest.java", "e2e/run.js",
                 "src/FooTests.cs"):
        assert is_test_file(path), path
    for path in ("src/latest.py", "src/contest/x.py", "attest.js"):
        assert not is_test_file(path), path


@pytest.mark.parametrize(("path", "owners"), [
    ("billing/api.py", ["@billing"]), ("docs/x.md", ["@docs"]), ("a/docs/x.md", ["@docs"]),
    ("tools/build/x.py", ["@tools"]), ("src/x.py", ["@all"]), ("x.lock", ["@deps"]),
    ("api/v1/a.json", ["@api"]), ("api/a.json", ["@all"]),
])
def test_codeowners(path, owners):
    rules = parse_rules("""# comment
*            @all
*.lock       @deps   # inline comment
/billing/    @billing
docs/        @docs
tools/**/x.py @tools
api/*/a.json @api
""")
    assert owners_of(path, rules) == owners
    assert owners_of("x", []) == []
    assert ("docs/", ["@docs"]) in rules and len(rules) == 6
