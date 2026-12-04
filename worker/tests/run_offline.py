"""Run worker regressions without loading local .env or allowing sockets."""
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch


def main():
    directory = Path(__file__).resolve().parent
    sys.path.insert(0, str(directory.parent))
    original = Path.exists
    with patch.object(Path, 'exists', lambda path: False if path.name == '.env' else original(path)), \
         patch.object(socket.socket, 'connect', side_effect=AssertionError('offline tests forbid network')):
        suite = unittest.defaultTestLoader.discover(str(directory), pattern='test_*.py')
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
