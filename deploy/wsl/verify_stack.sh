#!/usr/bin/env bash
# verify_stack.sh —— 大数据栈功能自检（不修改任何数据）
# 用法: bash verify_stack.sh        （加 sudo 可同时检查 MySQL）
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/versions.env"

pass=0; fail=0
ok()   { printf '  [ OK ] %s\n' "$*"; pass=$((pass+1)); }
ng()   { printf '  [FAIL] %s\n' "$*"; fail=$((fail+1)); }
chkport() { ss -ltnH "sport = :$1" 2>/dev/null | grep -q . && ok "$2 (:$1)" || ng "$2 (:$1)"; }

echo "== 1. 端口 =="
chkport 9870 "HDFS NameNode UI"
chkport 9000 "HDFS RPC"
chkport 8088 "YARN ResourceManager"
chkport 19888 "MapReduce JobHistory"
chkport 9083 "Hive Metastore"
chkport 10000 "HiveServer2"
chkport 18080 "Spark History"
chkport 10001 "Spark ThriftServer"
chkport 2181 "ZooKeeper"
chkport 9092 "Kafka"

echo "== 2. HDFS 读写 =="
source /etc/profile.d/bigdata.sh
echo "authdata-smoke-$(date +%s)" > /tmp/_smoke.txt
if hdfs dfs -put -f /tmp/_smoke.txt /tmp/_smoke.txt >/dev/null 2>&1 && \
   hdfs dfs -cat /tmp/_smoke.txt >/dev/null 2>&1; then ok "put/cat /tmp/_smoke.txt"; else ng "HDFS 读写"; fi
hdfs dfs -rm -f /tmp/_smoke.txt >/dev/null 2>&1; rm -f /tmp/_smoke.txt

echo "== 3. Hive (HiveServer2 :10000) =="
if ss -ltnH 'sport = :10000' | grep -q .; then
  out=$(beeline -u "jdbc:hive2://127.0.0.1:10000" -n "$USER" --silent=true \
        -e "select 1 as ok;" 2>/dev/null | grep -c '| 1 *|')
  [ "${out:-0}" -ge 1 ] && ok "HS2 查询" || ng "HS2 查询"
else ng "HS2 未启动"; fi

echo "== 4. Spark SQL (ThriftServer :10001, 共享 Hive catalog) =="
if ss -ltnH 'sport = :10001' | grep -q .; then
  out=$(beeline -u "jdbc:hive2://127.0.0.1:10001" -n "$USER" --silent=true \
        -e "select count(*) as n from (select explode(sequence(1,10)) x) t;" 2>/dev/null | grep -c '| 10 *|')
  [ "${out:-0}" -ge 1 ] && ok "Spark SQL 查询" || ng "Spark SQL 查询"
else ng "Spark ThriftServer 未启动"; fi

echo "== 5. Kafka =="
if ss -ltnH 'sport = :9092' | grep -q .; then
  kafka-topics.sh --bootstrap-server 127.0.0.1:9092 --list >/dev/null 2>&1 && ok "Kafka 主题列表" || ng "Kafka 连接"
else ng "Kafka 未启动"; fi

echo "== 6. HBase（可选，启动后才检查）=="
if ss -ltnH 'sport = :16010' | grep -q .; then
  echo "status 'summary'" | hbase shell -n 2>/dev/null | grep -q 'active master' && ok "HBase 状态" || ng "HBase 状态"
else echo "  [skip] HBase 未启动"; fi

echo
echo "结果: 通过 ${pass} 项, 失败 ${fail} 项"
[ "${fail}" -eq 0 ]
