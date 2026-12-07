# Google Drive API を使って、指定したフォルダの中身をまとめてダウンロードするプログラム
# 課題1（アップロード）と同じ認証の仕組みを使い、スコープだけ読み取り用に変えている
#
# 使い方:
#   python3 drive_download.py <DriveフォルダのID> [保存先フォルダ]
#   例: python3 drive_download.py 1AbC2dEfGhIjKlMnOpQrStUvWxYz downloads
#
#   フォルダのIDは、ブラウザでそのフォルダを開いたときのURLの末尾。
#   https://drive.google.com/drive/folders/【この部分がID】
#   URL全体を貼ると 404 になる。
#
# 必要なライブラリ（課題1と同じ。追加は不要）:
#   pip3 install --user google-api-python-client google-auth-httplib2 google-auth-oauthlib
#
# 事前準備（初回のみ）は 課題1 フォルダの README.md を参照
#   ※ Google Cloud で「Google Drive API」を有効にしておくこと
#   ※ 読めるのは、ブラウザで許可した自分のアカウントのドライブだけ

import hashlib   # md5を計算して、落ちたファイルが壊れていないか確かめる
import io        # ダウンロードしたデータを一時的に受ける箱
import os        # 環境変数の読み取りやファイル権限の変更に使う
import sys       # コマンドラインの引数を受け取る
import warnings  # 警告メッセージの表示を調整する
from pathlib import Path

# Google製ライブラリが Python 3.9 に対して出す警告を隠す
# （※この2行は Google のライブラリを import する「前」に書く必要がある）
warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", message=".*OpenSSL.*")

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload  # Driveから中身を受け取る部品

# ------------------------------------------------------------
# 設定
# ------------------------------------------------------------

CRED_DIR_ENV = "GDRIVE_CONFIG_DIR"
DEFAULT_CRED_DIR = "~/.config/gdrive"

CRED_FILE = "credentials.json"  # 課題1で配置したものをそのまま使う

# トークンは課題1と別ファイル。スコープが違うと同じ token.json は使えない
TOKEN_FILE = "token_drive_read.json"

# drive.readonly は「ドライブを読むだけ」。書き込みも削除もできない
# 課題1の drive.file は「このプログラムが作ったファイルだけ」なので、
# 他のプログラムが入れたファイルは一覧にも出てこない。だから今回は使えない
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]

# Driveでフォルダを表すときの種類名。中身の一覧からフォルダを除くのに使う
MIME_FOLDER = "application/vnd.google-apps.folder"

DEFAULT_SAVE_DIR = "downloads"

BAR = "=" * 45
THIN = "-" * 45


def get_cred_dir():
    """認証情報を置くフォルダのパスを返す（環境変数があればそちらを優先）"""

    raw = os.environ.get(CRED_DIR_ENV, DEFAULT_CRED_DIR)
    return Path(raw).expanduser()


def build_service():
    """OAuth認証を行い、Drive APIを操作するオブジェクトを返す。失敗したら None を返す"""

    cred_dir = get_cred_dir()
    cred_path = cred_dir / CRED_FILE
    token_path = cred_dir / TOKEN_FILE

    creds = None

    if token_path.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        except ValueError:
            print(f"※ {TOKEN_FILE} が読めなかったため、認証をやり直します")
            creds = None

    if creds is None or not creds.valid:
        if creds is not None and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                print("認証情報を自動更新しました")
            except RefreshError:
                print("※ 認証の期限が切れていたため、ブラウザで再認証します")
                creds = None

        if creds is None or not creds.valid:
            if not cred_path.exists():
                print(f"エラー: 認証ファイルが見つかりません（{cred_path}）")
                print("→ 課題1の README.md の手順1〜5を実行して credentials.json を配置してください")
                return None

            print("ブラウザを開いて Google アカウントの許可を求めます...")
            print("（ドライブを読み取るだけの権限です。書き込みも削除もしません）")
            flow = InstalledAppFlow.from_client_secrets_file(str(cred_path), SCOPES)
            creds = flow.run_local_server(port=0)

        cred_dir.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")
        os.chmod(token_path, 0o600)
        print(f"認証情報を保存しました: {token_path}")

    # ここの文字列を変えるだけで別のサービスになる（課題1は "drive" "v3" で同じ）
    return build("drive", "v3", credentials=creds)


def list_files(service, folder_id):
    """Driveフォルダ内のファイルを全件取得して返す（フォルダは別で返す）"""

    files = []
    folders = []
    page_token = None

    while True:
        # q は検索条件。「このフォルダの中で、ゴミ箱に入っていないもの」
        # fields で欲しい項目だけを指定する。md5Checksum は明示しないと返ってこない
        result = service.files().list(
            q=f"'{folder_id}' in parents and trashed = false",
            fields="nextPageToken, files(id, name, size, mimeType, md5Checksum)",
            pageSize=1000,  # 1回で返せるのは最大1000件
            pageToken=page_token,
        ).execute()

        for f in result.get("files", []):
            if f.get("mimeType") == MIME_FOLDER:
                folders.append(f)
            else:
                files.append(f)

        # 次のページがあれば「続きの札」が返ってくる。無ければ None
        page_token = result.get("nextPageToken")
        if page_token is None:
            break

    return files, folders


def download_one(service, file_id, save_path):
    """1ファイルをダウンロードして保存し、そのmd5を返す"""

    # Driveに「このファイルの中身をくれ」と頼む準備
    request = service.files().get_media(fileId=file_id)

    # 受け取ったデータを、いったんメモリの上に貯める箱
    buffer = io.BytesIO()
    downloader = MediaIoBaseDownload(buffer, request)

    # 大きいファイルは分割して届くので、全部届くまで繰り返す
    done = False
    while not done:
        status, done = downloader.next_chunk()

    # 箱の中身（ファイル本体）を取り出す
    data = buffer.getvalue()

    save_path.write_bytes(data)

    # 落ちたデータのmd5を計算して返す
    return hashlib.md5(data).hexdigest()


def file_md5(path):
    """手元のファイルのmd5を返す"""

    return hashlib.md5(path.read_bytes()).hexdigest()


def explain_http_error(error):
    """Drive APIのエラーを日本語にする"""

    status = getattr(error, "status_code", None) or getattr(error.resp, "status", None)

    print("失敗しました")

    if status == 404:
        print("→ フォルダIDが見つかりません")
        print("　 URL全体ではなく、末尾の英数字だけを渡してください")
    elif status == 403:
        print("→ 権限がありません")
        print("　 スコープが drive.readonly になっているか確認してください")
    elif status == 401:
        print("→ 認証が通っていません。トークンを消してやり直してください")
        print(f"　 rm {get_cred_dir() / TOKEN_FILE}")
    else:
        print(f"→ APIエラー（状態コード: {status}）")


def main():
    if len(sys.argv) < 2:
        print("使い方: python3 drive_download.py <DriveフォルダのID> [保存先フォルダ]")
        return

    folder_id = sys.argv[1]
    save_dir = Path(sys.argv[2] if len(sys.argv) > 2 else DEFAULT_SAVE_DIR)

    print(BAR)
    print("Drive フォルダの中身をダウンロードします")
    print(BAR)

    service = build_service()
    if service is None:
        return

    try:
        files, folders = list_files(service, folder_id)
    except HttpError as error:
        explain_http_error(error)
        return

    # 親フォルダのIDを渡すと、中身がフォルダばかりになる
    if folders and not files:
        print(f"エラー: このフォルダの中はフォルダだけです（{len(folders)}個）")
        print("→ 親フォルダを指定しています。目的のフォルダのIDを使ってください")
        for f in folders[:5]:
            print(f"　 {f['name']}  {f['id']}")
        return

    if not files:
        print("エラー: ファイルが1件もありません")
        print("→ フォルダIDが違うか、別のアカウントのフォルダです")
        return

    # files().list() は並び順を保証しない（新しく作られた順で返ってくる）
    # 連番を振る前にファイル名で並べ替えて、元の順番を守る
    files.sort(key=lambda f: f["name"])

    print(f"件数 : {len(files)}")
    if folders:
        print(f"（フォルダ {len(folders)}個は対象外）")
    print(THIN)

    save_dir.mkdir(parents=True, exist_ok=True)

    ok = 0        # 落とした数
    skip = 0      # すでにあって飛ばした数
    ng = []       # 失敗したファイルの記録

    for i, f in enumerate(files, start=1):
        # 連番4桁の名前にする。拡張子は元のまま
        suffix = Path(f["name"]).suffix
        new_name = f"{i:04d}{suffix}"
        save_path = save_dir / new_name
        want_md5 = f.get("md5Checksum")

        # すでに正しく落ちていれば飛ばす（途中で止まっても続きから再開できる）
        # ※ 連番は並べ替えた順の位置で決まるので、Drive側のファイルが
        #   増減していると番号がずれる。その場合は保存先を空にしてやり直す
        if save_path.exists() and want_md5 and file_md5(save_path) == want_md5:
            skip += 1
            print(f"  {i}/{len(files)}  スキップ（既にあり）: {new_name}")
            continue

        try:
            got_md5 = download_one(service, f["id"], save_path)
        except HttpError as error:
            ng.append((f["name"], f"APIエラー: {error}"))
            print(f"  {i}/{len(files)}  失敗: {f['name']}")
            continue
        except Exception as e:
            ng.append((f["name"], f"ダウンロード失敗: {e}"))
            print(f"  {i}/{len(files)}  失敗: {f['name']}")
            continue

        # Driveが教えてくれたmd5と、実際に落ちたmd5を照合する
        if want_md5 and got_md5 != want_md5:
            ng.append((f["name"], "md5不一致"))
            print(f"  {i}/{len(files)}  md5不一致: {f['name']}")
            continue

        ok += 1
        print(f"  {i}/{len(files)}  {f['name']} → {new_name}")

    print(THIN)
    print(f"ダウンロード {ok}件 / スキップ {skip}件 / 失敗 {len(ng)}件")
    if ng:
        print("失敗したファイル:")
        for name, reason in ng:
            print(f"  {name}: {reason}")
        print("→ 同じコマンドをもう一度実行すると、失敗した分だけ落とし直します")
    print(f"保存先: {save_dir.resolve()}")
    print(BAR)


if __name__ == "__main__":
    main()
