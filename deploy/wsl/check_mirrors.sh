#!/usr/bin/env bash
# 校验所有组件仓库地址可用性（只发 HEAD 请求，不下载）
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/versions.env"

check() {
  local name="$1" url="$2" code size
  read -r code size < <(curl -sSLI -m 20 -o /dev/null -w '%{http_code} %{size_download}' "$url" 2>/dev/null; echo)
  local len
  len=$(curl -sSLI -m 20 "$url" 2>/dev/null | awk 'BEGIN{IGNORECASE=1}/^content-length:/{gsub(/\r/,"");print $2}' | tail -1)
  if [ "$code" = "200" ]; then
    printf '  OK   %-10s %6s MB  %s\n' "$name" "$(( ${len:-0} / 1048576 ))" "$url"
  else
    printf '  FAIL %-10s code=%s  %s\n' "$name" "$code" "$url"
  fi
}

echo "== 校验下载源 =="
check hadoop  "$HADOOP_URL"
check hive    "$HIVE_URL"
check spark   "$SPARK_URL"
check hbase   "$HBASE_URL"
check zk      "$ZK_URL"
check kafka   "$KAFKA_URL"
check flume   "$FLUME_URL"
