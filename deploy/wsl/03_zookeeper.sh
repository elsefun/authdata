#!/usr/bin/env bash
# 03_zookeeper.sh —— ZooKeeper 3.8.8（为 HBase 提供协调服务）
# 执行方式: sudo bash 03_zookeeper.sh
set -euo pipefail
if [ "${EUID}" -ne 0 ]; then echo "请用 sudo 执行" >&2; exit 1; fi
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/versions.env"
OWNER="${SUDO_USER:-$USER}"; OWNER_GROUP="$(id -gn "${OWNER}")"

if [ ! -d "${BIGDATA_HOME}/apache-zookeeper-${ZK_VER}-bin" ]; then
  tar -xzf "${TARBALL_DIR}/${ZK_PKG}" -C "${BIGDATA_HOME}"
fi
ln -sfn "${BIGDATA_HOME}/apache-zookeeper-${ZK_VER}-bin" "${ZK_HOME}"

mkdir -p "${DATA_DIR}/zookeeper" "${LOG_DIR}/zookeeper" "${DATA_DIR}/zookeeper/pids"
cat > "${ZK_HOME}/conf/zoo.cfg" <<EOF
tickTime=2000
initLimit=10
syncLimit=5
dataDir=${DATA_DIR}/zookeeper
clientPort=2181
maxClientCnxns=0
autopurge.snapRetainCount=5
autopurge.purgeInterval=24
admin.enableServer=true
admin.serverPort=8085
4lw.commands.whitelist=*
EOF

cat > "${ZK_HOME}/conf/java.env" <<EOF
export JAVA_HOME=${JAVA_HOME}
export ZOO_LOG_DIR=${LOG_DIR}/zookeeper
export ZOO_LOG4J_PROP="INFO,ROLLINGFILE"
# 强制 IPv4，否则绑定到 IPv6 通配后 Windows 侧 localhost 无法访问
export SERVER_JVMFLAGS="-Djava.net.preferIPv4Stack=true"
export ZK_SERVER_HEAP=384
EOF

chown -R "${OWNER}:${OWNER_GROUP}" "${ZK_HOME}" "${BIGDATA_HOME}/apache-zookeeper-${ZK_VER}-bin" "${DATA_DIR}/zookeeper" "${LOG_DIR}/zookeeper"

sudo -u "${OWNER}" bash -c "
  source /etc/profile.d/bigdata.sh
  zkServer.sh stop >/dev/null 2>&1 || true
  zkServer.sh start
  sleep 3
  zkServer.sh status
"

echo "== 03_zookeeper.sh 完成 (clientPort 2181, admin 8085) =="
