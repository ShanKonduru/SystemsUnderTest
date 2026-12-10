"""Source files to facts, with tree-sitter: the symbols a file defines and the imports and calls it makes.

Supported: Python, JavaScript (and JSX), TypeScript (and TSX), Java, C#, C++ (and C headers). Facts are syntactic:
a call is recorded by the callee's name ("save" for obj.save()), an import by the text written; both are resolved
against the repository's files when the graph is queried (see query.py), so the parser needs no other file.

Symbol kinds: class (also interface, struct, enum, record), function, method, test. A test is a function in a test
file named test*, a method annotated as a test (@Test, [Fact], [TestMethod], ...), or a JS/TS it()/test() block.
"""

from __future__ import annotations

import hashlib
import posixpath
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache

import tree_sitter as ts

EXTENSIONS = {
    ".py": "python", ".pyi": "python",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".mts": "typescript", ".cts": "typescript", ".tsx": "tsx",
    ".java": "java", ".cs": "csharp",
    ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp", ".hxx": "cpp", ".h": "cpp",
}
IDENTIFIERS = {"identifier", "property_identifier", "field_identifier", "type_identifier",
               "private_property_identifier", "namespace_identifier", "shorthand_property_identifier"}
_TEST_FILE = re.compile(r"(^|/)(tests?|__tests__|specs?|e2e)/|(^|/)test_[^/]*\.py$|_test\.py$|\.(test|spec)\.[^/]+$"
                        r"|(Tests?|Spec)\.(java|cs)$")
_CS_TEST_ATTR = re.compile(r"\b(Test|Fact|Theory|TestMethod|TestCase|DataTestMethod)\b")
_JAVA_TEST_ANNOTATION = re.compile(r"@(Test|ParameterizedTest|RepeatedTest|TestFactory)\b")


@dataclass(frozen=True)
class Symbol:
    kind: str
    name: str
    qualname: str
    line_start: int
    line_end: int
    digest: str


@dataclass
class Facts:
    lang: str
    namespace: str | None = None
    symbols: list[Symbol] = field(default_factory=list)
    imports: set[str] = field(default_factory=set)
    calls: set[tuple[str, str]] = field(default_factory=set)   # (caller qualname, "" = file level; callee name)


def language_of(path: str) -> str | None:
    return EXTENSIONS.get(posixpath.splitext(path)[1].lower())


def is_test_file(path: str) -> bool:
    return bool(_TEST_FILE.search(path))


@cache
def _parser(lang: str) -> ts.Parser:
    if lang == "python":
        import tree_sitter_python as grammar
        return ts.Parser(ts.Language(grammar.language()))
    if lang == "javascript":
        import tree_sitter_javascript as grammar
        return ts.Parser(ts.Language(grammar.language()))
    if lang in ("typescript", "tsx"):
        import tree_sitter_typescript as grammar
        return ts.Parser(ts.Language(grammar.language_tsx() if lang == "tsx" else grammar.language_typescript()))
    if lang == "java":
        import tree_sitter_java as grammar
        return ts.Parser(ts.Language(grammar.language()))
    if lang == "csharp":
        import tree_sitter_c_sharp as grammar
        return ts.Parser(ts.Language(grammar.language()))
    import tree_sitter_cpp as grammar
    return ts.Parser(ts.Language(grammar.language()))


# ---------------------------------------------------------------------- node helpers
def _text(node: ts.Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node is not None and node.text is not None else ""


def tail(node: ts.Node | None) -> str | None:
    """The last name in an expression: obj.save -> save, ns::f -> f, List<T> -> List."""
    while node is not None:
        if node.type in IDENTIFIERS:
            return _text(node)
        for name in ("name", "property", "field", "attribute"):
            child = node.child_by_field_name(name)
            if child is not None:
                node = child
                break
        else:
            named = [c for c in node.named_children if c.type not in ("type_arguments", "type_argument_list")]
            if not named or node.type in ("this", "super", "call_expression", "call", "invocation_expression"):
                return None
            node = named[-1] if node.type.startswith(("scoped", "qualified", "nested")) else named[0]
    return None


def _string(node: ts.Node | None) -> str | None:
    if node is None or node.type not in ("string", "string_literal", "system_lib_string", "template_string"):
        return None
    return _text(node).strip("\"'`<>")


def _first_arg(call: ts.Node) -> ts.Node | None:
    args = call.child_by_field_name("arguments")
    named = args.named_children if args is not None else []
    return named[0] if named else None


# ---------------------------------------------------------------------- per-language rules
@dataclass(frozen=True)
class Rules:
    classes: frozenset[str]
    functions: frozenset[str]
    calls: frozenset[str]
    imports: frozenset[str]
    namespaces: frozenset[str] = frozenset()
    function_name: Callable[[ts.Node], str | None] = lambda n: tail(n.child_by_field_name("name"))
    class_name: Callable[[ts.Node], str | None] = lambda n: tail(n.child_by_field_name("name"))
    callee: Callable[[ts.Node], str | None] = lambda n: tail(n.child_by_field_name("function"))
    import_targets: Callable[[ts.Node], list[str]] = lambda n: []
    marked_test: Callable[[ts.Node], bool] = lambda n: False


def _py_imports(node: ts.Node) -> list[str]:
    if node.type == "import_statement":
        return [_text(c.child_by_field_name("name") if c.type == "aliased_import" else c)
                for c in node.named_children if c.type in ("dotted_name", "aliased_import")]
    module = _text(node.child_by_field_name("module_name"))
    names = [_text(c.child_by_field_name("name") if c.type == "aliased_import" else c)
             for c in node.children_by_field_name("name")]
    if not names:                                   # from x import *
        return [module]
    joiner = "" if module.endswith(".") else "."
    return [module + joiner + n for n in names]


def _js_function_name(node: ts.Node) -> str | None:
    if node.type == "variable_declarator":
        value = node.child_by_field_name("value")
        if value is None or value.type not in ("arrow_function", "function_expression", "function",
                                               "generator_function"):
            return None
    return tail(node.child_by_field_name("name"))


def _js_callee(node: ts.Node) -> str | None:
    return tail(node.child_by_field_name("constructor" if node.type == "new_expression" else "function"))


def _js_imports(node: ts.Node) -> list[str]:
    if node.type == "call_expression":           # require("x")
        fn = node.child_by_field_name("function")
        target = _string(_first_arg(node)) if fn is not None and _text(fn) == "require" else None
        return [target] if target else []
    target = _string(node.child_by_field_name("source"))
    return [target] if target else []


def _java_callee(node: ts.Node) -> str | None:
    if node.type == "object_creation_expression":
        return tail(node.child_by_field_name("type"))
    return tail(node.child_by_field_name("name"))


def _java_imports(node: ts.Node) -> list[str]:
    text = re.sub(r"^\s*import\s+(static\s+)?|;\s*$", "", _text(node))
    return [re.sub(r"\s+", "", text)]


def _java_test(node: ts.Node) -> bool:
    return any(c.type == "modifiers" and _JAVA_TEST_ANNOTATION.search(_text(c)) for c in node.children)


def _cs_callee(node: ts.Node) -> str | None:
    if node.type == "object_creation_expression":
        return tail(node.child_by_field_name("type"))
    return tail(node.child_by_field_name("function"))


def _cs_imports(node: ts.Node) -> list[str]:
    text = re.sub(r"^\s*(global\s+)?using\s+(static\s+)?|;\s*$", "", _text(node))
    return [re.sub(r"\s+", "", text.split("=")[-1])]


def _cs_test(node: ts.Node) -> bool:
    return any(c.type == "attribute_list" and _CS_TEST_ATTR.search(_text(c)) for c in node.children)


def _cpp_function_name(node: ts.Node) -> str | None:
    decl = node.child_by_field_name("declarator")
    while decl is not None and decl.type != "function_declarator":
        decl = decl.child_by_field_name("declarator")
    target = decl.child_by_field_name("declarator") if decl is not None else None
    if target is None:
        return None
    # A::B::f is f defined in A::B: the qualifier becomes part of the qualified name
    return re.sub(r"\s+", "", _text(target)).replace("::", ".")


def _cpp_class_name(node: ts.Node) -> str | None:
    return tail(node.child_by_field_name("name")) if node.child_by_field_name("body") is not None else None


def _cpp_imports(node: ts.Node) -> list[str]:
    target = _string(node.child_by_field_name("path"))
    return [target] if target else []


_JS = Rules(
    classes=frozenset({"class_declaration", "abstract_class_declaration", "class"}),
    functions=frozenset({"function_declaration", "generator_function_declaration", "method_definition",
                         "variable_declarator"}),
    calls=frozenset({"call_expression", "new_expression"}),
    imports=frozenset({"import_statement", "export_statement", "call_expression"}),
    function_name=_js_function_name, callee=_js_callee, import_targets=_js_imports,
)
RULES: dict[str, Rules] = {
    "python": Rules(
        classes=frozenset({"class_definition"}), functions=frozenset({"function_definition"}),
        calls=frozenset({"call"}), imports=frozenset({"import_statement", "import_from_statement"}),
        import_targets=_py_imports,
    ),
    "javascript": _JS, "typescript": _JS, "tsx": _JS,
    "java": Rules(
        classes=frozenset({"class_declaration", "interface_declaration", "enum_declaration", "record_declaration"}),
        functions=frozenset({"method_declaration", "constructor_declaration"}),
        calls=frozenset({"method_invocation", "object_creation_expression"}),
        imports=frozenset({"import_declaration"}), namespaces=frozenset({"package_declaration"}),
        callee=_java_callee, import_targets=_java_imports, marked_test=_java_test,
    ),
    "csharp": Rules(
        classes=frozenset({"class_declaration", "interface_declaration", "struct_declaration", "record_declaration",
                           "enum_declaration"}),
        functions=frozenset({"method_declaration", "constructor_declaration", "local_function_statement"}),
        calls=frozenset({"invocation_expression", "object_creation_expression"}),
        imports=frozenset({"using_directive"}),
        namespaces=frozenset({"namespace_declaration", "file_scoped_namespace_declaration"}),
        callee=_cs_callee, import_targets=_cs_imports, marked_test=_cs_test,
    ),
    "cpp": Rules(
        classes=frozenset({"class_specifier", "struct_specifier"}), functions=frozenset({"function_definition"}),
        calls=frozenset({"call_expression"}), imports=frozenset({"preproc_include"}),
        function_name=_cpp_function_name, class_name=_cpp_class_name, import_targets=_cpp_imports,
    ),
}
_JS_TEST_CALLS = {"it", "test"}
_JS_SUITE_CALLS = {"describe", "suite"}


# ---------------------------------------------------------------------- the walk
def parse(path: str, data: bytes) -> Facts | None:
    """Facts of one file, or None when its language is not supported."""
    lang = language_of(path)
    if lang is None:
        return None
    rules = RULES[lang]
    facts = Facts(lang)
    test_file = is_test_file(path)
    seen: dict[str, int] = {}

    def add(kind: str, node: ts.Node, qualname: str) -> str:
        seen[qualname] = seen.get(qualname, 0) + 1
        if seen[qualname] > 1:                     # overloads and redefinitions get #2, #3, ...
            qualname = f"{qualname}#{seen[qualname]}"
        digest = hashlib.sha1(node.text or b"").hexdigest()[:16]
        facts.symbols.append(Symbol(kind, qualname.split(".")[-1].split("#")[0], qualname,
                                    node.start_point[0] + 1, node.end_point[0] + 1, digest))
        return qualname

    root = _parser(lang).parse(data).root_node
    # (node, enclosing names, caller qualname, directly inside a class body)
    stack: list[tuple[ts.Node, tuple[str, ...], str, bool]] = [(root, (), "", False)]
    while stack:
        node, scope, owner, in_class = stack.pop()
        kind = node.type
        children: tuple[str, ...] | None = None    # the scope the node's children are walked in
        child_owner, child_in_class = owner, False
        if kind in rules.classes and (name := rules.class_name(node)):
            children = (*scope, name)
            child_owner = add("class", node, ".".join(children))
            child_in_class = True
        elif kind in rules.functions and (name := rules.function_name(node)):
            children = (*scope, name)
            qualname = ".".join(children)
            test = rules.marked_test(node) or (test_file and name.split(".")[-1].lower().startswith("test"))
            child_owner = add("test" if test else "method" if in_class or "." in name else "function", node, qualname)
        else:
            if kind in rules.calls and (callee := rules.callee(node)):
                facts.calls.add((owner, callee))
                if lang in ("javascript", "typescript", "tsx") and kind == "call_expression":
                    label = _string(_first_arg(node))
                    if label and callee in _JS_TEST_CALLS:
                        children = (*scope, label.replace(".", " "))
                        child_owner = add("test", node, ".".join(children))
                    elif label and callee in _JS_SUITE_CALLS:
                        children = (*scope, label.replace(".", " "))
            if kind in rules.imports:
                facts.imports.update(t for t in rules.import_targets(node) if t)
            if kind in rules.namespaces and facts.namespace is None:
                name_node = node.child_by_field_name("name") or (node.named_children or [None])[0]
                facts.namespace = re.sub(r"\s+", "", _text(name_node)) or None
            if children is None:
                children, child_in_class = scope, in_class and kind not in rules.functions
        stack.extend((c, children, child_owner, child_in_class) for c in reversed(node.children))
    facts.symbols.sort(key=lambda s: (s.line_start, s.qualname))
    return facts
