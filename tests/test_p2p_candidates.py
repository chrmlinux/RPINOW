"""Exercise P2P candidate wiphy filtering and empty ATTR_IFNAME fallback."""
import struct
import unittest

from src import rpiNow as lib


class P2PCandidatesTest(unittest.TestCase):
    def setUp(self):
        node = self.node = lib.rpiNow.__new__(lib.rpiNow)
        node.iface = "wlan0"
        node.verbose = False

    def test_filters_wiphy_and_falls_back_when_ifname_missing(self):
        mac0 = bytes.fromhex("B827EB000001")
        mac1 = bytes.fromhex("B827EB000002")
        rows = [
            (lib.CMD_GET_INTERFACE, {
                lib.ATTR_WIPHY: [struct.pack("<I", 0)],
                lib.ATTR_IFTYPE: [struct.pack("<I", lib.IFTYPE_P2P_DEVICE)],
                lib.ATTR_WDEV: [struct.pack("<Q", 0x2)],
                lib.ATTR_MAC: [mac0],
            }),
            (lib.CMD_GET_INTERFACE, {
                lib.ATTR_WIPHY: [struct.pack("<I", 1)],
                lib.ATTR_IFTYPE: [struct.pack("<I", lib.IFTYPE_P2P_DEVICE)],
                lib.ATTR_WDEV: [struct.pack("<Q", 0x9)],
                lib.ATTR_IFNAME: [b"p2p-dev-wlan1\0"],
                lib.ATTR_MAC: [mac1],
            }),
        ]
        cands = self.node._collect_p2p_candidates(rows, wiphy=0)
        self.assertEqual(cands, [(0x2, mac0, "p2p-dev-wlan0")])

    def test_preserves_explicit_ifname(self):
        mac0 = bytes.fromhex("B827EB000001")
        rows = [
            (lib.CMD_GET_INTERFACE, {
                lib.ATTR_WIPHY: [struct.pack("<I", 0)],
                lib.ATTR_IFTYPE: [struct.pack("<I", lib.IFTYPE_P2P_DEVICE)],
                lib.ATTR_WDEV: [struct.pack("<Q", 0x3)],
                lib.ATTR_IFNAME: [b"p2p-stock0\0"],
                lib.ATTR_MAC: [mac0],
            }),
        ]
        cands = self.node._collect_p2p_candidates(rows, wiphy=0)
        self.assertEqual(cands, [(0x3, mac0, "p2p-stock0")])


if __name__ == "__main__":
    unittest.main()
