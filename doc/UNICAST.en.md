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

For recognized ESP-NOW unicasts, the callback records the listening
state when TX status arrives. A listen that ends before TX can require
off-channel cleanup. If a matching listen ends after TX while the sender
is waiting to run, the radio may never send that cleanup event. The
sender uses the saved state and the submitted channel to decide.

Both notifications can arrive before the first wait, so the sender
consumes them without resetting the completion counter. Both waits
share one timeout budget. Cleanup before TX could belong to a previous
send. The driver ignores it and may time out if no later event arrives.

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
4. Broadcast a numbered command to four peers. Rotate which peer
   withholds its reply to the broadcast. After 100 ms, send one
   unicast retry to each peer still outstanding. Tag the retry and
   keep the same command ID. The peer must reply to the retry even
   if it missed the broadcast, and execute each command only once.
   Count a group as complete if all four replies arrive within 200 ms
   of the broadcast. Check each receiver's action log independently.
5. In a test build, pause the sending thread immediately after the first
   wait returns. Keep the callback free to run. Compare 12 ms and 230 ms
   pauses on a matching listen. Record the TX, listen expiry and cleanup
   times. If TX preceded expiry, check that resuming the sender adds no
   second wait. Use a different listen channel without a pause to check
   real cleanup.

## Initial Comparison

The following measurements used the first version of the fix, which
sampled the listen a second time in the sending thread.

On a Zero WH running kernel `6.18.65+rpt-rpi-v6` and firmware
`7.45.96.s1`, the median send to the offline peer fell from 2,052 ms
to 58 ms over 12 calls per build. Neither reported an ACK for the
offline peer. In four timing tests per build, the original gate
stalled on five of 660 acknowledged sends. Each time, TX success
arrived during submission while the previous wait flag was set.
The new gate saw that sequence five times without stalling. All 660
replies arrived on each build. Off-channel cleanup can
still take about 200 ms. Test other radios and firmware independently.

In the four-peer recovery test, the Pi received all four confirmations
within 200 ms for **240/240 commands on each gate**. Each gate ran
two blocks of 120 commands in an A/B/B/A comparison. The ESP32 and
three ESP8266s recorded 960 actions per gate, each executed once,
with no receiver queue drops.

## Listen Expiry After TX

On the same Zero WH, I alternated the original fix and this revision
in four blocks, reversing their order on the second pass. Each block
had 32 sends. On eight sends per block a diagnostic build deliberately
paused the sender for 230 ms after the first wait. The radio reported
success before the listen expired on all 32 delayed sends.

| Deliberately paused sends | Original fix | State saved at TX |
| --- | ---: | ---: |
| Waited until timeout | 16/16 | 0/16 |
| Median including the 230 ms pause | 2,273 ms | 234 ms |
| Application replies | 16/16 | 16/16 |

All 96 other sends in these blocks also received replies without a
timeout. The pause forced the event order. These measurements do
not estimate its frequency under ordinary load.
