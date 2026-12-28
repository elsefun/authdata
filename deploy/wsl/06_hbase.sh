#!/usr/bin/env bash
# 06_hbase.sh —— HBase 2.6.7 伪分布式（HDFS 存储 + 外部 ZooKeeper）
# 前提: 02_hadoop.sh、03_zookeeper.sh 已执行
# 执行方式: sudo bash 06_hbase.sh
set -euo pipefail
if [ "${EUID}" -ne 0 ]; then echo "请用 sudo 执行" >&2; exit 1; fi
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/versions.env"
OWNER="${SUDO_USER:-$USER}"; OWNER_GROUP="$(id -gn "${OWNER}")"

if [ ! -d "${BIGDATA_HOME}/hbase-${HBASE_VER}" ]; then
  tar -xzf "${TARBALL_DIR}/${HBASE_PKG}" -C "${BIGDATA_HOME}"
fi
ln -sfn "${BIGDATA_HOME}/hbase-${HBASE_VER}" "${HBASE_HOME}"

mkdir -p "${LOG_DIR}/hbase" "${DATA_DIR}/hbase/tmp" "${DATA_DIR}/hbase/pids"

cat > "${HBASE_HOME}/conf/hbase-env.sh" <<EOF
export JAVA_HOME=${JAVA_HOME}
export HBASE_HOME=${HBASE_HOME}
export HBASE_CONF_DIR=${HBASE_HOME}/conf
export HBASE_LOG_DIR=${LOG_DIR}/hbase
export HBASE_PID_DIR=${DATA_DIR}/hbase/pids
export HBASE_HEAPSIZE=384
export HBASE_MANAGES_ZK=false
export HBASE_DISABLE_HADOOP_CLASSPATH_LOOKUP=true
export HBASE_OPTS="-XX:+UseConcMarkSweepGC -XX:+CMSIncrementalMode"
EOF

cat > "${HBASE_HOME}/conf/hbase-site.xml" <<EOF
<?xml version="1.0"?>
<?xml-stylesheet type="text/xsl" href="configuration.xsl"?>
<configuration>
  <property><name>hbase.rootdir</name><value>hdfs://localhost:9000/hbase</value></property>
  <property><name>hbase.cluster.distributed</name><value>true</value></property>
  <property><name>hbase.tmp.dir</name><value>${DATA_DIR}/hbase/tmp</value></property>
  <property><name>hbase.zookeeper.quorum</name><value>localhost</value></property>
  <property><name>hbase.zookeeper.property.clientPort</name><value>2181</value></property>
  <property><name>hbase.zookeeper.property.dataDir</name><value>${DATA_DIR}/zookeeper</value></property>
  <property><name>zookeeper.znode.parent</name><value>/hbase</value></property>
  <property><name>hbase.master.port</name><value>16000</value></property>
  <property><name>hbase.master.info.port</name><value>16010</value></property>
  <property><name>hbase.regionserver.port</name><value>16020</value></property>
  <property><name>hbase.regionserver.info.port</name><value>16030</value></property>
  <property><name>hbase.master.maxclockskew</name><value>180000</value></property>
  <property><name>hbase.regionserver.handler.count</name><value>30</value></property>
  <property><name>hbase.hregion.memstore.flush.size</name><value>134217728</value></property>
  <property><name>hfile.block.cache.size</name><value>0.2</value></property>
</configuration>
EOF

echo "localhost" > "${HBASE_HOME}/conf/regionservers"

chown -R "${OWNER}:${OWNER_GROUP}" "${HBASE_HOME}" "${BIGDATA_HOME}/hbase-${HBASE_VER}" "${LOG_DIR}/hbase" "${DATA_DIR}/hbase"

echo "== 06_hbase.sh 完成（HMaster 16010 / RegionServer 16030，由 stack.sh 启停）=="
