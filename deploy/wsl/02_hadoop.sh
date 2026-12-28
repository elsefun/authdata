#!/usr/bin/env bash
# 02_hadoop.sh —— Hadoop 3.3.6 伪分布式（HDFS + YARN + MapReduce + JobHistory）
# 执行方式: sudo bash 02_hadoop.sh
set -euo pipefail

if [ "${EUID}" -ne 0 ]; then echo "请用 sudo 执行" >&2; exit 1; fi
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/versions.env"
OWNER="${SUDO_USER:-$USER}"; OWNER_GROUP="$(id -gn "${OWNER}")"

# ---------- 1. 解包 ----------
if [ ! -d "${BIGDATA_HOME}/hadoop-${HADOOP_VER}" ]; then
  tar -xzf "${TARBALL_DIR}/${HADOOP_PKG}" -C "${BIGDATA_HOME}"
fi
ln -sfn "${BIGDATA_HOME}/hadoop-${HADOOP_VER}" "${HADOOP_HOME}"

CONF="${HADOOP_CONF_DIR}"
mkdir -p "${CONF}" "${LOG_DIR}/hadoop"

# ---------- 2. hadoop-env.sh ----------
{
  echo "export JAVA_HOME=${JAVA_HOME}"
  echo "export HADOOP_HOME=${HADOOP_HOME}"
  echo "export HADOOP_CONF_DIR=${CONF}"
  echo "export HADOOP_LOG_DIR=${LOG_DIR}/hadoop"
  echo "export HADOOP_PID_DIR=${DATA_DIR}/hadoop/tmp"
  echo "export HADOOP_IDENT_STRING=${OWNER}"
  echo "export HDFS_NAMENODE_USER=${OWNER}"
  echo "export HDFS_DATANODE_USER=${OWNER}"
  echo "export HDFS_SECONDARYNAMENODE_USER=${OWNER}"
  echo "export YARN_RESOURCEMANAGER_USER=${OWNER}"
  echo "export YARN_NODEMANAGER_USER=${OWNER}"
  echo "export YARN_PROXYSERVER_USER=${OWNER}"
  echo "export MAPRED_HISTORYSERVER_USER=${OWNER}"
  # 单机内存紧张（WSL 上限 8G），统一压缩各守护进程堆
  echo "export HDFS_NAMENODE_OPTS=\"-Xmx512m -Xms256m -Djava.net.preferIPv4Stack=true\""
  echo "export HDFS_DATANODE_OPTS=\"-Xmx512m -Xms256m -Djava.net.preferIPv4Stack=true\""
  echo "export HDFS_SECONDARYNAMENODE_OPTS=\"-Xmx256m -Djava.net.preferIPv4Stack=true\""
  echo "export YARN_RESOURCEMANAGER_OPTS=\"-Xmx512m -Xms256m -Djava.net.preferIPv4Stack=true\""
  echo "export YARN_NODEMANAGER_OPTS=\"-Xmx512m -Xms256m -Djava.net.preferIPv4Stack=true\""
  echo "export MAPRED_HISTORYSERVER_OPTS=\"-Xmx256m -Djava.net.preferIPv4Stack=true\""
} > "${CONF}/hadoop-env.sh"

# ---------- 3. core-site.xml ----------
cat > "${CONF}/core-site.xml" <<EOF
<?xml version="1.0"?>
<?xml-stylesheet type="text/xsl" href="configuration.xsl"?>
<configuration>
  <property><name>fs.defaultFS</name><value>hdfs://127.0.0.1:9000</value></property>
  <property><name>hadoop.tmp.dir</name><value>${DATA_DIR}/hadoop/tmp</value></property>
  <property><name>io.file.buffer.size</name><value>131072</value></property>
  <property><name>hadoop.http.staticuser.user</name><value>${OWNER}</value></property>
  <property><name>hadoop.proxyuser.${OWNER}.hosts</name><value>*</value></property>
  <property><name>hadoop.proxyuser.${OWNER}.groups</name><value>*</value></property>
</configuration>
EOF

# ---------- 4. hdfs-site.xml ----------
cat > "${CONF}/hdfs-site.xml" <<EOF
<?xml version="1.0"?>
<?xml-stylesheet type="text/xsl" href="configuration.xsl"?>
<configuration>
  <property><name>dfs.replication</name><value>1</value></property>
  <property><name>dfs.namenode.name.dir</name><value>file://${DATA_DIR}/hdfs/name</value></property>
  <property><name>dfs.datanode.data.dir</name><value>file://${DATA_DIR}/hdfs/data</value></property>
  <property><name>dfs.namenode.http-address</name><value>0.0.0.0:9870</value></property>
  <property><name>dfs.datanode.http.address</name><value>0.0.0.0:9864</value></property>
  <property><name>dfs.namenode.secondary.http-address</name><value>127.0.0.1:9868</value></property>
  <property><name>dfs.namenode.datanode.registration.ip-hostname-check</name><value>false</value></property>
  <property><name>dfs.permissions.enabled</name><value>false</value></property>
  <property><name>dfs.client.use.datanode.hostname</name><value>false</value></property>
  <property><name>dfs.webhdfs.enabled</name><value>true</value></property>
</configuration>
EOF

# ---------- 5. yarn-site.xml ----------
cat > "${CONF}/yarn-site.xml" <<EOF
<?xml version="1.0"?>
<?xml-stylesheet type="text/xsl" href="configuration.xsl"?>
<configuration>
  <property><name>yarn.nodemanager.aux-services</name><value>mapreduce_shuffle</value></property>
  <property><name>yarn.nodemanager.aux-services.mapreduce_shuffle.class</name><value>org.apache.hadoop.mapred.ShuffleHandler</value></property>
  <property><name>yarn.resourcemanager.hostname</name><value>127.0.0.1</value></property>
  <property><name>yarn.resourcemanager.webapp.address</name><value>0.0.0.0:8088</value></property>
  <property><name>yarn.resourcemanager.scheduler.address</name><value>127.0.0.1:8030</value></property>
  <property><name>yarn.nodemanager.local-dirs</name><value>${DATA_DIR}/yarn/local</value></property>
  <property><name>yarn.nodemanager.log-dirs</name><value>${DATA_DIR}/yarn/log</value></property>
  <property><name>yarn.nodemanager.resource.memory-mb</name><value>2560</value></property>
  <property><name>yarn.nodemanager.resource.cpu-vcores</name><value>4</value></property>
  <property><name>yarn.scheduler.maximum-allocation-mb</name><value>2048</value></property>
  <property><name>yarn.scheduler.minimum-allocation-mb</name><value>256</value></property>
  <property><name>yarn.nodemanager.vmem-check-enabled</name><value>false</value></property>
  <property><name>yarn.nodemanager.pmem-check-enabled</name><value>false</value></property>
  <property><name>yarn.log-aggregation-enable</name><value>true</value></property>
  <property><name>yarn.nodemanager.env-whitelist</name><value>JAVA_HOME,HADOOP_COMMON_HOME,HADOOP_HDFS_HOME,HADOOP_CONF_DIR,CLASSPATH_PREPEND_DISTCACHE,HADOOP_YARN_HOME,HADOOP_MAPRED_HOME</value></property>
</configuration>
EOF

# ---------- 6. mapred-site.xml ----------
cat > "${CONF}/mapred-site.xml" <<EOF
<?xml version="1.0"?>
<?xml-stylesheet type="text/xsl" href="configuration.xsl"?>
<configuration>
  <property><name>mapreduce.framework.name</name><value>yarn</value></property>
  <property><name>mapreduce.application.classpath</name><value>\$HADOOP_MAPRED_HOME/share/hadoop/mapreduce/*:\$HADOOP_MAPRED_HOME/share/hadoop/mapreduce/lib/*</value></property>
  <property><name>yarn.app.mapreduce.am.env</name><value>HADOOP_MAPRED_HOME=${HADOOP_HOME}</value></property>
  <property><name>mapreduce.map.env</name><value>HADOOP_MAPRED_HOME=${HADOOP_HOME}</value></property>
  <property><name>mapreduce.reduce.env</name><value>HADOOP_MAPRED_HOME=${HADOOP_HOME}</value></property>
  <property><name>mapreduce.map.memory.mb</name><value>1024</value></property>
  <property><name>mapreduce.reduce.memory.mb</name><value>1024</value></property>
  <property><name>mapreduce.map.java.opts</name><value>-Xmx768m</value></property>
  <property><name>mapreduce.reduce.java.opts</name><value>-Xmx768m</value></property>
  <property><name>mapreduce.jobhistory.address</name><value>0.0.0.0:10020</value></property>
  <property><name>mapreduce.jobhistory.webapp.address</name><value>0.0.0.0:19888</value></property>
</configuration>
EOF

echo "localhost" > "${CONF}/workers"
chown -R "${OWNER}:${OWNER_GROUP}" "${HADOOP_HOME}" "${BIGDATA_HOME}/hadoop-${HADOOP_VER}" 2>/dev/null || true
chown -R "${OWNER}:${OWNER_GROUP}" "${DATA_DIR}" "${LOG_DIR}"

# ---------- 7. 格式化 + 启动 ----------
sudo -u "${OWNER}" bash -c "
  source /etc/profile.d/bigdata.sh
  if [ ! -f '${DATA_DIR}/hdfs/name/current/VERSION' ]; then
    hdfs namenode -format -force -nonInteractive
  else
    echo '[skip] NameNode 已格式化'
  fi
  start-dfs.sh
  start-yarn.sh
  mapred --daemon start historyserver
"

sleep 5
sudo -u "${OWNER}" bash -c "source /etc/profile.d/bigdata.sh; hdfs dfsadmin -report | head -12"

echo "== 02_hadoop.sh 完成 =="
echo "   HDFS UI : http://localhost:9870"
echo "   YARN UI : http://localhost:8088"
echo "   JobHistory: http://localhost:19888"
