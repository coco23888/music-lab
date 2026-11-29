#!/usr/bin/env bash
# 服务器上下载实验曲库数据到 data 目录（私有 Release，需要服务器上 `gh auth login` 用你自己的账号；
# 也可以在本地下载后 scp 上去）。不需要原始 MIDI。
#   bash server/get_explib.sh /srv/handpan/data            # 目录库 + 默认「两音+轮廓」谱
#   bash server/get_explib.sh /srv/handpan/data --all      # 再加 原样 / 只留最高音
set -euo pipefail
DATA="${1:?用法: get_explib.sh <data目录> [--all]}"; ALL="${2:-}"
REPO="${REPO:-coco23888/rocom-handpan}"
DB_TAG="${DB_TAG:-explib-2026-11-08c}"      # 服务器目录库
SCORE_TAG="${SCORE_TAG:-explib-2026-11-08b}" # 谱文件 zip（复用，不重传）
DL="$DATA/.download"; mkdir -p "$DL/db" "$DL/scores"
gh release download "$DB_TAG" -R "$REPO" -D "$DL/db" -p 'explib-server.sqlite.gz' -p 'SHA256SUMS.txt' --clobber
gh release download "$SCORE_TAG" -R "$REPO" -D "$DL/scores" -p 'explib-core*.zip' -p 'SHA256SUMS.txt' --clobber
if [ "$ALL" = "--all" ]; then
  gh release download "$SCORE_TAG" -R "$REPO" -D "$DL/scores" -p 'explib-full-*.zip' -p 'explib-melody-*.zip' --clobber
fi
(cd "$DL/db" && sha256sum -c --ignore-missing SHA256SUMS.txt)
(cd "$DL/scores" && sha256sum -c --ignore-missing SHA256SUMS.txt)
gunzip -c "$DL/db/explib-server.sqlite.gz" > "$DATA/explib-server.sqlite.tmp" && mv "$DATA/explib-server.sqlite.tmp" "$DATA/explib-server.sqlite"
for z in "$DL"/scores/explib-*.zip; do unzip -q -o "$z" 'experimental/scores/*' -d "$DATA"; done
chmod -R a-w "$DATA/explib-server.sqlite"
echo "完成：$DATA/explib-server.sqlite 与 $DATA/experimental/scores/ 。可删 $DL 省空间。"
