"""Exercise remain-on-channel renewal without hardware or privileges."""
import struct
import unittest
from unittest.mock import Mock, patch

from src import rpiNow as lib


class RenewTest(unittest.TestCase):
    def setUp(self):
        node = self.node = lib.rpiNow.__new__(lib.rpiNow)
        node._g = Mock()
        node._next_roc = 0
        node._roc_cookie = None
        node._fam = 30
        node._wdev = 3
        node.verbose = False
        self.cookie = struct.pack("<Q", 40)
        node._g.request.return_value = (0, {lib.ATTR_COOKIE: [self.cookie]}, [])
        node._g.recv_all.return_value = []
        self.clock = patch.object(lib.time, "monotonic", return_value=10.0).start()
        self.addCleanup(patch.stopall)

    def expiry(self, cookie=40, device=3):
        return (30, 0, lib.CMD_CANCEL_REMAIN_ON_CHANNEL,
                {lib.ATTR_COOKIE: [struct.pack("<Q", cookie)],
                 lib.ATTR_WDEV: [struct.pack("<Q", device)]}, 0)

    def test_renew_only_matching_expiry(self):
        node = self.node
        node.poll()
        self.clock.return_value = 14.4
        node._g.recv_all.return_value = [self.expiry(39), self.expiry(device=4)]
        node.poll()
        self.assertEqual(node._roc_cookie, self.cookie)
        self.clock.return_value = 14.5
        node._g.recv_all.return_value = [self.expiry()]
        node.poll()
        node._g.request.assert_called_once()
        self.assertIsNone(node._roc_cookie)
        node._g.recv_all.return_value = []
        node.poll()
        self.assertEqual(node._g.request.call_count, 2)

    def test_early_expiry_during_request(self):
        family, _, cmd, attrs, _ = self.expiry()
        self.node._g.request.return_value = (
            0, {lib.ATTR_COOKIE: [self.cookie]}, [(family, cmd, attrs)])
        self.node.poll()
        self.assertIsNone(self.node._roc_cookie)
        self.node._g.recv_all.assert_not_called()
        self.node.poll()
        self.assertEqual(self.node._g.request.call_count, 2)

    def test_missing_expiry_has_bounded_wait(self):
        self.node.poll()
        self.clock.return_value = 14.55
        self.node.poll(1)
        self.assertAlmostEqual(self.node._g.recv_all.call_args.args[0], 0.05)
        self.clock.return_value = 14.61
        self.node.poll()
        self.assertEqual(self.node._g.request.call_count, 2)

    def test_failed_request_retries(self):
        self.node._g.request.return_value = (-16, {}, [])
        self.node.poll()
        self.clock.return_value = 10.21
        self.node.poll()
        self.assertEqual(self.node._g.request.call_count, 2)

    def test_receipt_during_request(self):
        event = (30, lib.CMD_FRAME, {lib.ATTR_FRAME: [b"test"]})
        self.node._g.request.return_value = (0, {lib.ATTR_COOKIE: [self.cookie]}, [event])
        with patch.object(lib, "parseActionFrame", return_value={"src": b"s", "payload": b"p"}):
            self.assertEqual(self.node.poll(), [(b"s", b"p")])


if __name__ == "__main__":
    unittest.main()
