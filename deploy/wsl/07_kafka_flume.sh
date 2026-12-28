#!/usr/bin/env bash
# 07_kafka_flume.sh —— Kafka 3.9.1(KRaft, 无 ZK 依赖) + Flume 1.11.0
# 执行方式: sudo bash 07_kafka_flume.sh
set -euo pipefail
if [ "${EUID}" -ne 0 ]; then echo "请用 sudo 执行" >&2; exit 1; fi
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/versions.env"
OWNER="${SUDO_USER:-$USER}"; OWNER_GROUP="$(id -gn "${OWNER}")"

# ---------- Kafka ----------
if [ ! -d "${BIGDATA_HOME}/kafka_${KAFKA_SCALA}-${KAFKA_VER}" ]; then
  tar -xzf "${TARBALL_DIR}/${KAFKA_PKG}" -C "${BIGDATA_HOME}"
fi
ln -sfn "${BIGDATA_HOME}/kafka_${KAFKA_SCALA}-${KAFKA_VER}" "${KAFKA_HOME}"
mkdir -p "${DATA_DIR}/kafka-logs" "${LOG_DIR}/kafka"

cat > "${KAFKA_HOME}/config/kraft-single.properties" <<EOF
process.roles=broker,controller
node.id=1
controller.quorum.voters=1@localhost:9093
listeners=PLAINTEXT://0.0.0.0:9092,CONTROLLER://0.0.0.0:9093
advertised.listeners=PLAINTEXT://localhost:9092
inter.broker.listener.name=PLAINTEXT
controller.listener.names=CONTROLLER
listener.security.protocol.map=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT
log.dirs=${DATA_DIR}/kafka-logs
num.partitions=3
default.replication.factor=1
min.insync.replicas=1
offsets.topic.replication.factor=1
transaction.state.log.replication.factor=1
transaction.state.log.min.isr=1
group.initial.rebalance.delay.ms=0
num.network.threads=3
num.io.threads=8
log.retention.hours=168
auto.create.topics.enable=true
EOF

if [ ! -f "${DATA_DIR}/kafka-logs/meta.properties" ]; then
  CID=$(sudo -u "${OWNER}" "${KAFKA_HOME}/bin/kafka-storage.sh" random-uuid)
  sudo -u "${OWNER}" "${KAFKA_HOME}/bin/kafka-storage.sh" format -t "${CID}" -c "${KAFKA_HOME}/config/kraft-single.properties"
fi

# ---------- Flume ----------
if [ ! -d "${BIGDATA_HOME}/apache-flume-${FLUME_VER}-bin" ]; then
  tar -xzf "${TARBALL_DIR}/${FLUME_PKG}" -C "${BIGDATA_HOME}"
fi
ln -sfn "${BIGDATA_HOME}/apache-flume-${FLUME_VER}-bin" "${FLUME_HOME}"
mkdir -p "${LOG_DIR}/flume"
cat > "${FLUME_HOME}/conf/agent-hdfs.conf" <<EOF
# 示例：本地目录 -> HDFS（把 spoolDir 换成你的落地目录）
a1.sources  = r1
a1.sinks    = k1
a1.channels = c1
a1.sources.r1.type = spooldir
a1.sources.r1.spoolDir = ${DATA_DIR}/flume/spool
a1.sources.r1.fileSuffix = .DONE
a1.sources.r1.deletePolicy = immediate
a1.sinks.k1.type = hdfs
a1.sinks.k1.hdfs.path = hdfs://localhost:9000/flume/%Y%m%d/%H
a1.sinks.k1.hdfs.filePrefix = log-
a1.sinks.k1.hdfs.fileType = DataStream
a1.sinks.k1.hdfs.rollInterval = 60
a1.sinks.k1.hdfs.rollSize = 134217728
a1.sinks.k1.hdfs.rollCount = 0
a1.sinks.k1.hdfs.batchSize = 1000
a1.sinks.k1.hdfs.useLocalTimeStamp = true
a1.channels.c1.type = memory
a1.channels.c1.capacity = 10000
a1.channels.c1.transactionCapacity = 1000
a1.sources.r1.channels = c1
a1.sinks.k1.channel = c1
EOF
mkdir -p "${DATA_DIR}/flume/spool"
cat > "${FLUME_HOME}/conf/flume-env.sh" <<EOF
export JAVA_HOME=${JAVA_HOME}
export HADOOP_HOME=${HADOOP_HOME}
export FLUME_CLASSPATH=\$(ls ${HIVE_HOME}/lib/mysql-connector*.jar 2>/dev/null | head -1)
EOF

chown -R "${OWNER}:${OWNER_GROUP}" "${KAFKA_HOME}" "${BIGDATA_HOME}/kafka_${KAFKA_SCALA}-${KAFKA_VER}" \
  "${DATA_DIR}/kafka-logs" "${LOG_DIR}/kafka" "${FLUME_HOME}" \
  "${BIGDATA_HOME}/apache-flume-${FLUME_VER}-bin" "${LOG_DIR}/flume" "${DATA_DIR}/flume"

echo "== 07_kafka_flume.sh 完成（Kafka 9092 / Flume 按需）=="
