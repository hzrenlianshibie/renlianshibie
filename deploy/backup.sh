#!/usr/bin/env bash
# 考勤数据每日备份。
#
# 装法：
#   sudo cp deploy/backup.sh /usr/local/bin/attendance-backup.sh
#   sudo chmod +x /usr/local/bin/attendance-backup.sh
#   echo "0 3 * * * /usr/local/bin/attendance-backup.sh" | sudo crontab -
#
# 只备份两个文件：考勤库和人脸特征库。它们加起来不到 1 MB，但丢了没法补。

set -euo pipefail

DB=${ATT_DB:-/var/lib/attendance/attendance.db}
FACE=${FACE_DB:-/var/lib/attendance/faces_db.json}
DEST=${BACKUP_DIR:-/var/backups/attendance}
KEEP_DAYS=${KEEP_DAYS:-30}

stamp=$(date +%Y%m%d_%H%M%S)
mkdir -p "$DEST"

if [ ! -f "$DB" ]; then
    echo "$(date '+%F %T') 找不到数据库：$DB" >&2
    exit 1
fi

# 用 sqlite3 的 .backup 而不是 cp：服务在写的时候 cp 可能拿到半个文件
if command -v sqlite3 >/dev/null 2>&1; then
    sqlite3 "$DB" ".backup '$DEST/attendance_$stamp.db'"
else
    # 没装 sqlite3 就退回 cp，并提示
    cp "$DB" "$DEST/attendance_$stamp.db"
    echo "warning: 没装 sqlite3，用 cp 复制，服务正在写入时可能不一致" >&2
fi

if [ -f "$FACE" ]; then
    cp "$FACE" "$DEST/faces_$stamp.json"
fi

# 清理过期备份
find "$DEST" -name 'attendance_*.db' -mtime +"$KEEP_DAYS" -delete
find "$DEST" -name 'faces_*.json'   -mtime +"$KEEP_DAYS" -delete

echo "$(date '+%F %T') 备份完成 -> $DEST/attendance_$stamp.db"

# 恢复方法：
#   sudo systemctl stop attendance
#   cp /var/backups/attendance/attendance_YYYYMMDD_HHMMSS.db /var/lib/attendance/attendance.db
#   sudo chown attendance:attendance /var/lib/attendance/attendance.db
#   sudo systemctl start attendance
