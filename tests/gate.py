"""Compile and exercise the patched brcmfmac send path without a radio."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
DRIVER = Path("drivers/net/wireless/broadcom/brcm80211/brcmfmac")
KERNEL = "5eafcb4f0fe5b158f2c91895d337cbe93bc55cdb"
FILES = {
    DRIVER / "p2p.c": "96d95f329ac570bc3dedcd107e657727505c5ea7ca85403ca8078c3566bcadad",
    DRIVER / "p2p.h": "22ef3d1394b01eb096c67fcd08396f2b233ac840af1632d52716580088a6567f",
    Path("net/wireless/mlme.c"): "e298708b6fc282f2a57aaf8fc8de173444dbc311a9bc7ae01d1f459db7fb56fe",
}


def prepare(root, linux):
    for path, digest in FILES.items():
        dest = root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        if linux:
            dest.write_bytes((linux / path).read_bytes())
        else:
            url = f"https://raw.githubusercontent.com/raspberrypi/linux/{KERNEL}/{path}"
            subprocess.run(["curl", "-fsSL", "--retry", "3", "-o", dest, url], check=True)
        if hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected kernel source for {path}")
    patch = HERE.parent / "src/gate/gate.patch"
    subprocess.run(["git", "apply", "--whitespace=error", patch], cwd=root, check=True)


def section(source, first, after):
    start = source.index(first)
    return source[start:source.index(after, start)]


def check(root):
    c = (root / DRIVER / "p2p.c").read_text()
    h = (root / DRIVER / "p2p.h").read_text()
    # Keep the real classifiers, retry loop, firmware submission and callbacks.
    (root / "driver.h").write_text(
        section(h, "enum brcmf_p2p_status {", "\n/**") +
        section(c, "#define SOCIAL_CHAN_1", "#define CUSTOM_RETRY_MASK") +
        section(c, "struct brcmf_p2p_pub_act_frame {", "/**\n * brcmf_p2p_print_actframe()") +
        section(c, "int brcmf_p2p_notify_action_tx_complete(", "/**\n * brcmf_p2p_pub_af_tx()") +
        section(c, "bool brcmf_p2p_send_action_frame(", "/**\n * brcmf_p2p_notify_rx_mgmt_p2p_probereq()"))
    binary = root / "gate"
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Werror",
                    "-I", root, HERE / "gate.c", "-o", binary], check=True)
    subprocess.run([binary], cwd=root, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--linux", type=Path, help="local unpatched Raspberry Pi kernel tree")
    source.add_argument("--fetch", action="store_true", help="fetch three pinned kernel files")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        prepare(Path(tmp), args.linux)
        check(Path(tmp))
