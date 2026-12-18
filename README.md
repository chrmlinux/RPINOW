# RPINOW — Raspberry Pi Zero W 内蔵 Wi-Fi だけで ESP-NOW

[English](README.en.md)

姉妹プロジェクト: [UNQNOW](https://github.com/chrmlinux/UNQNOW)（Arduino UNO Q 内蔵 Wi-Fi だけで ESP-NOW）

Raspberry Pi Zero W の内蔵 Wi-Fi チップ（BCM43438）だけで、
ESP32 ノードと ESP-NOW の送受信を行うプロジェクトです。
外付けドングルも、ESP32 のブリッジも使いません。
無線ファームウェアは純正のままです。

リナちゃんが考案しました。
「チップが Espressif 製でないから ESP-NOW は無理」という
思い込みへの反証として生まれました。ESP-NOW は
802.11 のベンダー固有アクションフレームであり、形式を
合わせれば、相手はチップを選びません。

## 技適について

技適を無視することも出来ます。しかしプログラマとして、
ここでは技適対応の範囲のみを公開します。

- 無線ファームウェアは純正のまま、一切変更しません。
- 送信は、ドライバが通常動作として持つ Wi-Fi Direct
  （P2P）のアクションフレーム送信経路を使います。
- ホスト側ドライバの分類ゲートについては
  [src/gate/README.md](src/gate/README.md) に明記します。
  自分の国の電波法を確認したうえで使ってください。
- パッチ済み無線ファームウェアを使う経路は、私的な
  実験に留め、公開しません。

## 仕組み

- Pi 側は Python 標準ライブラリのみのライブラリ
  （`src/rpiNow.py`）が nl80211 経由で
  P2P-Device インタフェースを起動し、チャンネル 1 に
  滞在して、ESP-NOW フレームを送受信します。
- Pi からの送信はブロードキャストで、全 ESP ノードに
  届きます。
- 純正ファームウェアは、ブロードキャストのベンダー
  アクションフレームをホストへ報告しません。白ヤギさんが
  手紙を食べてしまうのです。そこで ESP ノードは Pi の
  hello を受けると Pi の MAC を覚え、Pi 宛ての
  ユニキャストも送ります。自分宛てのフレームは
  ホストへ報告されます。
- ESP 同士はブロードキャスト、ESP から Pi は
  ユニキャスト、Pi から全員はブロードキャスト。
  これで全方向の送受信が成立します。
- ESP-NOW v2（最大 1470 バイト）に対応しています。
  `--espnow-version 1` で v1 形式に戻せます。

## 構成

- `src/rpiNow.py` — Pi 側ライブラリ（標準ライブラリのみ）
- `examples/rpiNowNode.py` — ライブラリを使う Pi 側サンプル
- `src/gate/` — ホスト側ドライバの分類ゲートの説明
- `src/espNowNode.h` / `src/espNowNode.cpp` — ESP 側ライブラリ
  （`library.properties` 付きの Arduino ライブラリ形式です）
- `examples/espNowNode/espNowNode.ino` — ESP 側サンプル
  （`#include <espNowNode.h>` して使います。書き込むのはこれです）
- `tools/espNowSniff.ino` — ESP 側スニファ
  （プロミスキャス受信、切り分け用）
- `doc/HISTORY.md` — 経緯の詳細

## 使い方

ESP 側は、このフォルダを Arduino の `libraries` に
置いてライブラリとして入れてから、
`examples/espNowNode/espNowNode.ino` を各ボードへ書き込みます。
Pi 側はシリアルコンソールから操作します。

```
sudo systemctl stop NetworkManager wpa_supplicant
sudo PYTHONPATH=../src python3 rpiNowNode.py
```

NetworkManager を止めると Wi-Fi と SSH が切れます。
操作は最初からシリアルコンソールで行ってください。
復旧は `sudo systemctl start NetworkManager` です。

成功すると、Pi のターミナルに5秒ごとに現れます。
MAC アドレスは既定でマスク表示です。

```
TX broadcast: hello from pi 0
RX from DC:54:75:XX:XX:XX(S3): hello unicast from ESP32-S3 0
```

## 経緯

詳細は [doc/HISTORY.md](doc/HISTORY.md) にあります。
2026-12-09 に開始し、2026-12-10 に Pi Zero W /
M5AtomS3 / M5NanoC6 の3台で全方向の送受信を確認しました。
調べた範囲では、Linux の Pi の内蔵チップだけで
ESP-NOW 双方向を行った先行例は見つかりませんでした。

## 発展

Linux マシンが ESP-NOW を直接使えると、アクセスポイントも
IP ネットワークもなしに、ESP32 のセンサ／アクチュエータ
ノードと直接つながります。ROS のようなロボット用途でも、
小さなテレメトリや指令のやり取りに向きます。
大きなデータには向きません。ロマンはあります。

## Install時のコンソール

RPINOW実行時はWi-Fiが止まるため、SSHは切れます。コンソールは次のどちらかを用意してください。

## 1. Serialコンバータを使う場合

USBシリアル変換器をGPIOへ繋ぎます。3.3V品を使ってください。

| Pi | 変換器 |
|---|---|
| 6番 GND | GND |
| 8番 GPIO14 TXD | RX |
| 10番 GPIO15 RXD | TX |

電源ピンは繋ぎません。115200bpsで開きます。

## 2. BTSerialを使う場合

Pi内蔵Bluetoothをシリアル化します。

```
sudo rfkill unblock bluetooth
sudo mkdir -p /etc/systemd/system/bluetooth.service.d
printf '[Service]\nExecStart=\nExecStart=/usr/libexec/bluetooth/bluetoothd -C\n' | sudo tee /etc/systemd/system/bluetooth.service.d/compat.conf
sudo systemctl daemon-reload
sudo systemctl restart bluetooth
sudo sdptool add SP
sudo rfcomm watch hci0 1 /sbin/getty rfcomm0 115200 vt100
```

別SSHでペアリング用に開きます。

```
bluetoothctl
default-agent
```

WindowsのBluetooth設定でPiを接続すると、COMポートが増えます。番号は環境で変わります。開いてEnterでloginが出ます。

## 動作機種

◎：動作確認済
△：実機未確認

| 機種 | 状態 |
|---|---|
| Raspberry Pi Zero W／WH | ◎ |
| Raspberry Pi 3A+ | ◎ |
| Raspberry Pi Zero 2 W | ◎ |
| Intel Wi-Fi 9560 | ◎ |
| Raspberry Pi 4 | ◎ |
| Raspberry Pi 5 | △ |

公開するにあたり、使われる皆様に大変申し訳ないのですが、 "人柱"となり RPINOW を検証頂きたいです。 Pi 5 は実機未確認です。

Pi 4 は、リナちゃんがNAS(Rapi4B)を使って検証しました💦
