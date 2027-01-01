"""Exercise the supervisor without connecting to SSH or accessing user keys."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import background as bg
import https_config


class Profiles(unittest.TestCase):
    def simulate(self, profile, *, physical=False, times=(0,), tls_error=False):
        children = []
        clock = Mock()
        timer = iter(times)
        clock.monotonic.side_effect = lambda: clock.now
        clock.now = next(timer)

        def child(args, name, *extra):
            children.append((name, args))
            return Mock(pid=1, alive=Mock(return_value=name != 'tunnel'))

        with tempfile.TemporaryDirectory(dir=bg.ROOT) as root:
            base = Path(root)
            (base / 'key.dpapi').write_text('00')
            def advance(_):
                clock.now = next(timer, None)
                if clock.now is None:
                    (base / 'stop.flag').touch()
            clock.sleep.side_effect = advance
            previous = Path.cwd()
            try:
                with patch.multiple(bg, ROOT=base, PROFILE=profile, PREFER_PHYSICAL=physical,
                                    time=clock, Child=child, logger=Mock(), socket=MagicMock(),
                                    direct_bind=lambda: ['-b', '192.0.2.1'], healthy=lambda: True), \
                     patch.object(bg.win32crypt, 'CryptUnprotectData',
                                  return_value=(None, 'test'.encode('utf-16le'))), \
                     patch.object(https_config, 'config', return_value=(['caddy'], {}),
                                  side_effect=OSError if tls_error else None):
                    bg.run()
            finally:
                os.chdir(previous)
        return children

    def test_private_only(self):
        self.assertEqual([n for n, _ in self.simulate('private')], ['relay'])

    def test_http_is_explicit(self):
        items = self.simulate('vps-http')
        self.assertEqual([n for n, _ in items], ['relay', 'tunnel'])
        self.assertIn('127.0.0.1:18080:127.0.0.1:18081', items[-1][1])

    def test_https(self):
        items = self.simulate('vps-https')
        self.assertEqual([n for n, _ in items], ['relay', 'https', 'tunnel'])
        self.assertNotIn('-b', items[-1][1])
        self.assertIn('127.0.0.1:18443:127.0.0.1:18443', items[-1][1])

    def test_no_http_downgrade(self):
        items = self.simulate('vps-https', tls_error=True)
        self.assertIn('127.0.0.1:18443:127.0.0.1:18443', items[-1][1])

    def test_route_retry(self):
        items = self.simulate('vps-https', physical=True, times=(0, 2, 3, 4, 6, 50, 61, 62, 610))
        self.assertEqual(['-b' in args for name, args in items if name == 'tunnel'],
                         [True, True, False, False, True])

    def test_unknown_profile(self):
        with self.assertRaises(KeyError):
            self.simulate('typo')


if __name__ == '__main__':
    unittest.main()
