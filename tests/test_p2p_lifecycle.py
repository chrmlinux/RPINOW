"""Exercise P2P ownership through the real constructor and close paths."""
import errno
import struct
import unittest
from unittest.mock import Mock, mock_open, patch

from src import rpiNow as lib


class P2PLifecycleTest(unittest.TestCase):
    def open_node(self, *, existing=True, start=0, register=0):
        device = {
            lib.ATTR_WIPHY: [struct.pack("<I", 0)],
            lib.ATTR_WDEV: [struct.pack("<Q", 3)],
            lib.ATTR_IFTYPE: [struct.pack("<I", lib.IFTYPE_P2P_DEVICE)],
            lib.ATTR_MAC: [bytes(6)],
        }
        self.genl = Mock()
        self.genl.dump.return_value = [(0, device)] if existing else []
        errors = {lib.CMD_START_P2P_DEVICE: start,
                  lib.CMD_REGISTER_FRAME: register}
        self.genl.request.side_effect = lambda fam, cmd, *a, **kw: (
            errors.get(cmd, 0), device, [])
        with patch.object(lib, "Genl", return_value=self.genl), \
                patch.object(lib, "resolveFamily", return_value=(30, [])), \
                patch("builtins.open", mock_open(read_data="1\n")), \
                patch.object(lib.time, "sleep"):
            return lib.rpiNow()

    def test_close_shared_after_successful_start(self):
        self.open_node().close()
        self.genl.send.assert_not_called()
        self.genl.sock.close.assert_called_once()

    def test_failed_registration_leaves_shared_device_running(self):
        with self.assertRaisesRegex(RuntimeError, "REGISTER_FRAME"):
            self.open_node(register=-errno.EALREADY)
        self.genl.send.assert_not_called()
        self.genl.sock.close.assert_called_once()

    def test_close_shared_after_busy_start(self):
        self.open_node(start=-errno.EBUSY).close()
        self.genl.send.assert_not_called()
        self.genl.sock.close.assert_called_once()

    def test_cleanup_created_device(self):
        for register in (0, -errno.EALREADY):
            with self.subTest(register=register):
                if register:
                    with self.assertRaisesRegex(RuntimeError, "REGISTER_FRAME"):
                        self.open_node(existing=False, register=register)
                else:
                    self.open_node(existing=False).close()
                self.assertEqual([c.args[1] for c in self.genl.send.call_args_list],
                                 [lib.CMD_STOP_P2P_DEVICE, lib.CMD_DEL_INTERFACE])
                self.genl.sock.close.assert_called_once()
