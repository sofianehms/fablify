import unittest

from scripts.fablify.refs import local_refs
from tests.helpers.toyrepo import ToyRepo


class LocalRefsTests(unittest.TestCase):
    def setUp(self):
        self.repo = ToyRepo(self)

    def test_python_search_paths_and_relative_imports(self):
        root_module = self.repo.write("root_module.py", "")
        sibling = self.repo.write("pkg/sub/sibling.py", "")
        package = self.repo.write("src/library/tools/__init__.py", "")
        nested = self.repo.write("pkg/nested.py", "")
        source = """
import root_module, sibling as helper
from library.tools import symbol
from ..nested import another
from .missing import value
import os
import requests
# from .comment import name
"""
        self.assertEqual(list(local_refs("pkg/sub/edit.py", source, self.repo.root)), [
            (root_module, True),
            (sibling, True),
            (package, True),
            (nested, True),
            (self.repo.root / "pkg/sub/missing.py", False),
        ])
        self.assertEqual(list(local_refs("pkg/sub/edit.py", "    import sibling", self.repo.root)),
                         [(sibling, True)])

    def test_javascript_and_typescript_relative_references(self):
        util = self.repo.write("web/util/index.ts", "")
        data = self.repo.write("data.json", "{}")
        lazy = self.repo.write("web/lazy.mjs", "")
        style = self.repo.write("web/style.js", "")
        source = """
import { x } from './util';
const data = require('../data');
const lazy = import('./lazy');
import './style.js';
import other from 'external';
const example = "require('./string')";
 // require('./comment')
/* import('./block') */
"""
        for file in ("web/edit.js", "web/edit.tsx"):
            with self.subTest(file=file):
                self.assertEqual(list(local_refs(file, source, self.repo.root)),
                                 [(util, True), (data, True), (lazy, True), (style, True)])

    def test_markdown_links(self):
        guide = self.repo.write("docs/user guide.md", "")
        overview = self.repo.write("README.md", "")
        source = """
[guide](user%20guide.md#usage)
[guide again](<user guide.md> "Guide")
[overview](../README.md)
[anchor](#usage)
[site](https://example.invalid)
[cdn](//example.invalid/page)
[missing](other.md)
"""
        self.assertEqual(list(local_refs("docs/edit.md", source, self.repo.root)), [
            (guide, True), (overview, True), (self.repo.root / "docs/other.md", False),
        ])
