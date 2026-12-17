# `wpa_supplicant` / NetworkManager Coexistence Notes (Pi 3A+ / Pi Zero 2 W)

[日本語](COEXISTENCE.md)

RPINOW uses an `nl80211` `P2P_DEVICE` (`p2p-dev-wlan0`) on stock Broadcom radio firmware. If another process such as `wpa_supplicant` already started the device, `CMD_START_P2P_DEVICE` can still return success. RPINOW also accepts `-EBUSY`. On close or failed frame registration, RPINOW releases its socket and only stops devices it created. A pre-existing device remains running even if RPINOW was the first to start it.

## Test Environment
- **OS:** DietPi on both Pi 3A+ and Pi Zero 2 W (kernel `6.18.65+rpt-rpi-v8`). **Raspberry Pi OS is untested.**

## Measured Behavior by Chipset (Stock Firmware)

### Raspberry Pi 3A+ (DietPi / BCM43455 / FW `7.45.265`)
- Bidirectional ESP-NOW v1 and v2 (with `0xD0` frame control) verified alongside direct `wpa_supplicant` STA without dropping SSH.
- **2.4 GHz same-channel (ch 1 STA, v1, 30 rounds):** `95%` RX (`57/60`: `30/30` unicast, `27/30` broadcast).
- **5 GHz (ch 36 STA):** Bidirectional works within single-radio off-channel TDM limits (`41.7%` / `25/60` v1 baseline; `16 RX / 60s` with `0` duplicates on v2 unicast + `max_retry=1` patch).
- Does not require `scan_kick`.

### Raspberry Pi Zero 2 W (DietPi / BCM43430/2 / FW `9.88.4.77`)
- **Cold-start RX suppression:** Immediately after a cold start with `wlan0` associated, firmware suppresses `BRCMF_E_ACTION_FRAME_RX` (event 75), yielding `0` RX (a single-channel scan `iw dev wlan0 scan freq 2412` does not clear it).
- **Workaround (full-band scan kick):** Triggering one standard full-band active `nl80211` scan on `wlan0` (`iw dev wlan0 scan` or `--scan-kick`) unlocks both broadcast and unicast RX without disconnecting `wlan0` (verified under NetworkManager: `24/24` RX over a 60 s soak, `wlan0` `COMPLETED`, `0%` ping loss).
- **Fallback:** Stopping `wpa_supplicant` also restores RX.

## Caveats
- **NetworkManager / OS status:** NetworkManager-managed coexistence is verified on DietPi (Pi Zero 2 W, with `--scan-kick`). Pi 3A+ (DietPi) is verified with direct `wpa_supplicant` only; NetworkManager on Pi 3A+ and Raspberry Pi OS overall are untested.
- **Concurrent P2P:** Active Wi-Fi Direct usage in `wpa_supplicant` will contend with RPINOW for `REMAIN_ON_CHANNEL`.
