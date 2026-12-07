# 同じ知らせを繰り返さない仕組み（画像パイプラインの auto.py から、そのまま写したもの）
# パイプラインは10分おきに様子を確認する。止まったままだと、確認のたびに同じ通知が届いてしまう。
# そこで「どの知らせを、いつ送ったか」を控えに残し、同じ知らせは一定時間に1回だけ送る。
#
# 関数の中身は auto.py と同じ。変えたのは控えファイルの場所だけ
# （試しで本番の控えを書き換えないよう、別の場所にした）。
#
# 使い方（試し送り）:
#   python3 notify_auto.py done   … 「ダウンロードが終わった」知らせの見本を送る
#   python3 notify_auto.py stop   … 「止まった」知らせの見本を送る。6時間以内の2回目は送らない
#   python3 notify_auto.py reset  … 控えを消して、もう一度送れるようにする

import json
import sys
import time
from pathlib import Path

import notify_flow as flow   # パイプラインでは flow.py。通知を送る部品

# ------------------------------------------------------------
# 設定
# ------------------------------------------------------------

LOG_DIR = Path.home() / ".cache" / "kadai10_notify"   # パイプラインでは ~/Library/Logs/image-pipeline
NOTICE_FILE = LOG_DIR / "last_notice.json"   # 同じ知らせを繰り返さないための控え
NOTICE_KEEP_SECONDS = 14 * 24 * 3600         # 控えは2週間で捨てる（知らせごとに覚えるので、たまり続けないように）
RENOTIFY_HOURS = 6               # 同じ内容の知らせは、この時間に1回だけ


def log(message):
    """日時つきで表示する（launchd から呼ばれたときは、これがログファイルに残る）。"""

    print(f"[{flow.now_text()}] {message}", flush=True)


def notify_once(key, text, repeat_hours=RENOTIFY_HOURS):
    """Discord に知らせる。ただし同じ内容（key）は repeat_hours 時間に1回だけ。

    10分おきに確認するので、これが無いと同じ知らせが10分おきに届いてしまう。
    """

    now = time.time()
    sent_at = load_notice_times()
    if now - sent_at.get(key, 0.0) < repeat_hours * 3600:
        log("（同じ内容を最近知らせたので、Discord には送りません）")
        return False

    sent = flow.notify_discord(text)
    if not sent:
        # 送れなかったものは「知らせた」ことにしない。次の確認でもう一度送る（必ず届けるため）
        log("Discord に知らせを送れませんでした。次の確認でもう一度送ります")
        return False
    # 知らせごとに「いつ送ったか」を覚える（2026-12-02 から。前は最後の1件しか覚えていなかったので、
    # 2つの知らせが交互に出ると、10分おきに繰り返していた）。古い控えは捨てて、ファイルが膨らまないようにする
    sent_at = {k: at for k, at in sent_at.items() if now - at < NOTICE_KEEP_SECONDS}
    sent_at[key] = now
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        NOTICE_FILE.write_text(json.dumps({"keys": sent_at}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return sent


def load_notice_times():
    """知らせの控え（どの知らせを、いつ送ったか）を読む。読めなければ空。"""

    try:
        record = json.loads(NOTICE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(record, dict):
        return {}
    times = {}
    keys = record.get("keys")
    if isinstance(keys, dict):
        for key, at in keys.items():
            try:
                times[str(key)] = float(at)
            except (TypeError, ValueError):
                continue
    elif "key" in record:
        # 古い形式（最後の1件だけ）の控えも読めるようにしておく
        try:
            times[str(record["key"])] = float(record.get("at", 0))
        except (TypeError, ValueError):
            pass
    return times


# ------------------------------------------------------------
# ここから下は、提出用の試し送り（パイプラインには無い）
# ------------------------------------------------------------

def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("done", "stop", "reset"):
        print("使い方: python3 notify_auto.py done | stop | reset")
        return

    if sys.argv[1] == "done":
        # 318枚を取り終えて、10分12秒かかった、という見本
        flow.notify_download_done(318, 318, 0, 0, 318, 612, True)
        return

    if sys.argv[1] == "stop":
        notify_once(
            "demo-stop",
            "【image-pipeline】⚠️ 止まりました（見本）\n"
            "枚数がそろっていません\n"
            "同じ知らせは6時間に1回だけ届きます",
        )
        return

    if NOTICE_FILE.exists():
        NOTICE_FILE.unlink()
    print("控えを消しました")


if __name__ == "__main__":
    main()
