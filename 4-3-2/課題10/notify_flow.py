# Discord 通知の部品（画像パイプラインの flow.py から、通知の関数をそのまま写したもの）
# 課題8 は「通知を1件送るだけ」だった。パイプラインでは、これを作業の流れの中から呼んで、
# 作業が終わったとき・止まったときに自動で知らせている。
#
# 関数の中身は flow.py と同じ。変えたのは下の「設定」の送り先だけ
# （試しで本番のチャンネルに届かないよう、課題8 の webhook.env を使う）。
#
# 追加ライブラリは不要（標準ライブラリだけ）

import json
import os
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

# ------------------------------------------------------------
# 設定
# ------------------------------------------------------------

DISCORD_CRED_DIR_ENV = "DISCORD_CONFIG_DIR"
DISCORD_DEFAULT_CRED_DIR = "~/.config/discord"
DISCORD_CRED_FILE = "webhook.env"          # パイプラインでは webhook_pipeline.env
DISCORD_URL_ENV = "DISCORD_WEBHOOK_URL"
WEBHOOK_PREFIXES = (
    "https://discord.com/api/webhooks/",
    "https://discordapp.com/api/webhooks/",
    "https://canary.discord.com/api/webhooks/",
    "https://ptb.discord.com/api/webhooks/",
)
USER_AGENT = "image-pipeline-discord-webhook (python-urllib)"
MAX_CONTENT = 2000


def now_text():
    """今の日時を「2026-11-21 07:05:12」の形で返す。"""

    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_discord_cred_dir():
    """Webhook URL を置くフォルダのパスを返す"""

    raw = os.environ.get(DISCORD_CRED_DIR_ENV, DISCORD_DEFAULT_CRED_DIR)
    return Path(raw).expanduser()


def load_webhook_url():
    """Webhook URL を返す。環境変数を優先し、無ければ webhook_pipeline.env を読む。"""

    url = os.environ.get(DISCORD_URL_ENV, "").strip()
    if not url:
        cred_path = get_discord_cred_dir() / DISCORD_CRED_FILE
        if not cred_path.exists():
            print("エラー: Webhook URL が見つかりません")
            print(f"→ 環境変数 {DISCORD_URL_ENV} を設定するか、次のファイルに保存してください")
            print(f"　 {cred_path}")
            print("　 中身は DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/... の1行です")
            return None

        for line in cred_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key.strip() == DISCORD_URL_ENV:
                url = value.strip().strip('"').strip("'")

        if not url:
            print(f"エラー: {cred_path} に {DISCORD_URL_ENV} がありません")
            return None

    if not url.startswith(WEBHOOK_PREFIXES):
        print("エラー: Discord のウェブフックURLを入れてください")
        print("　 https://discord.com/api/webhooks/ で始まるものです")
        print("　 ボットトークンやサーバーIDでは通知できません")
        return None

    return url


def post_notification(url, text):
    """Webhook に通知を送り、Discord が返したメッセージ（辞書）を返す"""

    separator = "&" if "?" in url else "?"
    target = f"{url}{separator}wait=true"
    body = json.dumps({"content": text}).encode("utf-8")
    request = urllib.request.Request(
        target,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        raw = response.read().decode("utf-8")
        if not raw:
            return {}
        return json.loads(raw)


def explain_http_error(error):
    """HTTPエラーを日本語にする。URL 自体は表示しない"""

    status = getattr(error, "code", None)
    detail = error.read().decode("utf-8", errors="replace")

    print("失敗しました")

    try:
        message = json.loads(detail).get("message", "")
    except json.JSONDecodeError:
        message = ""

    if status in (401, 404):
        print("→ ウェブフックURLが無効です。チャンネルの設定でURLをコピーし直してください")
        print("　 ウェブフックを削除したあとのURLも、このエラーになります")
    elif status == 429:
        print("→ 短時間に送りすぎです。少し待ってから再実行してください")
    else:
        print(f"→ APIエラー（状態コード: {status}）")
        if message:
            print(f"　 {message[:300]}")


def notify_discord(text):
    """Discord に通知する。失敗しても例外は外に出さない。戻り値は、送れたかどうか。"""

    if not text.strip():
        print("エラー: 通知メッセージが空です")
        return False
    if len(text) > MAX_CONTENT:
        print(f"エラー: メッセージは {MAX_CONTENT} 文字までです")
        return False

    url = load_webhook_url()
    if url is None:
        return False

    try:
        result = post_notification(url, text)
    except urllib.error.HTTPError as error:
        explain_http_error(error)
        return False
    except urllib.error.URLError as error:
        print("失敗しました")
        print(f"→ Discord に接続できません: {error.reason}")
        return False

    print("通知しました")
    print(f"チャンネルID : {result.get('channel_id', '（不明）')}")
    print(f"メッセージID : {result.get('id', '（不明）')}")
    return True


def format_duration(seconds):
    """秒数を「○分○秒」の形にする。"""

    total = max(0, int(round(seconds)))
    minutes, sec = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}時間{minutes}分{sec}秒"
    if minutes:
        return f"{minutes}分{sec}秒"
    return f"{sec}秒"


def download_count_lines(drive_count, ok, skipped, failed):
    """通知に出す「取った枚数」の行を作る。

    途中で止まって続きから取り直すと、今回取った分（ok）と、前回までに取ってあって
    落とし直さなかった分（skipped）に分かれる。そのまま「成功 12／スキップ 1524」と
    出すと分かりにくいので、足した合計（この作品で取れている枚数）を主に出す。
    内訳は、続きから取り直したときだけ添える。
    """

    total = ok + skipped  # 元/ に正しく揃っている枚数（この作品の合計）
    lines = [
        f"Drive件数: {drive_count}",
        f"取った枚数（この作品の合計）: {total}",
    ]
    if skipped:
        lines.append(f"（うち今回 {ok}・前回までに取ってあった分 {skipped}）")
    lines.append(f"失敗: {failed}")
    return lines


def notify_download_done(drive_count, ok, skipped, failed, converted, elapsed, ready,
                         tag="", head=(), tail=()):
    """ダウンロードと JPEG 変換の結果を Discord に通知する。

    tag / head / tail は auto.py 用。題名の後ろ・題名の次・最後に文字を足す。
    """

    lines = [
        ("【image-pipeline】ダウンロード完了" if ready else "【image-pipeline】ダウンロード中断") + tag,
        *head,
        *download_count_lines(drive_count, ok, skipped, failed),
        f"JPEG変換した枚数: {converted}",
        f"所要時間: {format_duration(elapsed)}",
    ]
    if not ready:
        if failed:
            lines.append("失敗があるため、JPEG変換には進んでいません")
        else:
            lines.append("JPEG変換が揃っていません")
    lines.extend(tail)
    return notify_discord("\n".join(lines))
