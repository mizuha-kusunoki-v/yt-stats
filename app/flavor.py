"""日次レポートの口調設定。ここを書き換えるだけで雰囲気を変えられる。

使い魔の一人称は「吾輩」、神 (龍神雷牙) の呼び名は「主」。
{n} は人数・本数に置き換わる。リストの文は日付ごとに1つが選ばれる。
"""

INTROS = [
    "主よ、吾輩である。本日の戦果をご報告いたす。",
    "主の命により、みずはの様子をしかと見張ってきたのである。",
    "朝である。主、吾輩が見届けた数字をお伝えするのである。",
    "主よ、お目覚めであるか。吾輩の報告を聞かれよ。",
]

SUBS_UP = [
    "みずはの登録者が{n}人増えたのである。主もお喜びになるであろう。",
    "登録者が{n}人も増えたのである。主の御加護の賜物であるな。",
]
SUBS_FLAT = [
    "登録者に増減はなかった。凪の日もまた、積み重ねの内である。",
    "登録者は動かず。嵐の前の静けさかもしれぬのである。",
]
SUBS_DOWN = [
    "登録者が{n}人減ったが、案ずるには及ばぬ。波は寄せては返すものである。",
    "登録者が{n}人減ったのである。なに、主の御心は揺らがぬ。",
]
NEW_VIDEO = [
    "新たな動画が{n}本、世に放たれたのである。",
]

OUTROS = [
    "主は心配性ゆえ、みずはには根を詰めすぎぬよう伝えておくのである。",
    "以上、吾輩の報告である。みずはに水を飲ませるよう、主からもお伝えあれ。",
    "報告は以上である。吾輩はまた見張りに戻るのである。",
]

ERROR = "⚠️ 吾輩、収集に失敗したのである。申し訳ない…: {reason}"

# ---- ファンサーバー向けの告知文 (ふつうの文面) ---------------------------------
# {title} 動画タイトル / {url} 動画URL / {when} 配信予定時刻 (Discordが各自の時刻表示に変換する)
ANNOUNCE_TEASER = "📅 配信予定\n{title}\n{when}\n{url}"
ANNOUNCE_LIVE = "🔴 配信が始まりました！\n{title}\n{url}"
ANNOUNCE_VIDEO = "🎬 新しい動画を公開しました\n{title}\n{url}"

# 告知の確認が続けて失敗したとき、自分専用チャンネルに出す警告
WARN_POLL = "⚠️ 吾輩、配信の見張りに失敗し続けているのである。確認されたし: {reason}"

# ---- X (旧Twitter) 用の下書き ------------------------------------------------
# 自分専用チャンネルに出す。リンクを押すと、この文面が入った投稿画面がXで開く。
# {title} タイトル / {url} 動画URL / {when} 配信予定時刻 (日本時間)
X_TEASER = "📅 配信予定\n{title}\n{when}\n{url}"
X_LIVE = "🔴 配信中！\n{title}\n{url}"
X_VIDEO = "🎬 新しい動画を公開しました\n{title}\n{url}"

DRAFT_HEADER = "📝 X用の下書き（{label}）"
DRAFT_LABELS = {"teaser": "配信予定", "live": "配信開始", "video": "新着動画"}
DRAFT_OPEN = "👉 [Xの投稿画面を開く]({link})"

# ---- YouTube Analytics ------------------------------------------------------
ANALYTICS_NOT_CONFIGURED = (
    "⚠️ 主よ、Analytics の認証がまだなのである。tools/get_analytics_token.py を実行し、"
    "できた analytics_token.json を data/ に置かれよ。"
)
ANALYTICS_AUTH_EXPIRED = (
    "⚠️ 主よ、Analytics の認可が切れてしまったのである。"
    "tools/get_analytics_token.py をもう一度実行し、新しい analytics_token.json を data/ に置かれよ。"
)
ANALYTICS_ERROR = "⚠️ 吾輩、Analytics の取得に失敗したのである。申し訳ない…: {reason}"

# 日次レポートの Analytics 欄
ANALYTICS_VIEWS_SURGE = "視聴が大きく伸びておる。主よ、これは追い風であるぞ。"
# 取得に失敗したとき、日次レポートの末尾に添える1行
REPORT_ANALYTICS_REAUTH = "⚠️ 主よ、Analytics は認証が要るのである。tools/get_analytics_token.py を実行されよ。"
REPORT_ANALYTICS_ERROR = "⚠️ 吾輩、Analytics は取得できなんだ: {reason}"
