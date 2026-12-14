#!/usr/bin/env python3
"""RPINOW sample: Pi-side ESP-NOW node using the rpinow library.

Broadcasts "hello from pi N" every 5 seconds and prints
received unicast hellos from ESP nodes.

Usage (serial console; stopping NetworkManager drops SSH):
  sudo systemctl stop NetworkManager wpa_supplicant
  sudo PYTHONPATH=../src python3 rpiNowNode.py
  sudo PYTHONPATH=../src python3 rpiNowNode.py --espnow-version 1
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__),
                                "..", "src"))
from rpiNow import rpiNow, dispMac, nodeLabel


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iface", default="wlan0")
    ap.add_argument("--interval", type=float, default=5.0)
    ap.add_argument("--espnow-version", type=int, default=2,
                    choices=[1, 2])
    ap.add_argument("--scan-kick", action="store_true",
                    help="run one-shot full-band scan before P2P start")
    args = ap.parse_args()
    if os.geteuid() != 0:
        print("run with sudo", file=sys.stderr)
        return 1
    with rpiNow(iface=args.iface,
                version=args.espnow_version,
                verbose=True,
                scan_kick=args.scan_kick) as node:
        print("using P2P device %s, MAC %s"
              % (node.name, dispMac(node.mac, "Pi", True)))
        counter = 0
        next_tx = time.monotonic() + 1.0
        try:
            while True:
                now = time.monotonic()
                if now >= next_tx:
                    node.send(("hello from pi %d"
                               % counter).encode())
                    print("TX broadcast: hello from pi %d"
                          % counter)
                    counter += 1
                    next_tx = now + args.interval
                for src, payload in node.poll(0.3):
                    text = payload.decode("utf-8", "replace")
                    print("RX from %s: %s"
                          % (dispMac(src, nodeLabel(text),
                                      True), text))
        except KeyboardInterrupt:
            pass
    print("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
