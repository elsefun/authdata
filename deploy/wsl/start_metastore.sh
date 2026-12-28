#!/usr/bin/env bash
# 只拉起 Hive Metastore（Spark SQL 通过 thrift 访问它，不依赖 HiveServer2，省内存）
set -u

if [ -f /etc/profile.d/bigdata.sh ]; then
  # shellcheck disable=SC1091
  source /etc/profile.d/bigdata.sh
fi

HIVE_BIN="${HIVE_HOME:-/opt/bigdata/hive}/bin/hive"
LOG_DIR=/opt/bigdata/logs/hive
LOG_FILE="$LOG_DIR/metastore.log"

if ss -ltn 2>/dev/null | grep -q ':9083'; then
  echo "metastore 已在运行"
  exit 0
fi

mkdir -p "$LOG_DIR"
nohup setsid "$HIVE_BIN" --service metastore > "$LOG_FILE" 2>&1 < /dev/null &

for _ in $(seq 1 90); do
  if ss -ltn 2>/dev/null | grep -q ':9083'; then
    echo "metastore 已启动"
    exit 0
  fi
  sleep 2
done

echo "metastore 启动超时，日志尾巴："
tail -n 15 "$LOG_FILE" 2>/dev/null
exit 1
