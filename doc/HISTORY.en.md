# RPINOW history

## It began five years ago

More than five years ago, I built M5WalkyTalky: recorded
voice broadcast over ESP-NOW in 250-byte chunks between
two M5StickC units. I have been doing the same thing all
along. It is romance.

## Hardware experiments (2026-12-09)

Nothing was published. The hardware experiments began
only a day or two before.

The assumption was that ESP-NOW belongs to Espressif chips.
In fact ESP-NOW is an 802.11 vendor-specific action frame
(category 127, OUI 18:FE:34). Match the format, and any radio
with monitor mode and frame transmission should be able to
speak it.

So the goal became bidirectional ESP-NOW using only the
Raspberry Pi Zero W's onboard chip (BCM43438). External
dongles and ESP32 bridges were excluded from the start:
that would not be RPINOW.

I had, more than five years earlier, built
M5WalkyTalky: two first-generation M5StickC units
broadcasting recorded voice over ESP-NOW in 250-byte chunks.
Same thing, all along. It is romance.

## First route: monitor mode (private experiment, unpublished)

The stock firmware cannot put the BCM43438 into monitor mode.
A patched-firmware route achieved bidirectional communication
on 2026-12-10, but that leaves the certified radio
configuration. That route stays a private experiment and is
not distributed. Ignoring radio regulations is possible;
as a Shin-programmer, only the compliant part is published.

Lessons from that route:

- Converting wlan0 itself to monitor type drops every
  transmitted frame. A dedicated mon0 interface is correct.
- Current ESP-IDF transmits ESP-NOW as subtype 14
  (Action No Ack) with version byte 0x02, not the documented
  v1.0 form. Parsers must accept both.

## Second route: stock firmware (2026-12-10)

Back on stock radio firmware, we examined the Wi-Fi Direct
(P2P) action-frame path, which is normal driver operation.

The transmit path exists end to end in the stock driver:
nl80211 management-frame TX down to brcmfmac's actframe
iovar. The only walls were two host-side classification
gates (see [../src/gate/README.md](../src/gate/README.md)).

Hardware results:

- Transmit works. An ESP32-S3 received the Pi's hello.
- Receive does not. Not one ESP broadcast reached the host.
  The stock firmware does not report broadcast vendor action
  frames to the host. The white goat eats the letter.

## The unicast answer (2026-12-10)

After much thought, I devised this: each node announces its
MAC, and senders unicast to peers, using the source MAC
address already in the frame header. No separate roster
needs distributing, because the hello's header is the
announcement. An ESP node that hears the Pi's
hello registers the Pi's MAC as a peer and also sends a
unicast copy addressed to the Pi.

It works: the stock firmware does report action frames
addressed to the device itself.

The same day, a Pi Zero W, an M5AtomS3, and an M5NanoC6
confirmed all-direction communication: ESP to ESP by
broadcast, ESP to Pi by unicast, Pi to all by broadcast.
Stock radio firmware plus host-side gates only.

An ESP-NOW-over-UDP bridge variant was also built along the
way, then stopped as "not beautiful". Beauty is a criterion.

## Pi 3/4/5

My hardware confirmation is on the Zero W (BCM43438).
The Pi 3A+/3B+/4/5 use a different chip (BCM43455),
with the same gatekeeper.

The method is the same P2P-device approach as the Zero W.
Escaping into AP mode is not the main road. The cheap
board is the main road.

Once it works on the Zero W, we are on the same field.

There is a rumor that someone else, making full use of AI
as if they had taken a demon's head, built a similar
system; but that is AP mode, not the P2P-device approach,
so it cannot be called RPINOW.

Code is better written "using your hands and thinking
with your own head."

## v2 (2026-12-10)

The Pi side gained ESP-NOW v2 support (up to 1470 bytes, up
to six vendor elements). v2 is the default;
`--espnow-version 1` reverts to v1. Confirmed on hardware.

## Afterwards

- 2026-12-10: posted as #RPINOW; response came from abroad
  as well.
- 2026-12-11: introduced toward the ROS community.
  Communication without IP rides the radio directly, with
  no connection procedure.
- Within the range searched, no predecessor was found for
  bidirectional ESP-NOW using only a Linux Pi's onboard

## Verification

- `python3 src/rpiNow.py --selftest` — frame build/parse,
  v1/v2 forms, masked display. 12 checks, all pass.
- Hardware (2026-12-10): Pi Zero W, M5AtomS3, M5NanoC6,
  all-direction traffic on channel 1.

## Distribution form (2026-12-12)

Preparing publication, the distribution form was examined.

- Transmission must pass the gatekeepers; replacing two
  kernel modules (cfg80211, brcmfmac) is mandatory.
  Python alone cannot transmit. Reception works with
  Python alone, but RPINOW is send and receive.
- Bundling a prebuilt binary is not acceptable.
  Putting a binary into the Pi is forbidden.
- Downloading via apt and generating the binary on each
  user's own Pi is allowed, because there is source.
  Distribution is the source (`gate.patch`) and the
  build script (`buildGate.sh`) only. Re-run it after a
  kernel upgrade.
- The modem firmware is not changed. Rewriting firmware,
  as nexmon does, is outside certification and unlawful.
  Only two classification checks on the kernel side
  change; frequency, power, and modulation do not.
- However, enabling injection of arbitrary action frames
  is the point at issue, and whether this is within the
  certification scope has no settled interpretation.
  This gray area is stated plainly in the publication.

"Take on what no one else can do. Let's do it. — by President Son"
