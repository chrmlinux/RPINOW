"""Exercise CMD_REGISTER_FRAME -EALREADY retries and netlink socket close."""
import errno
import unittest
from unittest.mock import Mock, patch

from src import rpiNow as lib


class RegisterFrameTest(unittest.TestCase):
    def setUp(self):
        node = self.node = lib.rpiNow.__new__(lib.rpiNow)
        node._g = Mock()
        node._g.sock = Mock()
        node._fam = 30
        node._wdev = 3
        node._started_by_us = True
        node._created = False
        node.name = "p2p-dev-wlan0"
        node.verbose = False

    def test_succeeds_on_first_try(self):
        self.node._g.request.return_value = (0, {}, [])
        self.node._register_frame(max_retries=2, retry_delay=0.0)
        self.assertEqual(self.node._g.request.call_count, 1)

    def test_retries_ealready_then_succeeds(self):
        self.node._g.request.side_effect = [(-errno.EALREADY, {}, []), (0, {}, [])]
        with patch.object(lib.time, "sleep") as sleep:
            self.node._register_frame(max_retries=2, retry_delay=0.05)
        self.assertEqual(self.node._g.request.call_count, 2)
        sleep.assert_called_once_with(0.05)

    def test_raises_on_persistent_ealready(self):
        self.node._g.request.return_value = (-errno.EALREADY, {}, [])
        with patch.object(lib.time, "sleep") as sleep:
            with self.assertRaises(RuntimeError):
                self.node._register_frame(max_retries=2, retry_delay=0.05)
        self.assertEqual(self.node._g.request.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_raises_on_other_error(self):
        self.node._g.request.return_value = (-errno.EINVAL, {}, [])
        with self.assertRaises(RuntimeError):
            self.node._register_frame(max_retries=2, retry_delay=0.0)
        self.assertEqual(self.node._g.request.call_count, 1)

    def test_close_closes_socket_and_is_idempotent(self):
        genl = self.node._g
        sock = genl.sock
        self.node.close()
        genl.send.assert_called_once()
        sock.close.assert_called_once()
        self.assertIsNone(self.node._g)
        self.node.close()
        genl.send.assert_called_once()
        sock.close.assert_called_once()

    def test_close_still_closes_socket_when_send_fails(self):
        sock = self.node._g.sock
        self.node._g.send.side_effect = OSError("netlink send failed")
        with self.assertRaises(OSError):
            self.node.close()
        sock.close.assert_called_once()
        self.assertIsNone(self.node._g)


if __name__ == "__main__":
    unittest.main()
