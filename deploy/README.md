# 部署到云服务器

从一台空机器到能访问，照着敲。全程约 40 分钟，其中一半是在等下载。

**前提**：一台能 SSH 的 Linux（Ubuntu 22.04 起），有公网 IP；想用域名就先把域名解析指过来。

---

## 一、准备目录和用户

```bash
# 建一个专用用户，别用 root 跑服务
sudo useradd -r -s /bin/bash -m attendance

# 代码放这里，数据放另一个目录（升级代码时数据不受影响）
sudo mkdir -p /opt/attendance /var/lib/attendance
sudo chown attendance:attendance /opt/attendance /var/lib/attendance
```

## 二、把代码传上去

在**本机**（Windows）的项目目录里：

```powershell
scp -r server tools models requirements.txt attendance@<服务器IP>:/opt/attendance/
```

- `models/` 里两个 onnx 一共 37 MB，必须传，识别要用。
- **不要传** `server/attendance.db`（本机的测试数据）和 `tools/faces_db.json`（本机的人脸库），
  服务器上应该从空库开始；要迁移就单独传这两个文件到 `/var/lib/attendance/`。

## 三、装依赖

```bash
ssh attendance@<服务器IP>
cd /opt/attendance
python3 -m venv .venv
.venv/bin/pip install -U pip
.venv/bin/pip install -r requirements.txt
```

`opencv-python` 在无桌面的服务器上需要系统库：

```bash
sudo apt install -y libgl1 libglib2.0-0
```

## 四、先手动跑一次，确认能起来

```bash
cd /opt/attendance
ATT_DB=/var/lib/attendance/attendance.db \
FACE_DB=/var/lib/attendance/faces_db.json \
.venv/bin/python server/app.py
```

应该看到 `Uvicorn running on http://0.0.0.0:8000`。另开一个终端：

```bash
curl -s http://127.0.0.1:8000/api/v1/records | head -c 200
```

返回 `{"code":0,...}` 就对了。**先别急着配 systemd**，手动能跑通再往下走。

## 五、配成开机自启

```bash
sudo cp deploy/attendance.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now attendance
sudo systemctl status attendance        # 应该是 active (running)
sudo journalctl -u attendance -f        # 看日志，Ctrl+C 退出
```

## 六、让它能从外面访问

### 有域名（推荐）

```bash
sudo cp deploy/nginx.conf.example /etc/nginx/sites-available/attendance
sudo ln -s /etc/nginx/sites-available/attendance /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx

# 申请证书，自动改成 HTTPS
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d your-domain.com
```

`certbot` 会顺手把 80 跳 443 配好，证书 90 天自动续。

### 没域名

直接用 `http://<服务器IP>:8000`，记得开端口：

```bash
sudo ufw allow 8000/tcp
```

**明文 HTTP 只适合演示**。正式用一定要上 HTTPS，否则人脸图在网络上是裸露的。

## 七、设备端改地址

固件里把上传地址改成公网地址，重烧：

```powershell
firmware\build.cmd menuconfig      # 识别接口地址 → https://your-domain.com/api/v1/recognize
firmware\build.cmd -p COM3 flash monitor
```

> **HTTPS 已支持（12/04 补上）**：地址写 `https://` 就自动挂根证书包（`esp_crt_bundle`），
> 写 `http://` 就走明文。证书包打进了固件，换服务器不用重烧证书。
> **限制**：自签名证书认不了——那种情况要把根证书手动编进去。
> 另外只在编译期验证过，没有对真实 HTTPS 服务器做过联调。

## 八、备份

考勤数据丢了没法补。每天备份，只保留 30 天：

```bash
sudo cp deploy/backup.sh /usr/local/bin/attendance-backup.sh
sudo chmod +x /usr/local/bin/attendance-backup.sh

# 每天凌晨 3 点跑
echo "0 3 * * * /usr/local/bin/attendance-backup.sh" | sudo crontab -
```

备份文件在 `/var/backups/attendance/`。**定期把备份拉到另一台机器**，别和源数据放在一起——
服务器挂了，同盘的备份也一起没了。

---

## 上机检查清单

跑到这一步，逐条确认：

- [ ] `systemctl status attendance` 是 running
- [ ] `curl http://127.0.0.1:8000/api/v1/records` 返回 JSON
- [ ] 手机用 4G 打开 `http://<公网IP>:8000/admin` 能看到管理台
- [ ] 服务器上 `tools/faces_db.json` 是空的或者已经同步了要用的脸库
- [ ] 备份脚本手动跑一次，确认生成了文件
- [ ] 固件里的地址指向新服务器（https:// 会自动挂证书包）

## 常见问题

**服务起不来看日志**：`sudo journalctl -u attendance -n 50 --no-pager`

**`libGL.so.1: cannot open shared object file`**：`sudo apt install -y libgl1`

**管理台能开但数据是空的**：`ATT_DB` 指错地方，或者数据库权限不对（`chown attendance`）

**设备传不上来**：先在服务器上 `curl` 本机通不通，再看防火墙/安全组（云厂商的安全组是另一层，
和 `ufw` 是两回事，两边都要开）
