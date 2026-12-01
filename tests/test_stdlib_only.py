import ast
from pathlib import Path
import sys
import tokenize
import unittest


ROOT = Path(__file__).resolve().parents[1]
# Python 3.9 lacks sys.stdlib_module_names. Include platform-specific modules.
PYTHON_39_STDLIB = frozenset("""
    __future__ _abc _aix_support _ast _asyncio _bisect _blake2 _bootlocale
    _bz2 _codecs _codecs_cn _codecs_hk _codecs_iso2022 _codecs_jp _codecs_kr
    _codecs_tw _collections _collections_abc _compat_pickle _compression
    _contextvars _crypt _csv _ctypes _curses _curses_panel _datetime _dbm
    _decimal _dummy_thread _elementtree _frozen_importlib
    _frozen_importlib_external _functools _gdbm _hashlib _heapq _imp _io
    _json _locale _lsprof _lzma _markupbase _md5 _msi _multibytecodec
    _multiprocessing _opcode _operator _osx_support _overlapped _peg_parser
    _pickle _posixshmem _posixsubprocess _py_abc _pydecimal _pyio _queue
    _random _scproxy _sha1 _sha256 _sha3 _sha512 _signal _sitebuiltins
    _socket _sqlite3 _sre _ssl _stat _statistics _string _strptime _struct
    _symtable _thread _threading_local _tkinter _tracemalloc _uuid _warnings
    _weakref _weakrefset _winapi _xxsubinterpreters _xxtestfuzz _zoneinfo
    abc aifc antigravity argparse array ast asynchat asyncio asyncore atexit
    audioop base64 bdb binascii binhex bisect builtins bz2 cProfile calendar
    cgi cgitb chunk cmath cmd code codecs codeop collections colorsys
    compileall concurrent configparser contextlib contextvars copy copyreg
    crypt csv ctypes curses dataclasses datetime dbm decimal difflib dis
    distutils doctest dummy_threading email encodings ensurepip enum errno
    faulthandler fcntl filecmp fileinput fnmatch formatter fractions ftplib
    functools gc genericpath getopt getpass gettext glob graphlib grp gzip
    hashlib heapq hmac html http idlelib imaplib imghdr imp importlib inspect
    io ipaddress itertools json keyword lib2to3 linecache locale logging
    lzma mailbox mailcap marshal math mimetypes mmap modulefinder msilib
    msvcrt multiprocessing netrc nis nntplib nt ntpath nturl2path numbers
    opcode operator optparse os ossaudiodev parser pathlib pdb pickle
    pickletools pipes pkgutil platform plistlib poplib posix posixpath pprint
    profile pstats pty pwd py_compile pyclbr pydoc pydoc_data pyexpat queue
    quopri random re readline reprlib resource rlcompleter runpy sched
    secrets select selectors shelve shlex shutil signal site smtpd smtplib
    sndhdr socket socketserver spwd sqlite3 sre_compile sre_constants sre_parse
    ssl stat statistics string stringprep struct subprocess sunau symbol
    symtable sys sysconfig syslog tabnanny tarfile telnetlib tempfile termios
    test textwrap this threading time timeit tkinter token tokenize trace
    traceback tracemalloc tty turtle turtledemo types typing unicodedata
    unittest urllib uu uuid venv warnings wave weakref webbrowser winreg
    winsound wsgiref xdrlib xml xmlrpc xxlimited xxsubtype zipapp zipfile
    zipimport zlib zoneinfo
""".split())
STDLIB = getattr(sys, "stdlib_module_names", PYTHON_39_STDLIB)
FIRST_PARTY = {"fablify", "scripts", "tests"}
NETWORK_MODULES = {"socket", "ssl", "http.client", "urllib.request", "ftplib", "smtplib"}


def imported_names(node):
    if isinstance(node, ast.Import):
        for alias in node.names:
            yield alias.name
    elif isinstance(node, ast.ImportFrom) and not node.level:
        for alias in node.names:
            yield f"{node.module}.{alias.name}"


def import_violations(tree, path):
    for node in ast.walk(tree):
        for name in imported_names(node):
            location = f"{path}:{node.lineno}"
            module_root = name.split(".", 1)[0]
            if module_root not in FIRST_PARTY:
                if module_root not in STDLIB:
                    yield f"{location}: non-stdlib import {name}"
                elif module_root not in PYTHON_39_STDLIB:
                    yield f"{location}: import unavailable on Python 3.9: {name}"
            if path.parts[0] == "scripts" and any(
                name == module or name.startswith(module + ".")
                for module in NETWORK_MODULES
            ):
                yield f"{location}: network import {name}"


class StandardLibraryTests(unittest.TestCase):
    def test_imports(self):
        violations = []
        for directory in ("scripts", "tests"):
            for path in sorted((ROOT / directory).rglob("*.py")):
                with tokenize.open(path) as source:
                    tree = ast.parse(source.read(), filename=str(path))
                violations.extend(import_violations(tree, path.relative_to(ROOT)))
        self.assertEqual(violations, [], "\n".join(violations))

    def test_first_party_imports(self):
        tree = ast.parse(
            "import fablify.state as state\n"
            "import tests.helpers.hookrun\n"
            "from fablify import state\n"
            "from scripts.fablify import state\n"
            "from tests.helpers import hookrun\n"
            "from . import state\n"
            "from ..helpers import hookrun\n"
        )
        for path in (Path("scripts/fablify/example.py"), Path("tests/test_example.py")):
            with self.subTest(path=path):
                self.assertEqual(list(import_violations(tree, path)), [])

    def test_third_party_imports(self):
        tree = ast.parse("import requests as client\nfrom requests import Session\n")
        for path in (Path("scripts/fablify/example.py"), Path("tests/test_example.py")):
            with self.subTest(path=path):
                self.assertEqual(list(import_violations(tree, path)), [
                    f"{path}:1: non-stdlib import requests",
                    f"{path}:2: non-stdlib import requests.Session",
                ])

    def test_network_imports_in_scripts(self):
        tree = ast.parse("import socket\nfrom http import client\nfrom urllib.request import urlopen\n")
        path = Path("scripts/fablify/example.py")
        self.assertEqual(list(import_violations(tree, path)), [
            f"{path}:1: network import socket",
            f"{path}:2: network import http.client",
            f"{path}:3: network import urllib.request.urlopen",
        ])
        self.assertEqual(list(import_violations(tree, Path("tests/test_example.py"))), [])
