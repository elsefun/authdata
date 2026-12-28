#!/usr/bin/env bash
# stack.sh —— 大数据栈统一启停（7GB 内存建议分组启动，不要无脑 all）
#   sudo bash stack.sh start core     # HDFS + YARN + JobHistory
#   sudo bash stack.sh start hive     # MySQL + Metastore(9083) + HiveServer2(10000)
#   sudo bash stack.sh start spark    # Spark History(18080) + ThriftServer(10001)
#   sudo bash stack.sh start hbase    # 依赖 core + zk
#   sudo bash stack.sh start kafka    # KRaft 单节点(9092)
#   sudo bash stack.sh start all      # core + zk + hive + spark + kafka
#   sudo bash stack.sh status
#   sudo bash stack.sh stop core|hive|spark|hbase|kafka|zk|all
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/versions.env"

ACTION="${1:-status}"
TARGET="${2:-all}"
RUN_USER="${SUDO_USER:-$USER}"

as_user() {
  if [ "${EUID}" -eq 0 ]; then
    sudo -u "${RUN_USER}" bash -lc "$*"
  else
    bash -lc "$*"
  fi
}
port_up() { ss -ltnH "sport = :$1" 2>/dev/null | grep -q . ; }

wait_port() {
  local name="$1" port="$2" t="${3:-60}" i=0
  while [ "$i" -lt "$t" ]; do
    if port_up "$port"; then echo "  [up] ${name} :${port}"; return 0; fi
    sleep 1; i=$((i+1))
  done
  echo "  [FAIL] ${name} :${port} 在 ${t}s 内未监听，查看 ${LOG_DIR}/*.log" >&2
  return 1
}

# ---------------- core ----------------
start_core() {
  echo "== 启动 HDFS / YARN / JobHistory =="
  as_user "start-dfs.sh" >/dev/null 2>&1
  as_user "start-yarn.sh" >/dev/null 2>&1
  as_user "mapred --daemon start historyserver" >/dev/null 2>&1
  wait_port NameNode 9870 60 && wait_port NameNodeRPC 9000 30
  wait_port ResourceManager 8088 60
  wait_port JobHistory 19888 30
}
stop_core() {
  echo "== 停止 HDFS / YARN / JobHistory =="
  as_user "mapred --daemon stop historyserver" >/dev/null 2>&1
  as_user "stop-yarn.sh" >/dev/null 2>&1
  as_user "stop-dfs.sh" >/dev/null 2>&1
}

# ---------------- zookeeper ----------------
start_zk() {
  echo "== 启动 ZooKeeper =="
  port_up 2181 || as_user "zkServer.sh start" >/dev/null 2>&1
  wait_port ZooKeeper 2181 30
}
stop_zk() { echo "== 停止 ZooKeeper =="; as_user "zkServer.sh stop" >/dev/null 2>&1; }

# ---------------- hive ----------------
start_hive() {
  echo "== 启动 MySQL / Hive Metastore / HiveServer2 =="
  if [ "${EUID}" -eq 0 ]; then service mysql start >/dev/null 2>&1 || true; else sudo -n service mysql start >/dev/null 2>&1 || echo "  [warn] 请用 sudo 运行以启动 MySQL"; fi
  wait_port MySQL 3306 30
  if ! port_up 9083; then
    as_user "nohup setsid hive --service metastore --hiveconf hive.metastore.port=9083 >> ${LOG_DIR}/hive/metastore.log 2>&1 &" >/dev/null 2>&1
  fi
  wait_port HiveMetastore 9083 90
  if ! port_up 10000; then
    as_user "nohup setsid hive --service hiveserver2 >> ${LOG_DIR}/hive/hiveserver2.log 2>&1 &" >/dev/null 2>&1
  fi
  wait_port HiveServer2 10000 120
}
stop_hive() {
  echo "== 停止 HiveServer2 / Metastore =="
  pkill -u "${RUN_USER}" -f 'org.apache.hive.service.server.HiveServer2' 2>/dev/null
  pkill -u "${RUN_USER}" -f 'org.apache.hadoop.hive.metastore.HiveMetaStore' 2>/dev/null
  sleep 2
}

# ---------------- spark ----------------
start_spark() {
  echo "== 启动 Spark History / ThriftServer =="
  port_up 18080 || as_user "${SPARK_HOME}/sbin/start-history-server.sh" >/dev/null 2>&1
  wait_port SparkHistory 18080 60
  if ! port_up 10001; then
    as_user "nohup setsid ${SPARK_HOME}/sbin/start-thriftserver.sh --master 'local[2]' \
      --conf spark.sql.warehouse.dir=hdfs://127.0.0.1:9000/user/hive/warehouse \
      --hiveconf hive.server2.thrift.port=10001 >> ${LOG_DIR}/spark/thriftserver.log 2>&1 &" >/dev/null 2>&1
  fi
  wait_port SparkThrift 10001 120
}
stop_spark() {
  echo "== 停止 Spark Thrift / History =="
  pkill -u "${RUN_USER}" -f 'org.apache.spark.sql.hive.thriftserver.HiveThriftServer2' 2>/dev/null
  as_user "${SPARK_HOME}/sbin/stop-history-server.sh" >/dev/null 2>&1
}

# ---------------- hbase ----------------
start_hbase() {
  echo "== 启动 HBase =="
  port_up 2181 || start_zk
  port_up 9000 || start_core
  port_up 16010 || as_user "${HBASE_HOME}/bin/start-hbase.sh" >/dev/null 2>&1
  wait_port HBaseMaster 16010 90
  wait_port HBaseRS 16030 60
}
stop_hbase() {
  echo "== 停止 HBase =="
  as_user "${HBASE_HOME}/bin/stop-hbase.sh" >/dev/null 2>&1
  sleep 3
  # pid 文件缺失时兜底强停
  pkill -u "${RUN_USER}" -f 'org.apache.hadoop.hbase.master.HMaster' 2>/dev/null
  pkill -u "${RUN_USER}" -f 'org.apache.hadoop.hbase.regionserver.HRegionServer' 2>/dev/null
  sleep 3
}

# ---------------- kafka ----------------
start_kafka() {
  echo "== 启动 Kafka (KRaft) =="
  if ! port_up 9092; then
    as_user "KAFKA_HEAP_OPTS='-Xmx512m -Xms256m' LOG_DIR=${LOG_DIR}/kafka \
      ${KAFKA_HOME}/bin/kafka-server-start.sh -daemon ${KAFKA_HOME}/config/kraft-single.properties" >/dev/null 2>&1
  fi
  wait_port Kafka 9092 90
}
stop_kafka() { echo "== 停止 Kafka =="; as_user "${KAFKA_HOME}/bin/kafka-server-stop.sh" >/dev/null 2>&1; sleep 3; }

# ---------------- status ----------------
status() {
  printf '%-14s %-6s %s\n' "服务" "端口" "状态"
  local rows=(
    "MySQL:3306" "ZooKeeper:2181" "NameNodeUI:9870" "NameNodeRPC:9000" "DataNodeUI:9864"
    "ResourceManager:8088" "JobHistory:19888" "HiveMetastore:9083" "HiveServer2:10000"
    "SparkHistory:18080" "SparkThrift:10001" "HBaseMaster:16010" "HBaseRS:16030" "Kafka:9092"
  )
  local r name port
  for r in "${rows[@]}"; do
    name="${r%%:*}"; port="${r##*:}"
    if port_up "$port"; then printf '%-14s %-6s %s\n' "$name" "$port" "UP"; else printf '%-14s %-6s %s\n' "$name" "$port" "-"; fi
  done
}

case "${ACTION}" in
  start)
    case "${TARGET}" in
      core)  start_core ;;
      zk)    start_zk ;;
      hive)  start_core; start_hive ;;
      spark) start_core; start_spark ;;
      hbase) start_core; start_zk; start_hbase ;;
      kafka) start_kafka ;;
      all)   start_core; start_zk; start_hive; start_spark; start_kafka ;;
      *)     echo "未知目标: ${TARGET}" >&2; exit 1 ;;
    esac
    status ;;
  stop)
    case "${TARGET}" in
      core)  stop_core ;;
      zk)    stop_zk ;;
      hive)  stop_hive ;;
      spark) stop_spark ;;
      hbase) stop_hbase ;;
      kafka) stop_kafka ;;
      all)   stop_kafka; stop_spark; stop_hive; stop_hbase; stop_zk; stop_core ;;
      *)     echo "未知目标: ${TARGET}" >&2; exit 1 ;;
    esac
    ;;
  restart) "$0" stop "${TARGET}"; "$0" start "${TARGET}" ;;
  status)  status ;;
  *) echo "用法: $0 {start|stop|restart|status} [core|zk|hive|spark|hbase|kafka|all]" ;;
esac
