# `wpa_supplicant` / NetworkManager 共存メモ（Pi 3A+ / Pi Zero 2 W）

[English](COEXISTENCE.en.md)

RPINOW は純正無線ファームウェアのまま、`nl80211` の `P2P_DEVICE`（`p2p-dev-wlan0`）経由で ESP-NOW を送受信します。`wpa_supplicant` などが既にデバイスを起動していても、`CMD_START_P2P_DEVICE` が成功を返すことがあります。RPINOW は `-EBUSY` の場合もデバイスを再利用します。`close()` 時やフレーム登録失敗時にはソケットを閉じ、RPINOW 自身が作成したデバイスだけを停止します。既存のデバイスは、RPINOW が初めて起動した場合も起動したままにします。

## 検証環境
- **OS:** DietPi（Pi 3A+・Pi Zero 2 W とも DietPi、カーネル `6.18.65+rpt-rpi-v8`）。**Raspberry Pi OS は未検証です。**

## チップ別の実測挙動（純正ファームウェア）

### Raspberry Pi 3A+（DietPi / BCM43455 / FW `7.45.265`）
- `wpa_supplicant` 直結の STA 接続を維持したまま、ESP-NOW v1 / v2（`0xD0` 修正後）の双方向通信を確認済みです。
- **2.4 GHz 同一チャネル（ch 1 STA, v1, 30 ラウンド）:** 受信率 `95%`（`57/60`：unicast `30/30`、broadcast `27/30`）。
- **5 GHz（ch 36 STA）:** 単一無線でのオフチャネル TDM が律速になりますが双方向動作を確認済みです（v1 ベースライン `41.7%`（`25/60`）、v2 ユニキャスト＋`max_retry=1` パッチで `16 RX / 60s`・重複 `0`）。
- `scan_kick` は不要です。

### Raspberry Pi Zero 2 W（DietPi / BCM43430/2 / FW `9.88.4.77`）
- **コールドスタート直後の受信抑止:** `wlan0` が AP 接続済みのコールドスタート直後は、ファームウェアが `BRCMF_E_ACTION_FRAME_RX`（event 75）を抑止し RX が `0` 件になります（単一チャネルスキャン `iw dev wlan0 scan freq 2412` では解除されません）。
- **回避策（全帯域スキャンキック）:** `wlan0` 上で標準の `nl80211` 全帯域アクティブスキャン（`iw dev wlan0 scan` 相当、または `--scan-kick`）を 1 回実行すると、`wlan0` を切断せずブロードキャスト／ユニキャスト双方の RX が復帰します（NetworkManager 管理下・60 秒ソークで `24/24` 受信、`wlan0` 維持・ping 損失 `0%`）。
- **フォールバック:** `wpa_supplicant` を停止した場合も RX は動作します。

## 注意事項
- **NetworkManager / OS について:** DietPi（Pi Zero 2 W）の NetworkManager 管理下では `--scan-kick` 併用での共存を実機検証済みです。Pi 3A+（DietPi）は `wpa_supplicant` 直結のみ検証済みで、Pi 3A+ の NetworkManager 管理下および Raspberry Pi OS 全体は未検証です。
- **P2P の同時利用:** `wpa_supplicant` 側で別の Wi-Fi Direct（P2P）機能を使用している場合は `REMAIN_ON_CHANNEL` が競合します。
