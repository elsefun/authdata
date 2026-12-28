#!/usr/bin/env bash
# 00_download.sh —— 下载全部组件安装包（不需要 sudo，可重复执行，支持断点续传）
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/versions.env"

mkdir -p "${TARBALL_DIR}"

fetch() {
  local url="$1" pkg="$2" dest="${TARBALL_DIR}/$2"
  if [ -s "$dest" ]; then
    local expect actual
    expect=$(curl -sSIL -m 30 "$url" 2>/dev/null | awk 'BEGIN{IGNORECASE=1}/^content-length:/{gsub(/\r/,"");print $2}' | tail -1)
    actual=$(stat -c%s "$dest")
    if [ -n "${expect:-}" ] && [ "$expect" = "$actual" ]; then
      echo "[skip] $pkg 已完成 ($(( actual / 1048576 )) MB)"
      return 0
    fi
    echo "[resume] $pkg 已有 $(( actual / 1048576 )) MB，继续下载"
  fi
  echo "[get ] $pkg <- $url"
  curl -fL --retry 5 --retry-delay 3 -C - -o "$dest" "$url"
  echo "[done] $pkg ($(( $(stat -c%s "$dest") / 1048576 )) MB)"
}

fetch "$HADOOP_URL"      "$HADOOP_PKG"
fetch "$HIVE_URL"        "$HIVE_PKG"
fetch "$SPARK_URL"       "$SPARK_PKG"
fetch "$HBASE_URL"       "$HBASE_PKG"
fetch "$ZK_URL"          "$ZK_PKG"
fetch "$KAFKA_URL"       "$KAFKA_PKG"
fetch "$FLUME_URL"       "$FLUME_PKG"
fetch "$MYSQL_CONN_URL"  "$MYSQL_CONN_PKG"

echo "== 下载目录: ${TARBALL_DIR} =="
ls -lh "${TARBALL_DIR}"
