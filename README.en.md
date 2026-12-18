# RPINOW — ESP-NOW on the Raspberry Pi Zero W's onboard Wi-Fi alone

[日本語](README.md)

Sister project: [UNQNOW](https://github.com/chrmlinux/UNQNOW) (ESP-NOW with only the Arduino UNO Q's built-in Wi-Fi)

ESP-NOW transmit and receive between a Raspberry Pi Zero W's
onboard Wi-Fi chip (BCM43438) and ESP32 nodes. No external
dongle, no ESP32 bridge. The radio firmware stays stock.

By Rinachan.
It started as a refutation of the assumption that ESP-NOW is
impossible on a non-Espressif chip. ESP-NOW is an 802.11
vendor-specific action frame; match the format and the radio
does not care whose logo is on it.

## Radio regulations

It is possible to ignore radio regulations. As a programmer,
this project publishes only the regulation-compliant part.

- The radio firmware is stock and untouched.
- Transmission uses the Wi-Fi Direct (P2P) action-frame path
  that the driver provides as normal operation.
- The host-side driver classification gates are documented in
  [src/gate/README.md](src/gate/README.md). Check your own
  country's radio law before use.
- The patched-radio-firmware route stays a private experiment
  and is not published.

## How it works

- On the Pi, a pure-standard-library Python library
  (`src/rpiNow.py`) starts a P2P-Device interface over
  nl80211, sits on channel 1, and sends/receives ESP-NOW
  frames.
- The Pi transmits by broadcast; every ESP node receives it.
- The stock firmware does not report broadcast vendor action
  frames to the host. The white goat eats the letter. So each
  ESP node learns the Pi's MAC from its hello and also sends
  a unicast copy addressed to the Pi. Frames addressed to
  the device itself are reported to the host.
- ESP to ESP by broadcast, ESP to Pi by unicast, Pi to all
  by broadcast: all-direction group communication.
- ESP-NOW v2 (up to 1470 bytes) is supported;
  `--espnow-version 1` reverts to the v1 form.

## Layout

- `src/rpiNow.py` — Pi-side library (standard library only)
- `examples/rpiNowNode.py` — Pi-side sample using the library
- `src/gate/` — notes on the host driver classification gates
- `src/espNowNode.h` / `src/espNowNode.cpp` — ESP-side library
  (Arduino library form, with `library.properties`)
- `examples/espNowNode/espNowNode.ino` — ESP-side sample
  (`#include <espNowNode.h>`; this is the one to flash)
- `tools/espNowSniff.ino` — ESP-side sniffer
  (promiscuous receive, for debugging)
- `doc/HISTORY.en.md` — detailed history

## Usage

On the ESP side, put this folder into Arduino's `libraries`
so it is installed as a library, then flash
`examples/espNowNode/espNowNode.ino` to each ESP board.
Operate the Pi from its serial console.

```
sudo systemctl stop NetworkManager wpa_supplicant
sudo PYTHONPATH=../src python3 rpiNowNode.py
```

Stopping NetworkManager drops Wi-Fi and SSH. Use the serial
console from the start. Recover with
`sudo systemctl start NetworkManager`.

On success, the Pi terminal shows, every five seconds
(MAC addresses are masked by default):

```
TX broadcast: hello from pi 0
RX from DC:54:75:XX:XX:XX(S3): hello unicast from ESP32-S3 0
```

## History

Details are in [doc/HISTORY.en.md](doc/HISTORY.en.md).
Started 2026-12-09; on 2026-12-10, all-direction
communication was confirmed among a Pi Zero W, an M5AtomS3,
and an M5NanoC6. Within the range searched, no predecessor
was found for bidirectional ESP-NOW using only a Linux Pi's
onboard chip.

## Outlook

A Linux machine speaking ESP-NOW directly connects to ESP32
sensor/actuator nodes with no access point and no IP network.
For robotics work such as ROS, it suits small telemetry and
commands. Not large data. It does have romance.

## Console during install

Running RPINOW stops Wi-Fi, so SSH drops. Prepare one of these consoles.

### 1. Serial converter

Connect a USB serial converter to the GPIO pins. Use a 3.3V part.

| Pi | Converter |
|---|---|
| Pin 6 GND | GND |
| Pin 8 GPIO14 TXD | RX |
| Pin 10 GPIO15 RXD | TX |

Do not connect the power pin. Open at 115200 bps.

### 2. BTSerial

Turn the Pi's onboard Bluetooth into a serial port.

```
sudo rfkill unblock bluetooth
sudo mkdir -p /etc/systemd/system/bluetooth.service.d
printf '[Service]\nExecStart=\nExecStart=/usr/libexec/bluetooth/bluetoothd -C\n' | sudo tee /etc/systemd/system/bluetooth.service.d/compat.conf
sudo systemctl daemon-reload
sudo systemctl restart bluetooth
sudo sdptool add SP
sudo rfcomm watch hci0 1 /sbin/getty rfcomm0 115200 vt100
```

In a separate SSH session, open pairing.

```
bluetoothctl
default-agent
```

Connect the Pi in Windows Bluetooth settings and a COM port appears. The number varies. Open it and press Enter for the login prompt.

## Supported devices

◎: Verified on hardware
△: Not verified on hardware

| Device | Status |
|---|---|
| Raspberry Pi Zero W/WH | ◎ |
| Raspberry Pi 3A+ | ◎ |
| Raspberry Pi Zero 2 W | ◎ |
| Intel Wi-Fi 9560 | ◎ |
| Raspberry Pi 4 | ◎ |
| Raspberry Pi 5 | △ |

We are very sorry to ask this of our users, but we would like you to become guinea pigs and verify RPINOW. Raspberry Pi 5 has not been verified on hardware.

Pi 4 was verified by Rinachan using her NAS (Rapi4B) 💦
