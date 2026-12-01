"""Tests for the Dockerfile COPY list (post-Sprint-5 follow-up).

The Dockerfile COPY list silently went stale in Sprints 2-4: it
copied only the five original modules (bridge, ma_client,
music_sync, presets, version) while ``bridge.py`` grew fourteen
more local imports, so a built image would have crashed on startup
with ``ModuleNotFoundError``. These tests stop that regressing:
they derive the expected module set from the source tree itself
(AST-parsing the imports, starting at ``bridge.py`` and following
every local import transitively) and assert the Dockerfile COPY
lines cover every one of them.

No bridge import happens here and no Flask is needed — this file
parses source text only, so it runs in a bare stdlib interpreter
and in CI before any dependency is installed.

Run from the project root:  python3 -m unittest discover -s tests -v
"""

import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCKERFILE = os.path.join(ROOT, "Dockerfile")
ENTRY_POINT = "bridge"

# Directories the image ships as whole trees. These are not Python
# modules, so they cannot be derived from imports: audio/ is the
# ``audio`` package (covered by the module check too), static/ is
# the web UI ``bridge.py`` serves from STATIC_DIR, docs/ holds the
# docs site served at /docs, and content/ ships the holiday packs
# with the release. If a new served/shipped directory is added to
# the Dockerfile, add it here as well.
REQUIRED_DIRS = ("audio", "static", "docs", "content")

# Source trees that are not part of the shipped image and must not
# be counted as local modules: the test suite itself, and the
# developer-only favicon generator (imports Pillow, which is not in
# requirements.txt and is never imported by the bridge).
EXCLUDED_DIRS = ("tests", "pwa-draft", "__pycache__")
EXCLUDED_FILES = ("make_favicon.py",)


def _local_modules():
    """Map dotted module name -> relative file path for every local
    module in the repo (root .py files plus the ``audio`` package)."""
    modules = {}
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames
                       if d not in EXCLUDED_DIRS and not d.startswith(".")]
        for filename in filenames:
            if not filename.endswith(".py"):
                continue
            if filename in EXCLUDED_FILES:
                continue
            path = os.path.join(dirpath, filename)
            rel = os.path.relpath(path, ROOT)
            parts = rel[:-3].split(os.sep)  # strip ".py"
            if parts[-1] == "__init__":
                parts = parts[:-1]
            modules[".".join(parts)] = rel
    return modules


def _imports_of(path):
    """Dotted import names used by one file (AST, all import forms,
    including function-level and try/except imports)."""
    with open(path) as f:
        tree = ast.parse(f.read(), filename=path)
    imports = set()
    package = os.path.dirname(os.path.relpath(path, ROOT)).replace(
        os.sep, ".")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                if node.module:
                    imports.add(node.module)
            else:
                # Relative import: level 1 means "this package".
                base = package
                if node.module:
                    imports.add(base + "." + node.module if base
                                else node.module)
                elif base:
                    imports.add(base)
    return imports


def _resolve(import_name, modules):
    """Resolve an import name to a local module, or None if it is
    stdlib / third-party. Exact match first; then a unique
    last-component match (covers the ``from live_tap import ...``
    fallback in ``audio/beatclock.py``, whose package-relative
    import is the one that actually runs)."""
    if import_name in modules:
        return import_name
    # A dotted import of a submodule (e.g. audio.beatclock) also
    # pulls in its parent package.
    parent = import_name.split(".")[0]
    if parent in modules:
        return parent
    tail = import_name.split(".")[-1]
    matches = [m for m in modules if m.split(".")[-1] == tail]
    if len(matches) == 1:
        return matches[0]
    return None


def expected_modules():
    """Every local module reachable from ``bridge.py`` (transitive
    closure over local imports), derived from the source tree."""
    modules = _local_modules()
    reachable = set()
    frontier = [ENTRY_POINT]
    while frontier:
        name = frontier.pop()
        if name in reachable or name not in modules:
            continue
        reachable.add(name)
        path = os.path.join(ROOT, modules[name])
        for imp in _imports_of(path):
            resolved = _resolve(imp, modules)
            if resolved is not None and resolved not in reachable:
                frontier.append(resolved)
            # A dotted local import (audio.beatclock) implies its
            # submodule too, not just the parent package.
            if imp in modules and imp not in reachable:
                frontier.append(imp)
    return reachable, modules


def dockerfile_copied_modules():
    """Local modules covered by the Dockerfile COPY lines: a copied
    ``.py`` file covers its module; a copied directory covers every
    ``.py`` file under it (recursively). Returns
    (covered_modules, copied_top_level_sources)."""
    with open(DOCKERFILE) as f:
        lines = f.read().splitlines()
    # Join backslash continuations the way Docker does.
    statements = []
    buf = ""
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.endswith("\\"):
            buf += stripped[:-1] + " "
            continue
        buf += stripped
        statements.append(buf)
        buf = ""
    if buf:
        statements.append(buf)

    covered = set()
    sources = set()
    for stmt in statements:
        if not stmt.startswith("COPY "):
            continue
        parts = stmt.split()[1:]  # sources... dest
        if len(parts) < 2:
            continue
        for src in parts[:-1]:  # last part is the destination
            src = src.rstrip("/")
            sources.add(src)
            src_path = os.path.join(ROOT, src)
            if src.endswith(".py") and os.path.isfile(src_path):
                rel = os.path.relpath(src_path, ROOT)
                covered.add(rel[:-3].replace(os.sep, "."))
            elif os.path.isdir(src_path):
                for dirpath, dirnames, filenames in os.walk(src_path):
                    dirnames[:] = [d for d in dirnames
                                   if d != "__pycache__"]
                    for filename in filenames:
                        if filename.endswith(".py"):
                            rel = os.path.relpath(
                                os.path.join(dirpath, filename), ROOT)
                            parts2 = rel[:-3].split(os.sep)
                            if parts2[-1] == "__init__":
                                parts2 = parts2[:-1]
                            covered.add(".".join(parts2))
    return covered, sources


class DockerfileCopyTestCase(unittest.TestCase):
    def test_every_locally_imported_module_is_copied(self):
        expected, modules = expected_modules()
        self.assertTrue(expected, "no modules found — resolver broke")
        self.assertIn(ENTRY_POINT, expected)
        covered, _sources = dockerfile_copied_modules()
        missing = sorted(expected - covered)
        self.assertEqual(
            missing, [],
            "Dockerfile COPY list is missing modules imported by "
            "the bridge (image would fail on startup): %s "
            "(expected %s; covered %s)"
            % (missing, sorted(expected), sorted(covered)))

    def test_no_stale_copy_entries(self):
        """Every .py file the Dockerfile copies must still exist in
        the repo — a COPY of a deleted file breaks the build."""
        _covered, sources = dockerfile_copied_modules()
        module_files = set(_local_modules().values())
        for src in sorted(sources):
            if src.endswith(".py"):
                self.assertIn(src, module_files,
                              "Dockerfile copies %s, which is not "
                              "in the repo any more" % src)

    def test_required_directories_are_copied(self):
        _covered, sources = dockerfile_copied_modules()
        for dirname in REQUIRED_DIRS:
            self.assertIn(
                dirname, sources,
                "Dockerfile must COPY %s/ — the image needs it "
                "(see REQUIRED_DIRS)" % dirname)

    def test_entry_point_and_healthcheck_agree(self):
        """The Dockerfile must start the same entry point the tests
        exercise (bridge.py) and health-check the status endpoint
        the bridge actually serves."""
        with open(DOCKERFILE) as f:
            text = f.read()
        self.assertIn('CMD ["python", "bridge.py"]', text)
        self.assertIn("/api/status", text)
