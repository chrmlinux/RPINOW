// espNowNode.cpp - see espNowNode.h

#include "espNowNode.h"

#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <esp_mac.h>

static const uint8_t BROADCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

espNowNode *espNowNode::instance = NULL;

espNowNode::espNowNode()
    : channel(1), piPeerKnown(false), piPeerPending(false), userCb(NULL) {
  memset(piMac, 0, sizeof(piMac));
  memset(pendingPiMac, 0, sizeof(pendingPiMac));
  instance = this;
}

const char *espNowNode::chipName() const {
#if defined(CONFIG_IDF_TARGET_ESP32C3)
  return "ESP32-C3";
#elif defined(CONFIG_IDF_TARGET_ESP32S3)
  return "ESP32-S3";
#elif defined(CONFIG_IDF_TARGET_ESP32)
  return "ESP32";
#else
  return "ESP";
#endif
}

static void printMac(const uint8_t *mac) {
  Serial.printf("%02X:%02X:%02X:%02X:%02X:%02X",
                mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

// Short display label for a node name ("ESP32-S3" -> "S3").
static const char *shortLabel(const char *name) {
  if (strcmp(name, "ESP32-S3") == 0) return "S3";
  if (strcmp(name, "ESP32-C3") == 0) return "C3";
  return name;
}

static void printMacMasked(const uint8_t *mac, const char *label) {
  Serial.printf("%02X:%02X:%02X:XX:XX:XX(%s)",
                mac[0], mac[1], mac[2], label);
}

static void printMacForLog(const uint8_t *mac, const char *label) {
#if ESPNOW_MASK_MAC
  printMacMasked(mac, label);
#else
  (void)label;
  printMac(mac);
#endif
}

// Node name out of a payload of the form "hello from <NAME> <n>".
// Returns an empty string when the payload has another shape.
static void payloadName(const uint8_t *data, int len, char *out, size_t outSize) {
  char buf[96];
  int n = len < (int)sizeof(buf) - 1 ? len : (int)sizeof(buf) - 1;
  memcpy(buf, data, n);
  buf[n] = '\0';
  out[0] = '\0';
  const char *p = strstr(buf, "hello from ");
  if (p == NULL) {
    return;
  }
  p += strlen("hello from ");
  size_t i = 0;
  while (p[i] != '\0' && p[i] != ' ' && i < outSize - 1) {
    out[i] = p[i];
    i++;
  }
  out[i] = '\0';
}

bool espNowNode::begin(uint8_t ch) {
  channel = ch;
  WiFi.mode(WIFI_STA);
  WiFi.disconnect();

  esp_err_t chErr = esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE);
  if (chErr != ESP_OK) {
    Serial.printf("esp_wifi_set_channel failed: %d\n", (int)chErr);
  }

  uint8_t staMac[6] = {0};
  esp_err_t macErr = esp_read_mac(staMac, ESP_MAC_WIFI_STA);
  Serial.print("This node: ");
  Serial.print(chipName());
  Serial.print("  MAC: ");
  if (macErr == ESP_OK) {
    printMacForLog(staMac, shortLabel(chipName()));
    Serial.println();
  } else {
    Serial.printf("esp_read_mac failed: %d\n", (int)macErr);
  }

  if (esp_now_init() != ESP_OK) {
    Serial.println("esp_now_init failed");
    return false;
  }
  esp_now_register_recv_cb(
      (esp_now_recv_cb_t)&espNowNode::onDataRecv);

  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, BROADCAST_MAC, 6);
  peer.channel = channel;
  peer.encrypt = false;
  peer.ifidx = WIFI_IF_STA;
  if (esp_now_add_peer(&peer) != ESP_OK) {
    Serial.println("esp_now_add_peer (broadcast) failed");
    return false;
  }

  Serial.printf("ESP-NOW node ready (channel %u)\n", channel);
  return true;
}

void espNowNode::loop() {
  // Add the Pi as a unicast peer once its MAC was learned.
  // The receive callback only records the MAC; esp_now_add_peer
  // is called here, where it is safe.
  if (piPeerPending) {
    piPeerPending = false;
    esp_now_peer_info_t peer = {};
    memcpy(peer.peer_addr, pendingPiMac, 6);
    peer.channel = channel;
    peer.encrypt = false;
    peer.ifidx = WIFI_IF_STA;
    esp_err_t err = esp_now_add_peer(&peer);
    if (err == ESP_OK || err == ESP_ERR_ESPNOW_EXIST) {
      memcpy(piMac, pendingPiMac, 6);
      piPeerKnown = true;
      Serial.print("Pi peer added: ");
      printMacForLog(piMac, "pi");
      Serial.println();
    } else {
      Serial.printf("esp_now_add_peer (Pi) failed: %d\n", (int)err);
    }
  }
}

bool espNowNode::sendBroadcast(const uint8_t *data, size_t len) {
  return esp_now_send(BROADCAST_MAC, data, len) == ESP_OK;
}

bool espNowNode::sendBroadcast(const char *msg) {
  return sendBroadcast((const uint8_t *)msg, strlen(msg));
}

bool espNowNode::sendPi(const uint8_t *data, size_t len) {
  if (!piPeerKnown) {
    return false;
  }
  return esp_now_send(piMac, data, len) == ESP_OK;
}

bool espNowNode::sendPi(const char *msg) {
  return sendPi((const uint8_t *)msg, strlen(msg));
}

void espNowNode::onDataRecv(const void *info, const uint8_t *data, int len) {
  if (instance == NULL) {
    return;
  }
  const esp_now_recv_info_t *recvInfo = (const esp_now_recv_info_t *)info;
  instance->handleRecv(recvInfo->src_addr, data, len);
}

void espNowNode::handleRecv(const uint8_t *srcMac,
                            const uint8_t *data, int len) {
  Serial.print("RX from ");
  char name[24];
  payloadName(data, len, name, sizeof(name));
  printMacForLog(srcMac, shortLabel(name));
  Serial.print(": ");
  for (int i = 0; i < len; i++) {
    Serial.print((char)data[i]);
  }
  Serial.println();

  // Learn the Pi / UNO Q MAC from its broadcast hello.
  if (strcmp(name, "pi") == 0 || strcmp(name, "unoQ") == 0) {
    if (!piPeerKnown || memcmp(piMac, srcMac, 6) != 0) {
      memcpy(pendingPiMac, srcMac, 6);
      piPeerPending = true;
    }
  }

  if (userCb != NULL) {
    userCb(srcMac, data, len);
  }
}
