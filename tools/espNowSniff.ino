// espNowSniff.ino - promiscuous sniffer for ESP-NOW frames
//
// Listens on channel 1 in promiscuous mode and prints every 802.11
// action frame heard over the air, so a raw frame can be compared
// byte by byte against the known-good ESP-NOW format.
//
// Why this exists: the UNO Q reports TX success, but no ESP-NOW node
// receives its frames. This shows whether the frames are on the air
// at all, and what they look like (subtype, version, payload).
//
// Use: flash onto the NanoC6, keep the S3 as an ESP-NOW node, run the
// UNO Q program, and watch this serial output. A line with
// "hello from pi N" means the Q's frame reached the air.
// Works on ESP32 / C3 / S3 / C6. No esp_now init: promiscuous only.

#include <WiFi.h>
#include <esp_wifi.h>

#define SNIFF_CHANNEL 1
#define DUMP_LEN 64

// Display-only: MACs print as OUI + XX:XX:XX, same as the node sketches.
static void printMacMasked(const uint8_t *mac) {
  Serial.printf("%02X:%02X:%02X:XX:XX:XX", mac[0], mac[1], mac[2]);
}

static bool isBroadcastMac(const uint8_t *mac) {
  for (int i = 0; i < 6; i++) {
    if (mac[i] != 0xFF) {
      return false;
    }
  }
  return true;
}

// ESP-NOW payload text out of an action frame (frame[24..] is the body).
// Body: category(1) + OUI(3) + random(4), then vendor elements:
// [221][len][18 FE 34][4][version][payload...], chained for v2.
// Returns false when the frame is not ESP-NOW.
static bool espnowPayloadText(const uint8_t *frame, int len,
                              char *out, size_t outSize) {
  out[0] = '\0';
  if (len < 24 + 8 + 2) {
    return false;
  }
  if (frame[24] != 127) {
    return false;
  }
  if (frame[25] != 0x18 || frame[26] != 0xFE || frame[27] != 0x34) {
    return false;
  }
  size_t used = 0;
  int pos = 24 + 8;
  while (pos + 2 <= len) {
    if (frame[pos] != 221) {
      break;
    }
    int elen = frame[pos + 1];
    if (elen < 5 || pos + 2 + elen > len) {
      break;
    }
    const uint8_t *el = frame + pos + 2;
    if (el[0] != 0x18 || el[1] != 0xFE || el[2] != 0x34 || el[3] != 4) {
      break;
    }
    int plen = elen - 5;
    for (int i = 0; i < plen && used < outSize - 1; i++) {
      out[used++] = (char)el[5 + i];
    }
    out[used] = '\0';
    // Version byte bit 4 (0x10) = more elements follow (v2).
    if ((el[4] & 0x10) == 0) {
      break;
    }
    pos += 2 + elen;
  }
  return used > 0;
}

// ESP-NOW version (low nibble) of the first vendor element, or -1.
static int espnowVersion(const uint8_t *frame, int len) {
  if (len < 24 + 8 + 2 + 5) {
    return -1;
  }
  if (frame[24] != 127 || frame[25] != 0x18 || frame[26] != 0xFE ||
      frame[27] != 0x34) {
    return -1;
  }
  if (frame[32] != 221) {
    return -1;
  }
  return frame[32 + 2 + 4] & 0x0F;
}

static void onPromiscuous(void *buf, wifi_promiscuous_pkt_type_t type) {
  if (type != WIFI_PKT_MGMT) {
    return;
  }
  const wifi_promiscuous_pkt_t *pkt = (const wifi_promiscuous_pkt_t *)buf;
  const uint8_t *frame = pkt->payload;
  int len = pkt->rx_ctrl.sig_len;
  if (len < 24) {
    return;
  }
  // Management frame, subtype 13 = Action (0xD0) or 14 = Action No Ack
  // (0xE0, the form ESP-IDF v2 transmits). Byte 0 low bits are the
  // protocol version, masked out.
  uint8_t fc = frame[0] & 0xFC;
  if (fc != 0xD0 && fc != 0xE0) {
    return;
  }
  int subtype = (frame[0] >> 4) & 0x0F;
  Serial.printf("[sniff] subtype %d len %d rssi %d src ",
                subtype, len, pkt->rx_ctrl.rssi);
  printMacMasked(frame + 10);
  Serial.print(" dst ");
  if (isBroadcastMac(frame + 4)) {
    Serial.print("broadcast");
  } else {
    printMacMasked(frame + 4);
  }
  Serial.println();

  char payload[256];
  if (espnowPayloadText(frame, len, payload, sizeof(payload))) {
    int ver = espnowVersion(frame, len);
    if (ver >= 0) {
      Serial.printf("  ESP-NOW v%d: %s\n", ver, payload);
    } else {
      Serial.printf("  ESP-NOW: %s\n", payload);
    }
  } else {
    if (len >= 25) {
      Serial.printf("  non-ESP-NOW action, category %d\n", frame[24]);
    } else {
      Serial.println("  short action frame");
    }
    return;
  }
  int n = len < DUMP_LEN ? len : DUMP_LEN;
  for (int i = 0; i < n; i++) {
    if (i % 16 == 0) {
      if (i > 0) {
        Serial.println();
      }
      Serial.print("  hex:");
    }
    Serial.printf(" %02X", frame[i]);
  }
  Serial.println();
}

void setup() {
  Serial.begin(115200);
  delay(500);
  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  esp_wifi_set_channel(SNIFF_CHANNEL, WIFI_SECOND_CHAN_NONE);
  esp_wifi_set_promiscuous(true);
  esp_wifi_set_promiscuous_rx_cb(&onPromiscuous);
  Serial.printf("sniffing action frames (subtype 13/14) on channel %d\n",
                SNIFF_CHANNEL);
}

void loop() {
  delay(1000);
}
