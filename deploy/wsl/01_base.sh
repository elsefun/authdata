#!/usr/bin/env bash
# 01_base.sh —— 基础环境：JDK8 / MySQL / SSH 免密 / 目录 / 环境变量
# 执行方式: sudo bash 01_base.sh
set -euo pipefail

if [ "${EUID}" -ne 0 ]; then
  echo "请用 sudo 执行: sudo bash $0" >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/versions.env"

OWNER="${SUDO_USER:-$USER}"
OWNER_GROUP="$(id -gn "${OWNER}")"
echo "== 安装用户: ${OWNER}:${OWNER_GROUP} =="

# ---------- 1. apt 依赖 ----------
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y --no-install-recommends \
  "${JAVA_PKG}" openssh-server openssh-client net-tools curl wget vim less rsync \
  mysql-server unzip tar procps iproute2 lsof

# ---------- 2. Java ----------
if [ ! -x "${JAVA_HOME}/bin/java" ]; then
  echo "未找到 ${JAVA_HOME}/bin/java" >&2
  ls /usr/lib/jvm/ >&2 || true
  exit 1
fi
"${JAVA_HOME}/bin/java" -version 2>&1 | head -3

# ---------- 3. SSH 免密（Hadoop 启停脚本依赖 localhost ssh） ----------
if ! service ssh status >/dev/null 2>&1; then
  service ssh start >/dev/null 2>&1 || true
fi
OWNER_HOME="$(getent passwd "${OWNER}" | cut -d: -f6)"
sudo -u "${OWNER}" bash -c '
  mkdir -p ~/.ssh && chmod 700 ~/.ssh
  [ -f ~/.ssh/id_rsa ] || ssh-keygen -t rsa -b 2048 -N "" -f ~/.ssh/id_rsa -q
  grep -qf ~/.ssh/id_rsa.pub ~/.ssh/authorized_keys 2>/dev/null || cat ~/.ssh/id_rsa.pub >> ~/.ssh/authorized_keys
  chmod 600 ~/.ssh/authorized_keys
'
echo "== 校验 ssh localhost =="
sudo -u "${OWNER}" ssh -o StrictHostKeyChecking=no -o BatchMode=yes localhost 'echo ssh_ok'

# ---------- 4. 目录结构 ----------
mkdir -p "${BIGDATA_HOME}" "${DATA_DIR}" "${LOG_DIR}"
mkdir -p "${DATA_DIR}/hadoop/tmp" "${DATA_DIR}/hdfs/name" "${DATA_DIR}/hdfs/data" \
         "${DATA_DIR}/yarn/local" "${DATA_DIR}/yarn/log" "${DATA_DIR}/zookeeper" \
         "${DATA_DIR}/kafka-logs" "${DATA_DIR}/hbase" "${DATA_DIR}/spark"
mkdir -p "${TARBALL_DIR}"
chown -R "${OWNER}:${OWNER_GROUP}" "${BIGDATA_HOME}" "${TARBALL_DIR}"
echo "== 目录: ${BIGDATA_HOME} =="
ls -l "${BIGDATA_HOME}"

# ---------- 5. 全局环境变量 ----------
cat > /etc/profile.d/bigdata.sh <<EOF
# ==== AuthData 大数据栈 (WSL) ====
export JAVA_HOME=${JAVA_HOME}
export BIGDATA_HOME=${BIGDATA_HOME}
export HADOOP_HOME=${HADOOP_HOME}
export HADOOP_CONF_DIR=${HADOOP_CONF_DIR}
export HIVE_HOME=${HIVE_HOME}
export SPARK_HOME=${SPARK_HOME}
export HBASE_HOME=${HBASE_HOME}
export ZK_HOME=${ZK_HOME}
export KAFKA_HOME=${KAFKA_HOME}
export FLUME_HOME=${FLUME_HOME}
export PATH=\${JAVA_HOME}/bin:\${HADOOP_HOME}/bin:\${HADOOP_HOME}/sbin:\${HIVE_HOME}/bin:\${SPARK_HOME}/bin:\${HBASE_HOME}/bin:\${ZK_HOME}/bin:\${KAFKA_HOME}/bin:\${FLUME_HOME}/bin:\${PATH}
export HADOOP_CLASSPATH=\${HADOOP_HOME}/lib/*
export HBASE_DISABLE_HADOOP_CLASSPATH_LOOKUP=true
# WSL localhost 转发只代理 IPv4 套接字，Kafka 的 JVM 强制走 IPv4
export KAFKA_OPTS="-Djava.net.preferIPv4Stack=true"
EOF
echo "== 已写入 /etc/profile.d/bigdata.sh =="
cat /etc/profile.d/bigdata.sh

echo "== 01_base.sh 完成 =="
