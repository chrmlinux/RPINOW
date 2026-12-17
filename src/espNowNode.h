// espNowNode.h - ESP-NOW node library for RPINOW (ESP32 Arduino core 3.x)
//
// Broadcast hello, plus unicast to the Pi: when a frame from the Pi
// ("hello from pi N" / "hello from unoQ N") is received, the Pi's sender MAC is learned
// from the frame header and registered as a peer, so sendPi() can
// reach the Pi. The Pi's stock firmware does not report broadcast
// vendor action frames to the host; unicast to its own MAC is
// reported. That is the RPINOW way.
//
// Usage:
//   #include <espNowNode.h>
//   espNowNode node;
//   void setup() { Serial.begin(115200); node.begin(); }
//   void loop()  { node.loop(); node.sendBroadcast("hello"); }

#ifndef ESP_NOW_NODE_H
#define ESP_NOW_NODE_H

#include <Arduino.h>

// Display-only option: with ESPNOW_MASK_MAC 1, printed MAC addresses
// show only the OUI (maker) part, as AA:BB:CC:XX:XX:XX(label), so
// serial logs and screenshots carry no device-unique address.
// Communication itself is unchanged.
#ifndef ESPNOW_MASK_MAC
#define ESPNOW_MASK_MAC 1
#endif

class espNowNode {
 public:
  // Receive callback: sender MAC, payload, length.
  typedef void (*recvCallback)(const uint8_t *srcMac,
                               const uint8_t *data, int len);

  espNowNode();

  // Station mode, fixed channel, ESP-NOW init, broadcast peer.
  bool begin(uint8_t channel = 1);

  // Call from loop(): adds the learned Pi peer when pending.
  void loop();

  bool sendBroadcast(const char *msg);
  bool sendBroadcast(const uint8_t *data, size_t len);

  // Unicast to the learned Pi. False until the Pi is learned.
  bool sendPi(const char *msg);
  bool sendPi(const uint8_t *data, size_t len);

  bool piKnown() const { return piPeerKnown; }
  const char *chipName() const;

  // Optional user callback, called for every received frame.
  void setOnReceive(recvCallback cb) { userCb = cb; }

 private:
  static void onDataRecv(const void *info, const uint8_t *data, int len);
  void handleRecv(const uint8_t *srcMac, const uint8_t *data, int len);

  uint8_t channel;
  uint8_t piMac[6];
  uint8_t pendingPiMac[6];
  bool piPeerKnown;
  bool piPeerPending;
  recvCallback userCb;
  static espNowNode *instance;
};

#endif  // ESP_NOW_NODE_H
