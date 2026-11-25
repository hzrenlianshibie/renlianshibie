# -*- coding: utf-8 -*-
"""看板子摄像头的实时画面。

板子把每一帧发到 /api/v1/recognize，这个脚本在同一个端口上接住、不识别，
只在窗口里显示"板子到底拍到了什么"。用来判断画面好坏、对引脚、调焦距。

用法：
    py -3.13 tools/board_viewer.py                # 监听 8001
    py -3.13 tools/board_viewer.py --port 8000    # 直接替掉服务端（不推荐，会被刷屏）

窗口里：
    q 退出
    s 存一张到 outputs/board_snapshot.jpg

板子的上传地址要指到 http://<本机IP>:<port>/api/v1/recognize
"""
import argparse
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "outputs"

STATE = {
    "jpeg": None,
    "seq": 0,
    "bytes": 0,
    "t": 0.0,
}
LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n)
        start = body.find(b"\xff\xd8\xff")
        end = body.rfind(b"\xff\xd9")
        if 0 <= start < end:
            with LOCK:
                STATE["jpeg"] = body[start:end + 2]
                STATE["seq"] += 1
                STATE["bytes"] = end - start + 2
                STATE["t"] = time.time()
        payload = b'{"code":0,"data":{"name":null,"reason":"viewer","elapsed_ms":0}}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


def serve(port):
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8001)
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=serve, args=(args.port,), daemon=True).start()
    print(f"等待板子上传：http://0.0.0.0:{args.port}/api/v1/recognize", flush=True)

    win = "board camera  (q=quit, s=save)"
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(win, 800, 600)

    last_seq = -1
    fps, last_t = 0.0, time.time()
    shown = None

    while True:
        with LOCK:
            data = STATE["jpeg"]
            seq = STATE["seq"]
            nbytes = STATE["bytes"]
            t = STATE["t"]

        if data is not None and seq != last_seq:
            last_seq = seq
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                now = time.time()
                dt = now - last_t
                last_t = now
                if dt > 0:
                    fps = 0.8 * fps + 0.2 * (1.0 / dt)

                h, w = img.shape[:2]
                canvas = img.copy()
                cv2.rectangle(canvas, (0, 0), (w, 58), (0, 0, 0), -1)
                cv2.putText(canvas, f"{w}x{h}  {nbytes/1024:.0f} KB  #{seq}",
                            (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 1, cv2.LINE_AA)
                cv2.putText(canvas, time.strftime("%H:%M:%S", time.localtime(t)) + f"  {fps:.1f} fps",
                            (8, 48), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1, cv2.LINE_AA)
                shown = canvas

        if shown is not None:
            cv2.imshow(win, shown)

        key = cv2.waitKey(20) & 0xFF
        if key == ord("q"):
            break
        if key == ord("s") and shown is not None:
            p = OUT_DIR / "board_snapshot.jpg"
            cv2.imwrite(str(p), shown)
            print(f"已保存 {p}", flush=True)

        # 只有已经画出过一帧，才去问窗口还在不在。
        # 没画过的时候 getWindowProperty 返回 -1，会立刻把进程退掉，
        # 表现就是"窗口闪一下就没了、一只灰窗、左上角没有数字"。
        if shown is not None:
            try:
                if cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:
                    break
            except cv2.error:
                break

    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
