#!/usr/bin/env bash
# 04_hive.sh —— Hive 3.1.3：MySQL 元数据库 + Hive Metastore(9083) + HiveServer2(10000)
# 前提: 02_hadoop.sh 已执行且 HDFS 已启动
# 执行方式: sudo bash 04_hive.sh
set -euo pipefail
if [ "${EUID}" -ne 0 ]; then echo "请用 sudo 执行" >&2; exit 1; fi
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/versions.env"
OWNER="${SUDO_USER:-$USER}"; OWNER_GROUP="$(id -gn "${OWNER}")"

# Hive Metastore 的 MySQL 账号。密码只从环境变量读取，不写进仓库。
HIVE_DB_USER="${HIVE_DB_USER:-hive}"
if [ -z "${HIVE_DB_PASSWORD:-}" ]; then
  echo "请先设置 HIVE_DB_PASSWORD 环境变量（Hive Metastore 的 MySQL 密码）" >&2
  exit 1
fi
if [[ ! "${HIVE_DB_PASSWORD}" =~ ^[A-Za-z0-9_@.-]+$ ]]; then
  echo "HIVE_DB_PASSWORD 只能包含字母、数字和 _ @ . -" >&2
  exit 1
fi

# ---------- 1. MySQL ----------
service mysql start >/dev/null 2>&1 || true
for i in $(seq 1 30); do mysqladmin ping >/dev/null 2>&1 && break; sleep 1; done
mysqladmin ping >/dev/null 2>&1 || { echo "MySQL 启动失败" >&2; exit 1; }

# 用 Debian 维护账号连接（无需 root 明文密码；若不存在则回退到 root）
MYSQL_ADMIN=(mysql --defaults-file=/etc/mysql/debian.cnf)
if ! "${MYSQL_ADMIN[@]}" -e 'select 1' >/dev/null 2>&1; then
  MYSQL_ADMIN=(mysql -uroot ${MYSQL_ROOT_PASS:+-p"${MYSQL_ROOT_PASS}"})
fi

"${MYSQL_ADMIN[@]}" <<SQL
CREATE DATABASE IF NOT EXISTS metastore CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
CREATE USER IF NOT EXISTS '${HIVE_DB_USER}'@'localhost' IDENTIFIED WITH mysql_native_password BY '${HIVE_DB_PASSWORD}';
CREATE USER IF NOT EXISTS '${HIVE_DB_USER}'@'%' IDENTIFIED WITH mysql_native_password BY '${HIVE_DB_PASSWORD}';
GRANT ALL PRIVILEGES ON metastore.* TO '${HIVE_DB_USER}'@'localhost';
GRANT ALL PRIVILEGES ON metastore.* TO '${HIVE_DB_USER}'@'%';
FLUSH PRIVILEGES;
SQL
echo "== MySQL metastore 库就绪 =="

# ---------- 2. 解包 ----------
if [ ! -d "${BIGDATA_HOME}/apache-hive-${HIVE_VER}-bin" ]; then
  tar -xzf "${TARBALL_DIR}/${HIVE_PKG}" -C "${BIGDATA_HOME}"
fi
ln -sfn "${BIGDATA_HOME}/apache-hive-${HIVE_VER}-bin" "${HIVE_HOME}"

# ---------- 3. 依赖 jar ----------
cp -f "${TARBALL_DIR}/${MYSQL_CONN_PKG}" "${HIVE_HOME}/lib/"
# Hive 自带 guava-19 与 Hadoop 3.3.6 的 guava-27 冲突，统一用 Hadoop 版本
rm -f "${HIVE_HOME}"/lib/guava-19*.jar
GUAVA_SRC=$(ls "${HADOOP_HOME}"/share/hadoop/common/lib/guava-*.jar 2>/dev/null | head -1)
[ -n "${GUAVA_SRC}" ] && cp -f "${GUAVA_SRC}" "${HIVE_HOME}/lib/"
# 日志实现冲突（log4j-slf4j-impl vs slf4j-log4j12）
rm -f "${HIVE_HOME}"/lib/log4j-slf4j-impl-*.jar

# ---------- 4. hive-env.sh ----------
cat > "${HIVE_HOME}/conf/hive-env.sh" <<EOF
export JAVA_HOME=${JAVA_HOME}
export HADOOP_HOME=${HADOOP_HOME}
export HIVE_CONF_DIR=${HIVE_HOME}/conf
export HIVE_LOG_DIR=${LOG_DIR}/hive
export HIVE_AUX_JARS_PATH=${HIVE_HOME}/lib
export HADOOP_HEAPSIZE=512
export HIVE_SERVER2_HEAPSIZE=768
export HADOOP_CLASSPATH=\$(\${HADOOP_HOME}/bin/hadoop classpath)
# 强制 IPv4，否则 Metastore/HiveServer2 绑定 IPv6 通配后 Windows 侧 localhost 不可达
case "\$HADOOP_OPTS" in
  *preferIPv4Stack*) ;;
  *) export HADOOP_OPTS="\$HADOOP_OPTS -Djava.net.preferIPv4Stack=true" ;;
esac
EOF

# ---------- 5. hive-site.xml ----------
mkdir -p "${DATA_DIR}/hive/scratch" "${DATA_DIR}/hive/resources" "${DATA_DIR}/hive/querylog" "${LOG_DIR}/hive"
cat > "${HIVE_HOME}/conf/hive-site.xml" <<EOF
<?xml version="1.0"?>
<?xml-stylesheet type="text/xsl" href="configuration.xsl"?>
<configuration>
  <property><name>javax.jdo.option.ConnectionURL</name><value>jdbc:mysql://localhost:3306/metastore?createDatabaseIfNotExist=true&amp;useSSL=false&amp;allowPublicKeyRetrieval=true&amp;characterEncoding=UTF-8</value></property>
  <property><name>javax.jdo.option.ConnectionDriverName</name><value>com.mysql.cj.jdbc.Driver</value></property>
  <property><name>javax.jdo.option.ConnectionUserName</name><value>${HIVE_DB_USER}</value></property>
  <property><name>javax.jdo.option.ConnectionPassword</name><value>${HIVE_DB_PASSWORD}</value></property>
  <property><name>hive.metastore.warehouse.dir</name><value>/user/hive/warehouse</value></property>
  <property><name>hive.metastore.uris</name><value>thrift://127.0.0.1:9083</value></property>
  <property><name>hive.metastore.schema.verification</name><value>false</value></property>
  <property><name>hive.metastore.event.db.notification.api.auth</name><value>false</value></property>
  <property><name>datanucleus.schema.autoCreateAll</name><value>true</value></property>
  <property><name>hive.server2.thrift.bind.host</name><value>0.0.0.0</value></property>
  <property><name>hive.server2.thrift.port</name><value>10000</value></property>
  <property><name>hive.server2.enable.doAs</name><value>false</value></property>
  <property><name>hive.server2.active.passive.ha.enable</name><value>false</value></property>
  <property><name>hive.exec.scratchdir</name><value>/tmp/hive</value></property>
  <property><name>hive.exec.local.scratchdir</name><value>${DATA_DIR}/hive/scratch</value></property>
  <property><name>hive.downloaded.resources.dir</name><value>${DATA_DIR}/hive/resources</value></property>
  <property><name>hive.querylog.location</name><value>${DATA_DIR}/hive/querylog</value></property>
  <property><name>hive.exec.dynamic.partition</name><value>true</value></property>
  <property><name>hive.exec.dynamic.partition.mode</name><value>nonstrict</value></property>
  <property><name>hive.stats.autogather</name><value>false</value></property>
</configuration>
EOF

chown -R "${OWNER}:${OWNER_GROUP}" "${HIVE_HOME}" "${BIGDATA_HOME}/apache-hive-${HIVE_VER}-bin" "${DATA_DIR}/hive" "${LOG_DIR}/hive"

# ---------- 6. HDFS 目录 ----------
sudo -u "${OWNER}" bash -c "
  source /etc/profile.d/bigdata.sh
  hdfs dfs -mkdir -p /tmp /user/hive/warehouse /user/\${USER}/spark-logs
  hdfs dfs -chmod -R 777 /tmp /user/hive/warehouse
  hdfs dfs -ls /user/hive
"

# ---------- 7. 初始化元数据 schema ----------
sudo -u "${OWNER}" bash -c "
  source /etc/profile.d/bigdata.sh
  schematool -dbType mysql -info 2>/dev/null | grep -q '3.1.0' || schematool -dbType mysql -initSchema
"

echo "== 04_hive.sh 完成：Hive Metastore 9083 / HiveServer2 10000 （由 stack.sh 启停）=="
