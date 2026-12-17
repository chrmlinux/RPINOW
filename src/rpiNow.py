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
    # both v1 and v2 transmit as Action (subtype 13); ESP-IDF v2 uses 0xD0
    frame_control = bytes([0xD0, 0x00])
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
CMD_TRIGGER_SCAN = 33
CMD_NEW_SCAN_RESULTS = 34
CMD_SCAN_ABORTED = 35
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
ATTR_SCAN_SSIDS = 45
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

    def __init__(self, iface="wlan0", version=2, verbose=False,
                 scan_kick=False):
        self.iface = iface
        self.version = version
        self.scan_kicked = False
        self.verbose = verbose
        self._seq = 0
        self._next_roc = 0.0
        self._roc_cookie = None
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
        self._ifindex = ifindex
        err, attrs, _ = g.request(
            fam, CMD_GET_INTERFACE,
            attr_u32(ATTR_IFINDEX, ifindex))
        if err:
            raise RuntimeError(
                "GET_INTERFACE %s failed: %d" % (iface, err))
        wiphy = struct.unpack("<I", attrs[ATTR_WIPHY][0])[0]
        if scan_kick:
            self.scan_kick()
        # Prefer the P2P-Device wdev the driver itself created;
        # only create our own when none exists.
        candidates = self._collect_p2p_candidates(
            g.dump(fam, CMD_GET_INTERFACE), wiphy)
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
        # A P2P device may already be running, e.g. under wpa_supplicant.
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
            # nl80211 also returns success for an already running device.
            # Only STOP a device we created, even on registration failure.
            self._started_by_us = self._created and err == 0
            if err == -errno.EBUSY:
                self._diag("reusing active P2P device %s" % cname)
            break
        if self._wdev is None:
            raise RuntimeError(
                "START_P2P_DEVICE failed: %d" % last_err)
        # register for ESP-NOW frames (vendor action, Espressif OUI)
        try:
            self._register_frame()
        except BaseException:
            self.close()
            raise
        self._diag("ESP-NOW node on %s, v%d" % (self.name, version))

    def _collect_p2p_candidates(self, dump_rows, wiphy=None):
        candidates = []
        for (_dcmd, dattrs) in dump_rows:
            if ATTR_IFTYPE not in dattrs or ATTR_WDEV not in dattrs:
                continue
            if (wiphy is not None and ATTR_WIPHY in dattrs
                    and struct.unpack("<I", dattrs[ATTR_WIPHY][0])[0] != wiphy):
                continue
            wdev_id = struct.unpack("<Q", dattrs[ATTR_WDEV][0])[0]
            itype = struct.unpack("<I", dattrs[ATTR_IFTYPE][0])[0]
            iname = dattrs.get(ATTR_IFNAME, [b""])[0].rstrip(
                b"\0").decode("utf-8", "replace")
            if not iname:
                iname = ("p2p-dev-%s" % self.iface
                         if itype == IFTYPE_P2P_DEVICE
                         else "wdev-0x%x" % wdev_id)
            self._diag("interface %s type %d" % (iname, itype))
            if itype == IFTYPE_P2P_DEVICE:
                candidates.append((wdev_id, dattrs[ATTR_MAC][0], iname))
        return candidates

    def _register_frame(self, max_retries=5, retry_delay=0.1):
        attrs = (attr_u64(ATTR_WDEV, self._wdev)
                 + attr_u16(ATTR_FRAME_TYPE, ACTION_FRAME_TYPE)
                 + attr(ATTR_FRAME_MATCH,
                        bytes([CATEGORY_VENDOR_SPECIFIC]) + ESP_NOW_OUI))
        for attempt in range(max_retries + 1):
            err, _, _ = self._g.request(
                self._fam, CMD_REGISTER_FRAME, attrs, expect_response=False)
            if err == 0:
                return
            if err == -errno.EALREADY and attempt < max_retries:
                time.sleep(retry_delay)
                continue
            raise RuntimeError("REGISTER_FRAME failed: %d" % err)

    def scan_kick(self, timeout=8.0, retries=3, retry_delay=1.0):
        """Run a one-shot full-band nl80211 scan on self.iface.
        Unlocks BCM43430/2 ACTION_FRAME_RX alongside STA without disconnecting.
        """
        t0 = time.monotonic()
        attrs = (attr_u32(ATTR_IFINDEX, self._ifindex)
                 + attr(ATTR_SCAN_SSIDS, attr(0, b"")))
        early = []
        for attempt in range(retries + 1):
            err, _, ev = self._g.request(
                self._fam, CMD_TRIGGER_SCAN, attrs,
                timeout=2.0, expect_response=False)
            if ev:
                early.extend((0, 0, c, a, 0) for (_, c, a) in ev)
            if err == 0:
                break
            if err == -errno.EBUSY and attempt < retries:
                time.sleep(retry_delay)
                continue
            self._diag("TRIGGER_SCAN on %s failed: %d" % (self.iface, err))
            return False
        deadline = time.monotonic() + float(timeout)
        while True:
            if early:
                msgs, early = early, []
            else:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    self._diag("scan kick timed out on %s" % self.iface)
                    return False
                msgs = self._g.recv_all(min(0.5, rem))
            for (_, _, cmd, mattrs, _) in msgs:
                if cmd not in (CMD_NEW_SCAN_RESULTS, CMD_SCAN_ABORTED):
                    continue
                if (ATTR_IFINDEX in mattrs
                        and len(mattrs[ATTR_IFINDEX][0]) >= 4):
                    ev_if = struct.unpack("<I", mattrs[ATTR_IFINDEX][0][:4])[0]
                    if ev_if != self._ifindex:
                        continue
                if cmd == CMD_NEW_SCAN_RESULTS:
                    self.scan_kicked = True
                    self._diag("scan kick done on %s (%.2fs)"
                               % (self.iface, time.monotonic() - t0))
                    return True
                self._diag("scan kick aborted on %s" % self.iface)
                return False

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
        pending = []
        if now >= self._next_roc:
            err, rattrs, ev = self._g.request(
                self._fam, CMD_REMAIN_ON_CHANNEL,
                attr_u64(ATTR_WDEV, self._wdev)
                + attr_u32(ATTR_WIPHY_FREQ, FREQ_CH1)
                + attr_u32(ATTR_DURATION, 4500),
                timeout=2.0)
            if err:
                self._diag("REMAIN_ON_CHANNEL error: %d" % err)
                self._next_roc = time.monotonic() + 0.2
                self._roc_cookie = None
            else:
                # brcmfmac can report success without extending a live
                # listen. Renew on expiry, with a fallback for lost events.
                self._roc_cookie = rattrs.get(ATTR_COOKIE, [None])[0]
                self._next_roc = time.monotonic() + 4.6
            pending.extend(ev)
        out = []
        wait = min(timeout, max(0.0, self._next_roc - time.monotonic()))
        if not pending:
            pending.extend((kind, cmd, attrs) for kind, _, cmd, attrs, _
                           in self._g.recv_all(wait))
        for mtype, cmd, mattrs in pending:
            if mtype != self._fam:
                continue
            if cmd == CMD_CANCEL_REMAIN_ON_CHANNEL:
                if (self._roc_cookie is not None and
                        self._roc_cookie in mattrs.get(ATTR_COOKIE, []) and
                        struct.pack("<Q", self._wdev) in mattrs.get(ATTR_WDEV, [])):
                    self._next_roc = 0.0
                    self._roc_cookie = None
                continue
            if cmd != CMD_FRAME:
                continue
            if ATTR_FRAME not in mattrs:
                continue  # TX cookie reply, not a received frame
            p = parseActionFrame(mattrs[ATTR_FRAME][0])
            if p is not None:
                out.append((p["src"], p["payload"]))
        return out

    def close(self):
        if self._g is None:
            return
        try:
            if self._started_by_us and self._wdev is not None:
                self._g.send(self._fam, CMD_STOP_P2P_DEVICE,
                             attr_u64(ATTR_WDEV, self._wdev))
            if self._created and self._wdev is not None:
                self._g.send(self._fam, CMD_DEL_INTERFACE,
                             attr_u64(ATTR_WDEV, self._wdev))
        finally:
            self._g.sock.close()
            self._g = None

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
          and f_v2[0] == 0xD0 and f_v2[MAC_HDR_LEN + 14] == 0x02)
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
    class _FakeScanGenl:
        def __init__(self, errs):
            self.errs = list(errs)
            self.reqs = []
        def request(self, fam, cmd, attrs=b"", timeout=2.0, expect_response=False):
            self.reqs.append((cmd, parse_attrs(attrs)))
            return (self.errs.pop(0), {}, [])
        def recv_all(self, timeout=0.5):
            return [(0, 0, CMD_NEW_SCAN_RESULTS,
                     parse_attrs(attr_u32(ATTR_IFINDEX, 4)), 0)]

    n = object.__new__(rpiNow)
    n.iface, n.verbose, n._fam, n._ifindex = "wlan0", False, 20, 4
    n.scan_kicked = False
    n._g = _FakeScanGenl([-errno.EBUSY, 0])
    ok_kick = n.scan_kick(timeout=1.0, retries=2, retry_delay=0.0)
    check("scan_kick retries -EBUSY and completes",
          ok_kick and n.scan_kicked and len(n._g.reqs) == 2
          and n._g.reqs[0][0] == CMD_TRIGGER_SCAN
          and ATTR_SCAN_SSIDS in n._g.reqs[0][1])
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
