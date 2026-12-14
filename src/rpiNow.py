#!/usr/bin/env python3
"""RPINOW library: ESP-NOW on the Raspberry Pi Zero W onboard
Wi-Fi (BCM43438) with STOCK radio firmware.

No monitor mode, no patched firmware. Transmission uses the
driver's normal Wi-Fi Direct (P2P) action-frame path through
nl80211, from pure Python (standard library only).

Hardware result 2026-12-10: broadcast TX works, broadcast RX
does not reach the host (the stock firmware only reports
action frames addressed to this device), unicast RX works.
So ESP nodes send the Pi a unicast copy as well, using the
source MAC address in the hello frame header.

ESP-NOW v2 (default): up to 1470 bytes per packet.
--espnow-version 1 form is available via version=1.

Usage as a library:

    from rpiNow import rpiNow, BROADCAST

    with rpiNow() as node:          # needs root (sudo)
        node.send(b"hello")
        for src_mac, payload in node.poll(1.0):
            print(src_mac.hex(), payload)

Self-test (no hardware, no root):

    python3 rpiNow.py --selftest
"""


import argparse
import errno
import os
import select
import socket
import struct
import sys
import time

# --- ESP-NOW constants (same as espnow_pi.py) ---
ESP_NOW_OUI = b"\x18\xfe\x34"
CATEGORY_VENDOR_SPECIFIC = 0x7F
ELEMENT_ID_VENDOR = 0xDD
ESP_NOW_TYPE = 0x04
ESP_NOW_RESVER = 0x01
MAX_PAYLOAD_V1 = 250
MAX_PAYLOAD_V2 = 1470
MAX_PAYLOAD = MAX_PAYLOAD_V2
ELEMENT_MAX_BODY = 250
MAX_ELEMENTS = 6
BROADCAST = b"\xff" * 6
MAC_HDR_LEN = 24
PAYLOAD_OFFSET = MAC_HDR_LEN + 15


def macStr(mac):
    return ":".join("%02X" % b for b in mac)


def nodeLabel(text):
    parts = text.split()
    if len(parts) >= 3 and parts[0] == "hello" and parts[1] == "from":
        name = parts[2]
        return {"ESP32-S3": "S3", "ESP32-C3": "C3",
                "ESP32": "ESP32", "ESP": "ESP", "pi": "Pi"}.get(name, name)
    return None


def dispMac(mac, label=None, mask=False):
    if not mask:
        return macStr(mac)
    s = macStr(mac[:3]) + ":XX:XX:XX"
    if label:
        s += "(%s)" % label
    return s


def buildActionFrame(src_mac, dst_mac, payload, seq=0,
                       random_values=None, version=2):
    if version not in (1, 2):
        raise ValueError("ESP-NOW version must be 1 or 2")
    max_len = MAX_PAYLOAD_V1 if version == 1 else MAX_PAYLOAD_V2
    if len(payload) > max_len:
        raise ValueError("payload too long: %d > %d"
                         % (len(payload), max_len))
    if random_values is None:
        random_values = os.urandom(4)
    # v2 transmits as Action No Ack (subtype 14); v1 as Action (13)
    frame_control = bytes([0xE0 if version == 2 else 0xD0, 0x00])
    duration = b"\x00\x00"
    seq_ctrl = struct.pack("<H", (seq & 0xFFF) << 4)
    header = frame_control + duration + dst_mac + src_mac + BROADCAST + seq_ctrl
    # v2: payload split into elements of at most 250 bytes; the
    # version byte carries the "more data" flag (bit 4) on every
    # element except the last. v1: a single element, byte 0x01.
    chunks = [payload[i:i + ELEMENT_MAX_BODY]
              for i in range(0, len(payload), ELEMENT_MAX_BODY)] \
        or [b""]
    elements = b""
    for i, chunk in enumerate(chunks):
        if version == 1:
            ver_byte = 0x01
        else:
            ver_byte = 0x02 | (0x10 if i + 1 < len(chunks) else 0x00)
        elements += (
            bytes([ELEMENT_ID_VENDOR, 5 + len(chunk)])
            + ESP_NOW_OUI
            + bytes([ESP_NOW_TYPE, ver_byte])
            + chunk
        )
    body = (
        bytes([CATEGORY_VENDOR_SPECIFIC])
        + ESP_NOW_OUI
        + random_values
        + elements
    )
    return header + body


def parseActionFrame(frame):
    if len(frame) < PAYLOAD_OFFSET:
        return None
    if (frame[0] >> 2) & 0x03 != 0 or (frame[0] >> 4) not in (0x0D, 0x0E):
        return None
    dst = frame[4:10]
    src = frame[10:16]
    body = frame[MAC_HDR_LEN:]
    if body[0] != CATEGORY_VENDOR_SPECIFIC:
        return None
    if body[1:4] != ESP_NOW_OUI:
        return None
    # Walk the vendor elements from body offset 8, concatenating
    # their bodies. Stops at the element whose "more data" bit
    # (bit 4 of the version byte) is clear; a v1 frame has one.
    payload = b""
    off = 8
    while True:
        if len(body) < off + 7:
            return None
        if body[off] != ELEMENT_ID_VENDOR:
            return None
        element_len = body[off + 1]
        if element_len < 5 or len(body) < off + 2 + element_len:
            return None
        if body[off + 2:off + 5] != ESP_NOW_OUI:
            return None
        if body[off + 5] != ESP_NOW_TYPE:
            return None
        ver_byte = body[off + 6]
        if ver_byte & 0x0F not in (1, 2):
            return None
        payload += body[off + 7:off + 2 + element_len]
        if not (ver_byte & 0x10):
            break
        off += 2 + element_len
    return {"src": src, "dst": dst, "payload": payload}


# --- generic netlink (nl80211) minimal client ---
NETLINK_GENERIC = 16
GENL_ID_CTRL = 16
NLM_F_REQUEST = 0x01
NLM_F_ACK = 0x04
NLMSG_ERROR = 2
NLMSG_DONE = 3
SOL_NETLINK = 270
NETLINK_ADD_MEMBERSHIP = 1

CTRL_CMD_GETFAMILY = 3
CTRL_ATTR_FAMILY_ID = 1
CTRL_ATTR_FAMILY_NAME = 2
CTRL_ATTR_MCAST_GROUPS = 7
CTRL_ATTR_MCAST_GRP_NAME = 1
CTRL_ATTR_MCAST_GRP_ID = 2

# nl80211 commands (include/uapi/linux/nl80211.h, kernel 6.18)
CMD_GET_INTERFACE = 5
CMD_NEW_INTERFACE = 7
CMD_DEL_INTERFACE = 8
CMD_REMAIN_ON_CHANNEL = 55
CMD_CANCEL_REMAIN_ON_CHANNEL = 56
# the ready event is reported as CMD_REMAIN_ON_CHANNEL itself
CMD_READY_ON_CHANNEL = 55
CMD_REGISTER_FRAME = 58
CMD_FRAME = 59
CMD_FRAME_TX_STATUS = 60
CMD_START_P2P_DEVICE = 89
CMD_STOP_P2P_DEVICE = 90

# nl80211 attributes
ATTR_WIPHY = 1
ATTR_IFINDEX = 3
ATTR_IFNAME = 4
ATTR_IFTYPE = 5
ATTR_MAC = 6
ATTR_WIPHY_FREQ = 38
ATTR_FRAME = 51
ATTR_DURATION = 87
ATTR_COOKIE = 88
ATTR_FRAME_MATCH = 91
ATTR_ACK = 92
ATTR_FRAME_TYPE = 101
ATTR_OFFCHANNEL_TX_OK = 108
ATTR_WDEV = 153

IFTYPE_P2P_DEVICE = 10
FREQ_CH1 = 2412
ACTION_FRAME_TYPE = 0x00D0  # mgmt, subtype 13


def attr(atype, payload):
    n = 4 + len(payload)
    pad = (4 - n % 4) % 4
    return struct.pack("<HH", n, atype) + payload + b"\x00" * pad


def attr_u32(atype, val):
    return attr(atype, struct.pack("<I", val))


def attr_u64(atype, val):
    return attr(atype, struct.pack("<Q", val))


def attr_u16(atype, val):
    return attr(atype, struct.pack("<H", val))


def attr_str(atype, s):
    return attr(atype, s.encode() + b"\x00")


def parse_attrs(buf, off=0):
    attrs = {}
    while off + 4 <= len(buf):
        n, t = struct.unpack_from("<HH", buf, off)
        if n < 4:
            break
        attrs.setdefault(t, []).append(buf[off + 4:off + n])
        off += (n + 3) & ~3
    return attrs


class Genl:
    def __init__(self):
        self.sock = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW,
                                  NETLINK_GENERIC)
        self.sock.bind((0, 0))
        self.seq = 0

    def dump(self, family, cmd, attrs=b"", timeout=3.0):
        """NLM_F_DUMP request; returns a list of (cmd, attrs)."""
        seq = self.send(family, cmd, attrs,
                        NLM_F_REQUEST | NLM_F_ACK | 0x0300)
        out = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for (mtype, mseq, mcmd, mattrs, err) in \
                    self.recv_all(deadline - time.monotonic()):
                if mtype == NLMSG_ERROR:
                    if err:
                        raise RuntimeError("dump cmd %d failed: %d"
                                           % (cmd, err))
                    continue
                if mtype == NLMSG_DONE:
                    return out
                if mcmd is not None:
                    out.append((mcmd, mattrs))
        return out

    def send(self, family, cmd, attrs=b"", flags=NLM_F_REQUEST):
        self.seq += 1
        genl = struct.pack("<BBH", cmd, 1, 0)
        msg = genl + attrs
        hdr = struct.pack("<IHHII", 16 + len(msg), family, flags,
                          self.seq, 0)
        self.sock.send(hdr + msg)
        return self.seq

    def recv_all(self, timeout=0.0):
        """Return list of (type, seq, cmd, attrs, err) tuples."""
        out = []
        r, _, _ = select.select([self.sock], [], [], timeout)
        if not r:
            return out
        data = self.sock.recv(65535)
        off = 0
        while off + 16 <= len(data):
            mlen, mtype, mflags, mseq, mpid = struct.unpack_from(
                "<IHHII", data, off)
            if mlen < 16:
                break
            payload = data[off + 16:off + mlen]
            if mtype == NLMSG_ERROR:
                err = struct.unpack_from("<i", payload, 0)[0]
                # the embedded copy of the original request header
                # carries its sequence number at payload+4+8
                eseq = mseq
                if len(payload) >= 16:
                    eseq = struct.unpack_from("<I", payload, 12)[0]
                out.append((mtype, eseq, None, {}, err))
            elif mtype == NLMSG_DONE:
                out.append((mtype, mseq, None, {}, 0))
            else:
                cmd = payload[0] if payload else None
                attrs = parse_attrs(payload, 4)
                out.append((mtype, mseq, cmd, attrs, 0))
            off += (mlen + 3) & ~3
        return out

    def request(self, family, cmd, attrs=b"", timeout=3.0,
                expect_response=True):
        """Send a request, wait for its response or error. Some
        commands have no response message and finish with the
        bare ACK; pass expect_response=False for those."""
        seq = self.send(family, cmd, attrs,
                        NLM_F_REQUEST | NLM_F_ACK)
        deadline = time.monotonic() + timeout
        events = []
        acked = False
        while time.monotonic() < deadline:
            for (mtype, mseq, mcmd, mattrs, err) in self.recv_all(
                    max(0.0, deadline - time.monotonic())):
                if mtype == NLMSG_ERROR:
                    if mseq != seq:
                        events.append((mtype, mcmd, mattrs))
                        continue
                    if err == 0:
                        acked = True
                        if not expect_response:
                            return (0, {}, events)
                        continue
                    return (err, {}, events)
                if mseq == seq and mtype == family:
                    return (0, mattrs, events)
                events.append((mtype, mcmd, mattrs))
        if acked:
            return (0, {}, events)
        return (-110, {}, events)  # ETIMEDOUT


def resolveFamily(g, name):
    err, attrs, _ = g.request(
        GENL_ID_CTRL, CTRL_CMD_GETFAMILY,
        attr_str(CTRL_ATTR_FAMILY_NAME, name))
    if err:
        raise RuntimeError("GETFAMILY %s failed: %d" % (name, err))
    fam_id = struct.unpack("<H", attrs[CTRL_ATTR_FAMILY_ID][0])[0]
    grps = []
    if CTRL_ATTR_MCAST_GROUPS in attrs:
        outer = attrs[CTRL_ATTR_MCAST_GROUPS][0]
        # nested: each entry is itself an attribute list
        off = 0
        while off + 4 <= len(outer):
            n, t = struct.unpack_from("<HH", outer, off)
            if n < 4:
                break
            sub = parse_attrs(outer[off + 4:off + n], 0)
            if CTRL_ATTR_MCAST_GRP_ID in sub:
                grps.append(struct.unpack(
                    "<I", sub[CTRL_ATTR_MCAST_GRP_ID][0])[0])
            off += (n + 3) & ~3
    return fam_id, grps




class rpiNow:
    """ESP-NOW node on the stock brcmfmac firmware.

    send() transmits by broadcast unless dst is given.
    poll() returns received (src_mac, payload) pairs; note
    that broadcast frames from other nodes are not reported
    by the stock firmware, only frames addressed to this
    device (unicast) arrive.
    """

    def __init__(self, iface="wlan0", version=2, verbose=False):
        self.version = version
        self.verbose = verbose
        self._seq = 0
        self._next_roc = 0.0
        self._created = False
        self._started_by_us = False
        g = Genl()
        self._g = g
        fam, grps = resolveFamily(g, "nl80211")
        self._fam = fam
        # mgmt frame RX and remain-on-channel events are
        # multicast on the "mlme" group; join every group
        for grp in grps:
            try:
                g.sock.setsockopt(SOL_NETLINK,
                                  NETLINK_ADD_MEMBERSHIP, grp)
            except OSError as e:
                self._diag("group %d join failed: %s" % (grp, e))
        with open("/sys/class/net/%s/ifindex" % iface) as f:
            ifindex = int(f.read().strip())
        err, attrs, _ = g.request(
            fam, CMD_GET_INTERFACE,
            attr_u32(ATTR_IFINDEX, ifindex))
        if err:
            raise RuntimeError(
                "GET_INTERFACE %s failed: %d" % (iface, err))
        wiphy = struct.unpack("<I", attrs[ATTR_WIPHY][0])[0]
        # Prefer the P2P-Device wdev the driver itself created;
        # only create our own when none exists.
        candidates = []
        for (dcmd, dattrs) in g.dump(fam, CMD_GET_INTERFACE):
            if ATTR_IFTYPE not in dattrs or ATTR_WDEV not in dattrs:
                continue
            itype = struct.unpack("<I", dattrs[ATTR_IFTYPE][0])[0]
            iname = dattrs.get(ATTR_IFNAME, [b""])[0].rstrip(
                b"\0").decode("utf-8", "replace")
            self._diag("interface %s type %d" % (iname, itype))
            if itype == IFTYPE_P2P_DEVICE:
                candidates.append(
                    (struct.unpack("<Q", dattrs[ATTR_WDEV][0])[0],
                     dattrs[ATTR_MAC][0], iname))
        if not candidates:
            p2p_name = "p2p-stock0"
            err, attrs, _ = g.request(
                fam, CMD_NEW_INTERFACE,
                attr_u32(ATTR_WIPHY, wiphy)
                + attr_str(ATTR_IFNAME, p2p_name)
                + attr_u32(ATTR_IFTYPE, IFTYPE_P2P_DEVICE))
            if err:
                raise RuntimeError(
                    "NEW_INTERFACE p2p failed: %d" % err)
            candidates.append(
                (struct.unpack("<Q", attrs[ATTR_WDEV][0])[0],
                 attrs[ATTR_MAC][0], p2p_name))
            self._created = True
        # wpa_supplicant may already have started its own P2P
        # device (START then fails with -EBUSY): try each
        # candidate until one starts.
        self._wdev = None
        last_err = None
        for (cwdev, cmac, cname) in candidates:
            err, _, ev = g.request(
                fam, CMD_START_P2P_DEVICE,
                attr_u64(ATTR_WDEV, cwdev),
                expect_response=False)
            if err and err != -errno.EBUSY:
                self._diag("START_P2P_DEVICE wdev 0x%x "
                           "failed: %d" % (cwdev, err))
                last_err = err
                continue
            self._wdev, self.mac, self.name = cwdev, cmac, cname
            self._started_by_us = (err == 0)
            if err == -errno.EBUSY:
                self._diag("reusing active P2P device %s" % cname)
            break
        if self._wdev is None:
            raise RuntimeError(
                "START_P2P_DEVICE failed: %d" % last_err)
        # register for ESP-NOW frames (vendor action, Espressif OUI)
        err, _, _ = g.request(
            fam, CMD_REGISTER_FRAME,
            attr_u64(ATTR_WDEV, self._wdev)
            + attr_u16(ATTR_FRAME_TYPE, ACTION_FRAME_TYPE)
            + attr(ATTR_FRAME_MATCH,
                   bytes([CATEGORY_VENDOR_SPECIFIC]) + ESP_NOW_OUI),
            expect_response=False)
        if err:
            raise RuntimeError("REGISTER_FRAME failed: %d" % err)
        self._diag("ESP-NOW node on %s, v%d" % (self.name, version))

    def _diag(self, msg):
        if self.verbose:
            print("[diag] " + msg)

    def send(self, payload, dst=BROADCAST):
        frame = buildActionFrame(self.mac, dst, payload,
                                   seq=self._seq,
                                   version=self.version)
        self._seq += 1
        self._g.send(self._fam, CMD_FRAME,
                     attr_u64(ATTR_WDEV, self._wdev)
                     + attr_u32(ATTR_WIPHY_FREQ, FREQ_CH1)
                     + attr(ATTR_OFFCHANNEL_TX_OK, b"")
                     + attr(ATTR_FRAME, frame),
                     NLM_F_REQUEST)

    def poll(self, timeout=0.3):
        """Wait up to timeout seconds; return [(src, payload)]."""
        now = time.monotonic()
        if now >= self._next_roc:
            err, rattrs, ev = self._g.request(
                self._fam, CMD_REMAIN_ON_CHANNEL,
                attr_u64(ATTR_WDEV, self._wdev)
                + attr_u32(ATTR_WIPHY_FREQ, FREQ_CH1)
                + attr_u32(ATTR_DURATION, 4500),
                timeout=2.0)
            if err:
                self._diag("REMAIN_ON_CHANNEL error: %d" % err)
            self._next_roc = now + 4.4
        out = []
        for (mtype, mseq, cmd, mattrs, err) in \
                self._g.recv_all(timeout):
            if mtype == NLMSG_ERROR or cmd != CMD_FRAME:
                continue
            if ATTR_FRAME not in mattrs:
                continue  # TX cookie reply, not a received frame
            p = parseActionFrame(mattrs[ATTR_FRAME][0])
            if p is not None:
                out.append((p["src"], p["payload"]))
        return out

    def close(self):
        if self._started_by_us:
            self._g.send(self._fam, CMD_STOP_P2P_DEVICE,
                         attr_u64(ATTR_WDEV, self._wdev))
        if self._created:
            self._g.send(self._fam, CMD_DEL_INTERFACE,
                         attr_u64(ATTR_WDEV, self._wdev))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def selftest():
    ok = 0
    total = 0

    def check(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            print("FAIL: %s" % name)

    src = bytes.fromhex("B827EB112233")
    payload = b"hello from pi 42"
    f = buildActionFrame(src, BROADCAST, payload, seq=7,
                           random_values=b"\x01\x02\x03\x04", version=1)
    p = parseActionFrame(f)
    check("round-trip src", p is not None and p["src"] == src)
    check("round-trip payload", p is not None and p["payload"] == payload)
    check("subtype 13", f[0] == 0xD0)
    f2 = bytearray(f)
    f2[0] = 0xE0  # subtype 14 (action no ack), ESP-IDF v2 form
    p2 = parseActionFrame(bytes(f2))
    check("subtype 14 accepted", p2 is not None and p2["payload"] == payload)
    bad = bytearray(f)
    bad[25] = 0x00  # break the OUI
    check("bad OUI rejected", parseActionFrame(bytes(bad)) is None)
    check("masked pi label",
          dispMac(src, nodeLabel("hello from pi 1"), True)
          == "B8:27:EB:XX:XX:XX(Pi)")
    check("nl attr round-trip",
          parse_attrs(attr_u32(ATTR_WIPHY_FREQ, FREQ_CH1))[ATTR_WIPHY_FREQ][0]
          == struct.pack("<I", FREQ_CH1))
    # v2: short payload, single element, subtype 14, version 0x02
    f_v2 = buildActionFrame(src, BROADCAST, payload, seq=7,
                              random_values=b"\x01\x02\x03\x04", version=2)
    p_v2 = parseActionFrame(f_v2)
    check("v2 short round-trip",
          p_v2 is not None and p_v2["payload"] == payload
          and f_v2[0] == 0xE0 and f_v2[MAC_HDR_LEN + 14] == 0x02)
    # v2: 300 bytes -> 2 elements, first has "more data" (0x12)
    big300 = bytes(range(256)) + b"x" * 44
    f300 = buildActionFrame(src, BROADCAST, big300, seq=8,
                              random_values=b"\x01\x02\x03\x04", version=2)
    p300 = parseActionFrame(f300)
    check("v2 300-byte round-trip",
          p300 is not None and p300["payload"] == big300
          and f300[MAC_HDR_LEN + 14] == 0x12)
    # v2: 1470 bytes -> 6 elements, first five 0x12, last 0x02
    big1470 = bytes((i * 7) % 256 for i in range(1470))
    f1470 = buildActionFrame(src, BROADCAST, big1470, seq=9,
                               random_values=b"\x01\x02\x03\x04", version=2)
    p1470 = parseActionFrame(f1470)
    last_off = MAC_HDR_LEN + 8 + 5 * (2 + 255)
    check("v2 1470-byte round-trip",
          p1470 is not None and p1470["payload"] == big1470
          and f1470[last_off + 6] == 0x02
          and f1470[MAC_HDR_LEN + 14] == 0x12)
    check("v2 too long rejected",
          _raises(lambda: buildActionFrame(
              src, BROADCAST, b"x" * 1471, version=2)))
    check("v1 too long rejected",
          _raises(lambda: buildActionFrame(
              src, BROADCAST, b"x" * 251, version=1)))
    print("selftest: %d/%d passed" % (ok, total))
    return 0 if ok == total else 1


def _raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
