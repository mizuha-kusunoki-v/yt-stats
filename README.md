# yt-stats

YouTubeチャンネルの数字を毎日自動で記録して、Discordで見られるようにするツールです。
ミニPC上で Docker Compose で動かします。外からの接続は受けません (ポート公開なし)。

## できること

- 毎朝 6:00 (JST) に、チャンネルと全動画の数字を取得して SQLite に保存し、指定チャンネルにレポートを投稿
- スラッシュコマンド (自分だけに表示)
  - `/stats` 最新の登録者・総再生数・動画数と、前日比 / 7日間の増減、伸びた動画 TOP5
  - `/videos days:7` 再生数が伸びた動画ランキング
  - `/graph metric:登録者数 days:30` 推移グラフ
  - `/collect` 今すぐ収集
  - `/report` 日次レポートの全文を確認 (投稿も収集もしない)

## 配信・動画の告知 (ファンサーバー)

`.env` の `ANNOUNCE_CHANNEL_ID` を設定すると、ファンサーバーの指定チャンネルに自動で告知します。
メンションは付けません (タイトルに @everyone が入っていても鳴りません)。

- **予告**: 公開の予約枠を見つけたら「配信予定」を1回投稿。タイトルや予定時刻を変えると投稿を書き換える
- **開始**: 予約枠が「配信中」になったら1回投稿。「今すぐ開始」の枠も同じ。
  `LIVE_DEBOUNCE_SECONDS` (標準60秒) 配信が続いてから出すので、すぐ止めたテスト配信は告知されない
- **新着動画**: 公開から48時間以内の動画を1回投稿 (古い動画を限定公開から戻しても出ない)
- 初回の起動時は、既存の動画をすべて「通知済み」として取り込むので、過去分が流れることはない
- `/notify` で、オン・オフと状態の確認ができる。オフでも検知は続くので、オンに戻したとき古い告知が一斉に出ることはない
- 必要なbot権限 (告知チャンネル): チャンネルを見る / メッセージを送信 / リンクを埋め込み / メッセージ履歴を読む (予告の書き換えに必要)
- 確認間隔は標準で90秒。YouTube側の反映に遅れがあるため、告知は数分遅れることがある

## X (旧Twitter) への投稿を楽にする

APIは有料 (リンク付きの投稿は1件あたり約0.2ドル) なので使いません。かわりに、告知と同時に
自分専用チャンネルへ **X用の文面と、その文面が入った投稿画面を開くリンク** を出します。
リンクを押して、Xの投稿ボタンを押すだけです (自動投稿ではないので、費用もルール上の心配もなし)。

- `X_DRAFT_EVENTS` で、下書きを作るイベントを選べる (標準は予告・開始・新着動画)
- `X_DRAFT_CHANNEL_ID` を空にすると、日次レポートと同じチャンネルに出る
- 文字数はXの上限 (日本語は1文字=2、URLは23) に収まるよう、長いタイトルは自動で切り詰める
- 予告のリンクの時刻は日本時間で書かれる。文面は `app/flavor.py` で変えられる

## YouTube Analytics (視聴時間・維持率・流入元)

`/analytics [days]` で、直近 days 日 (7〜90、既定28) の視聴回数・総再生時間・平均視聴時間・平均視聴率・登録者の増減・流入元の上位・登録者/未登録の視聴比率を、前の同じ長さの期間と比べて表示します (自分にだけ見える返信)。

### 準備 (1回だけ)

1. Google Cloud で YouTube Analytics API を有効にし、「デスクトップ アプリ」の OAuth クライアントを作って、JSON をダウンロードする (`client_secret_*.json`。秘密情報なのでGitに入れない)。
2. **ブラウザのあるPC**で、`python tools/get_analytics_token.py client_secret_xxxx.json` を実行する (標準ライブラリだけで動く)。ブラウザで、**チャンネル所有者のアカウント**でログインして許可する。
3. できた `analytics_token.json` を、ミニPCの `data/` に置く。`chmod 600 data/analytics_token.json` を推奨。再起動は不要。

トークンが無効になったとき (アクセス許可の取り消し、長期間未使用など) は、`/analytics` が再認証を促します。2.→3. をやり直してください。

※ Analytics の直近1〜3日は集計が確定前で、少なめに出ることがあります。

### 日次レポートの Analytics 欄

`.env` で `ANALYTICS_IN_REPORT=1` にすると (既定は `0`)、毎朝のレポートに、視聴回数・総再生時間・平均視聴率・登録者の増減・流入元の上位3つを足します。期間は `ANALYTICS_REPORT_DAYS` (既定7) 日間で、終了日は今日の `ANALYTICS_LAG_DAYS` (既定3) 日前です。その前の同じ日数と比べます。取得に失敗しても、レポートは投稿され、末尾に理由が1行付きます。投稿先チャンネルを見られる人に、視聴の傾向が見えることに注意してください。

確定日数の実測: 2026-12-12 時点では、2日前までの行がなく、3日前までは行がありました。値が後から増えないかは未確認のため、既定の3日は暫定です。

## 口調について

毎朝の日次レポートだけ、「龍神雷牙の使い魔」の口調 (一人称は吾輩、神は「主」) で投稿します。
数字の部分は `/stats` と同じです。コマンドの返答は普通の表示のままです。
文面は `app/flavor.py` に集めてあるので、書き換えて `docker compose up -d --build` すれば変えられます。
bot の名前は Discord Developer Portal で「雷牙の使い魔」などに設定してください。

## セットアップ

### 1. Discord bot を作る

1. https://discord.com/developers/applications で New Application
2. Bot → Reset Token でトークンをコピー (これが `DISCORD_TOKEN`)
3. OAuth2 → URL Generator で scopes に `bot` と `applications.commands` を選ぶ
   Bot Permissions は View Channels / Send Messages / Attach Files
4. 生成されたURLを開いて、自分専用のサーバーに招待する
5. Discord の設定で開発者モードをオンにし、サーバー・レポート用チャンネル・自分自身を右クリック → IDをコピー

### 2. YouTube APIキー

Google Cloud Console で YouTube Data API v3 を有効にして作った APIキーを使います。
キーの制限は「API の制限 → YouTube Data API v3 のみ」にしておくと安全です。

### 3. ミニPCに置いて起動

手元のPCから転送 (IPは例):

    scp yt-stats.tar.gz kmcolonel@192.168.13.20:~/

ミニPCにSSHして:

    mkdir -p ~/services
    tar xzf ~/yt-stats.tar.gz -C ~/services
    cd ~/services/yt-stats
    mkdir -p data
    cp .env.example .env
    chmod 600 .env
    nano .env

`id -u` の結果が 1000 でない場合は、Dockerfile の `USER 1000:1000` をその値に変えてください。

先に収集だけ試す (Discordなしで動作確認):

    docker compose build
    docker compose run --rm yt-stats python -m app.collect

数字が表示されればYouTube側は成功です。そのあと本番起動:

    docker compose up -d
    docker compose logs -f

Discord で `/stats` が出れば完了です。

## 運用メモ

- データは `data/stats.db` (SQLite) 1ファイルだけです。バックアップはこれをコピーするだけ。
- 更新したいとき: ファイルを差し替えて `docker compose up -d --build`
- 止める: `docker compose down` (データは残ります)
- 登録者数は、1,000人を超えるとYouTubeの仕様で上位3桁に丸められます。
  正確な数字や視聴維持率・流入元などは、次の段階 (YouTube Analytics API) で取得します。
- `.env` と `data/` は他人に渡さない・公開リポジトリに入れないこと。
