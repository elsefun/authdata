#!/usr/bin/env bash
# 05_spark.sh —— Spark 3.5.10（on YARN，共用 Hive 元数据）
# 执行方式: sudo bash 05_spark.sh
set -euo pipefail
if [ "${EUID}" -ne 0 ]; then echo "请用 sudo 执行" >&2; exit 1; fi
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/versions.env"
OWNER="${SUDO_USER:-$USER}"; OWNER_GROUP="$(id -gn "${OWNER}")"

if [ ! -d "${BIGDATA_HOME}/spark-${SPARK_VER}-bin-hadoop3" ]; then
  tar -xzf "${TARBALL_DIR}/${SPARK_PKG}" -C "${BIGDATA_HOME}"
fi
ln -sfn "${BIGDATA_HOME}/spark-${SPARK_VER}-bin-hadoop3" "${SPARK_HOME}"

mkdir -p "${LOG_DIR}/spark"
# 与 Hive 共用一份 hive-site，保证 catalog 一致；但 Spark ThriftServer 用 10001，避免和 HiveServer2 抢 10000
cp -f "${HIVE_HOME}/conf/hive-site.xml" "${SPARK_HOME}/conf/hive-site.xml" 2>/dev/null || true
sed -i 's|<name>hive.server2.thrift.port</name><value>10000</value>|<name>hive.server2.thrift.port</name><value>10001</value>|' "${SPARK_HOME}/conf/hive-site.xml"

cat > "${SPARK_HOME}/conf/spark-env.sh" <<EOF
export JAVA_HOME=${JAVA_HOME}
export HADOOP_HOME=${HADOOP_HOME}
export HADOOP_CONF_DIR=${HADOOP_CONF_DIR}
export SPARK_CONF_DIR=${SPARK_HOME}/conf
export SPARK_LOG_DIR=${LOG_DIR}/spark
export SPARK_PID_DIR=/tmp
export SPARK_LOCAL_IP=127.0.0.1
export SPARK_DAEMON_MEMORY=1g
# 强制 IPv4（HistoryServer 等守护进程）
export SPARK_DAEMON_JAVA_OPTS="-Djava.net.preferIPv4Stack=true"
EOF

cat > "${SPARK_HOME}/conf/spark-defaults.conf" <<EOF
spark.master                        yarn
spark.eventLog.enabled              true
spark.eventLog.dir                  hdfs://127.0.0.1:9000/spark-logs
spark.history.fs.logDirectory       hdfs://127.0.0.1:9000/spark-logs
spark.history.ui.port               18080
spark.sql.catalogImplementation     hive
spark.sql.warehouse.dir             hdfs://127.0.0.1:9000/user/hive/warehouse
spark.hadoop.hive.metastore.uris    thrift://127.0.0.1:9083
spark.driver.memory                 800m
spark.executor.memory               800m
spark.executor.cores                1
spark.dynamicAllocation.enabled     false
spark.sql.shuffle.partitions        8
spark.serializer                    org.apache.spark.serializer.KryoSerializer
spark.sql.adaptive.enabled          true
spark.yarn.submit.waitAppCompletion true
spark.driver.extraJavaOptions        -Djava.net.preferIPv4Stack=true
EOF

chown -R "${OWNER}:${OWNER_GROUP}" "${SPARK_HOME}" "${BIGDATA_HOME}/spark-${SPARK_VER}-bin-hadoop3" "${LOG_DIR}/spark"

sudo -u "${OWNER}" bash -c "
  source /etc/profile.d/bigdata.sh
  hdfs dfs -mkdir -p /spark-logs && hdfs dfs -chmod 777 /spark-logs
  echo '== spark-sql 冒烟测试 (local 模式) =='
  spark-sql --master 'local[2]' -e 'show databases;' 2>/dev/null | tail -5
"
echo "== 05_spark.sh 完成（Spark History 18080 / Thrift 10001 由 stack.sh 启停）=="
