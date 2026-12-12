#!/bin/sh
# Build and install the RPINOW gate modules on this Pi.
# No prebuilt binary is shipped: the modules are generated
# here, from the patch next to this script, against the
# running kernel. The radio firmware is not touched.
set -e
cd "$(dirname "$0")"
KREL=$(uname -r)
KVER=$(echo "$KREL" | cut -d. -f1,2)
echo "kernel: $KREL"

sudo apt-get update
sudo apt-get install -y git build-essential bc bison flex \
    libssl-dev "linux-headers-$KREL"

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
git clone --depth 1 --filter=blob:none --sparse \
    -b "rpi-$KVER.y" https://github.com/raspberrypi/linux \
    "$WORK/linux"
cd "$WORK/linux"
git sparse-checkout set net/wireless \
    drivers/net/wireless/broadcom/brcm80211
git apply "$OLDPWD/gate.patch"

HDR=/lib/modules/$KREL/build
make -C "$HDR" M="$PWD/net/wireless" modules
make -C "$HDR" \
    M="$PWD/drivers/net/wireless/broadcom/brcm80211" modules

K=/lib/modules/$KREL
for m in kernel/net/wireless/cfg80211 \
    kernel/drivers/net/wireless/broadcom/brcm80211/brcmfmac/brcmfmac; do
  base=$(basename "$m")
  src=$(find . -name "$base.ko" | head -1)
  [ -f "$K/$m.ko.xz.gate-stock" ] || \
    sudo cp "$K/$m.ko.xz" "$K/$m.ko.xz.gate-stock"
  xz -c "$src" | sudo tee "$K/$m.ko.xz" >/dev/null
done
sudo depmod -a
echo "installed. reboot to load."
echo "restore: copy each .ko.xz.gate-stock back and depmod -a"
