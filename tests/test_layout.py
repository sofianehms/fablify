import json
from pathlib import Path
import socket
import unittest

from tests import NetworkBlockedError, block_connection


ROOT = Path(__file__).resolve().parents[1]


def read_json(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


class LayoutTests(unittest.TestCase):
    def test_plugin_manifest(self):
        plugin = read_json(".claude-plugin/plugin.json")
        self.assertEqual(plugin["name"], "fablify")
        self.assertEqual(plugin["version"], "0.0.0")
        self.assertTrue(plugin["description"].strip())
        self.assertEqual(plugin["author"]["name"], "sofianehms")
        self.assertEqual(plugin["license"], "MIT")
        self.assertEqual(plugin["repository"], "https://github.com/sofianehms/fablify")
        self.assertEqual(plugin["engines"], {"claude-code": ">=2.1.323"})

    def test_marketplace_manifest(self):
        plugin = read_json(".claude-plugin/plugin.json")
        marketplace = read_json(".claude-plugin/marketplace.json")
        self.assertEqual(marketplace["name"], plugin["name"])
        self.assertEqual(marketplace["owner"]["name"], "sofianehms")
        self.assertEqual(
            marketplace["plugins"],
            [{"name": plugin["name"], "source": "./", "description": plugin["description"]}],
        )

    def test_directories_and_entry_files(self):
        for path in (".claude-plugin", "hooks", "skills", "agents", "scripts/fablify", "tests"):
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_dir())
        for path in ("skills/.gitkeep", "agents/.gitkeep", "scripts/fablify/__init__.py"):
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file())
        self.assertEqual(read_json("hooks/hooks.json"), {"hooks": {}})

    def test_create_connection_is_blocked(self):
        self.assertIs(socket.create_connection, block_connection)
        with self.assertRaises(NetworkBlockedError):
            socket.create_connection(("example.com", 80))

    def test_socket_connect_is_blocked(self):
        # Exercise the patched method without allocating a network socket.
        with self.assertRaises(NetworkBlockedError):
            socket.socket.connect(None, ("example.com", 80))
