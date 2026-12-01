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
NETWORK_MODULES = {"socket", "ssl", "http.client", "urllib.request", "ftplib", "smtplib"}


def imported_names(node):
    if isinstance(node, ast.Import):
        for alias in node.names:
            yield alias.name
    elif isinstance(node, ast.ImportFrom):
        if node.level:
            yield "." * node.level + (node.module or "")
        else:
            for alias in node.names:
                yield f"{node.module}.{alias.name}"


class StandardLibraryTests(unittest.TestCase):
    def test_imports(self):
        violations = []
        for directory in ("scripts", "tests"):
            for path in sorted((ROOT / directory).rglob("*.py")):
                with tokenize.open(path) as source:
                    tree = ast.parse(source.read(), filename=str(path))
                for node in ast.walk(tree):
                    for name in imported_names(node):
                        location = f"{path.relative_to(ROOT)}:{node.lineno}"
                        # The suite's own guard exception is a local import.
                        if directory == "tests" and name == "tests.NetworkBlockedError":
                            continue
                        module_root = name.split(".", 1)[0]
                        if module_root not in STDLIB:
                            violations.append(f"{location}: non-stdlib import {name}")
                        elif module_root not in PYTHON_39_STDLIB:
                            violations.append(f"{location}: import unavailable on Python 3.9: {name}")
                        if directory == "scripts" and any(
                            name == module or name.startswith(module + ".")
                            for module in NETWORK_MODULES
                        ):
                            violations.append(f"{location}: network import {name}")
        self.assertEqual(violations, [], "\n".join(violations))
