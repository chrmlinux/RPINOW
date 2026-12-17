---
summary: "Reproduce and test two ways an ESP-NOW unicast can stall in the Broadcom gate."
read_when:
  - Debugging a two-second send or an unexpected off-channel completion
  - Changing the transmit gate or testing it on another Raspberry Pi
title: "Unicast Completion Tests"
---

# Unicast Completion Tests

The Broadcom driver can receive TX status before `actframe` returns.
At that point `wait_for_offchan_complete` still describes the previous
send. If the previous send was off channel and the new one stays on the
listen channel, a successful TX can leave the caller waiting for an
event that never comes. An explicit `NO_ACK` on the listen channel can
also leave the caller waiting until the two-second timeout.

For recognized ESP-NOW unicasts, the callback records success or
`NO_ACK` immediately. The sender decides whether to wait for off-channel
cleanup after submission and after receiving TX status. It checks that
the matching listen is still active. This matters if the listen expires
during either step. Both notifications can arrive before the first wait,
so the sender consumes them without resetting the completion counter.
Both waits share one timeout budget. A missing status can still time out.

`NO_ACK` remains a failure. A link ACK alone cannot establish that the
receiver processed a message. The gate still submits one attempt.
Rebuild the gate modules to use this change.

## Run Without Hardware

From the RPINOW root, run either command with Python 3, Git and a C11
compiler. Both check the hashes of the three Raspberry Pi Linux input
files. The second option downloads them with curl.

```sh
python3 -B tests/gate.py --linux /path/to/linux
python3 -B tests/gate.py --fetch
```

The test compiles the actual patched classifiers, send loop, submission
and callbacks with stub kernel services. It injects early and late TX
status, explicit failure, listen expiry, delayed off-channel events,
missing events and submission errors. It also checks broadcast and
ordinary Wi-Fi Direct behavior. The simulation controls event order.
Use hardware to check timing.

## Repeat on Hardware

Use a separate management link, a single sender and an unassociated
radio. Compare the original and rebuilt transmit gates on the same
kernel. Keep the Python sender, firmware, channel and payload fixed.
Record both the duration of each send and the peer's independent
receipt log.

1. Hold one peer in reset. Send six unicasts to it per build, then
   reverse the order. Check that every TX status has ACK clear.
2. Alternate a listen on channel 6 with a listen on channel 1. Keep
   transmission on channel 1. Log the prior wait flag, the TX callback
   relative to submission, the new wait flag and off-channel events.
3. Send immediately before and after the end of a 200 ms listen.
   Repeat with a 300 ms pause after the first send to expose callbacks
   arriving after return. Check for a status for every call, including
   any call that exceeds one second.
4. With live peers, suppress a first application reply and retry that
   peer. Count actions, confirmations and duplicate requests separately.

On a Zero WH running kernel `6.18.65+rpt-rpi-v6` and firmware
`7.45.96.s1`, the median send to the offline peer fell from 2,052 ms
to 58 ms over 12 calls per build. Neither reported an ACK for the
offline peer. In four timing tests per build, the original gate
stalled on five of 660 acknowledged sends. Each time, TX success
arrived during submission while the previous wait flag was set.
The new gate saw that sequence five times without stalling. All 660
replies arrived on each build. Off-channel cleanup can
still take about 200 ms. Test other radios and firmware independently.

In a separate four-peer trial, one peer deliberately suppressed its
first reply to each command. All 1,920 actions per build executed once.
The Pi confirmed all four peers by 200 ms for 462/480 commands on the
original gate and 459/480 on the new one. Neither build stalled for
one second in that workload. Those measurements do not establish a
change in delivery reliability.
