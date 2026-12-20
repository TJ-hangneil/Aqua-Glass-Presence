import os
import sys
import threading
import time
import webbrowser
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
from pypresence import Presence

MIN_ROTATION_INTERVAL = 10


def get_base_dir() -> str:
  if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    return sys._MEIPASS
  return os.path.dirname(os.path.abspath(__file__))


app = Flask(__name__)
CORS(app)

rpc = None
current_client_id = None
connected = False
rpc_lock = threading.Lock()

rotation_lock = threading.Lock()
rotation_running = False
rotation_thread = None
rotation_presets = []
rotation_interval = 15
rotation_current_index = 0


def ensure_connected(client_id: str) -> tuple[bool, str]:
  global rpc, current_client_id, connected

  client_id = (client_id or "").strip()
  if not client_id or not client_id.isdigit():
    return False, "有効な数字の Application ID を入力してください。"

  if connected and current_client_id != client_id:
    try:
      if rpc is not None:
        rpc.close()
    except Exception:
      pass
    rpc = None
    connected = False

  if connected and rpc is not None and current_client_id == client_id:
    return True, ""

  try:
    rpc = Presence(client_id)
    rpc.connect()
    current_client_id = client_id
    connected = True
    print(f"✅ Discordに接続しました (ID: {client_id})")
    return True, ""
  except Exception as e:
    rpc = None
    current_client_id = None
    connected = False
    print(f"⚠️ Discord接続エラー: {e}")
    return False, "Discordデスクトップアプリが起動しているか確認してください。"


def apply_presence_payload(data: dict) -> tuple[bool, str, int]:
  """単発更新・ローテーション更新の両方から呼ばれる共通処理"""
  client_id = data.get("client_id", "")

  with rpc_lock:
    ok, err_msg = ensure_connected(client_id)
    if not ok:
      return False, err_msg, 400

    details = (data.get("details") or "").strip() or None
    state = (data.get("state") or "").strip() or None

    buttons = []
    for btn in data.get("buttons", []):
      label = (btn.get("label") or "").strip()
      url = (btn.get("url") or "").strip()
      if label and (url.startswith("https://") or url.startswith("http://")):
        buttons.append({"label": label, "url": url})

    payload = {
        "details": details,
        "state": state,
        "start": int(time.time()),
    }
    if buttons:
      payload["buttons"] = buttons[:2]

    try:
      rpc.update(**payload)
      return True, "", 200
    except Exception as e:
      return False, f"反映に失敗しました: {e}", 500


def _rotation_worker():
  global rotation_running, rotation_current_index
  idx = 0
  while True:
    with rotation_lock:
      if not rotation_running or not rotation_presets:
        rotation_running = False
        rotation_current_index = None
        break
      preset = rotation_presets[idx % len(rotation_presets)]
      interval = max(MIN_ROTATION_INTERVAL, int(rotation_interval))
      rotation_current_index = idx % len(rotation_presets)

    ok, err_msg, _ = apply_presence_payload(preset)
    if not ok:
      print(f"⚠️ ローテーション更新エラー: {err_msg}")

    idx += 1

    for _ in range(interval):
      with rotation_lock:
        if not rotation_running:
          rotation_current_index = None
          return
      time.sleep(1)


@app.route("/")
def serve_index():
  return send_from_directory(get_base_dir(), "index.html")


@app.route("/update", methods=["POST"])
def update_presence():
  data = request.get_json() or {}
  ok, err_msg, status_code = apply_presence_payload(data)
  if not ok:
    return jsonify({"ok": False, "error": err_msg}), status_code
  return jsonify({"ok": True})


@app.route("/clear", methods=["POST"])
def clear_presence():
  global rpc, connected
  data = request.get_json() or {}
  client_id = data.get("client_id", "")

  with rpc_lock:
    if client_id:
      ok, err_msg = ensure_connected(client_id)
      if not ok:
        return jsonify({"ok": False, "error": err_msg}), 400

    if connected and rpc is not None:
      try:
        rpc.clear()
      except Exception as e:
        return jsonify({"ok": False, "error": f"解除に失敗しました: {e}"}), 500

  return jsonify({"ok": True})


@app.route("/rotation/start", methods=["POST"])
def rotation_start():
  global rotation_running, rotation_thread, rotation_presets, rotation_interval, rotation_current_index

  data = request.get_json() or {}
  presets = data.get("presets") or []
  raw_interval = data.get("interval", 15)

  if not isinstance(presets, list) or len(presets) == 0:
    return (
        jsonify(
            {"ok": False, "error": "ローテーションする項目を1件以上追加してください。"}
        ),
        400,
    )

  try:
    interval = max(MIN_ROTATION_INTERVAL, int(raw_interval))
  except (TypeError, ValueError):
    return (
        jsonify({"ok": False, "error": "切り替え秒数は数値で指定してください。"}),
        400,
    )

  # 開始直前に1件目の有効性をチェック
  first_ok, first_err, first_code = apply_presence_payload(presets[0])
  if not first_ok:
    return jsonify({"ok": False, "error": first_err}), first_code

  with rotation_lock:
    rotation_presets = presets
    rotation_interval = interval
    rotation_current_index = 0
    rotation_running = True
    rotation_thread = threading.Thread(target=_rotation_worker, daemon=True)
    rotation_thread.start()

  return jsonify({
      "ok": True,
      "running": True,
      "interval": interval,
      "count": len(presets),
  })


@app.route("/rotation/stop", methods=["POST"])
def rotation_stop():
  global rotation_running, rotation_current_index
  with rotation_lock:
    rotation_running = False
    rotation_current_index = None
  return jsonify({"ok": True, "running": False})


@app.route("/rotation/status", methods=["GET"])
def rotation_status():
  with rotation_lock:
    current_preset = (
        rotation_presets[rotation_current_index]
        if rotation_running
        and rotation_presets
        and rotation_current_index is not None
        else None
    )
    return jsonify({
        "running": rotation_running,
        "interval": rotation_interval,
        "count": len(rotation_presets),
        "current_index": rotation_current_index if rotation_running else None,
        "current_preset": current_preset,
    })


def open_browser():
  try:
    webbrowser.open("http://127.0.0.1:5000")
  except Exception as e:
    print(f"⚠️ ブラウザ自動起動に失敗しました: {e}")


if __name__ == "__main__":
  print("🚀 Aqua Glass サーバー起動中 (http://127.0.0.1:5000)")
  threading.Timer(1.2, open_browser).start()
  try:
    app.run(host="127.0.0.1", port=5000, debug=False)
  except Exception as e:
    print(f"❌ サーバー起動エラー: {e}")
    input("Enterキーを押すと終了します...")
