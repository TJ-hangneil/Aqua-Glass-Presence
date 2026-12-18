import os
import sys
import threading
import webbrowser
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from pypresence import Presence


def get_base_dir() -> str:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


app = Flask(__name__)
CORS(app)

rpc = None
current_client_id = None
connected = False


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


@app.route("/")
def serve_index():
    return send_from_directory(get_base_dir(), "index.html")


@app.route("/update", methods=["POST"])
def update_presence():
    data = request.get_json() or {}
    client_id = data.get("client_id", "")

    ok, err_msg = ensure_connected(client_id)
    if not ok:
        return jsonify({"ok": False, "error": err_msg}), 400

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
        "start": int(__import__("time").time()),
    }
    if buttons:
        payload["buttons"] = buttons[:2]

    try:
        rpc.update(**payload)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": f"反映に失敗しました: {e}"}), 500


@app.route("/clear", methods=["POST"])
def clear_presence():
    global rpc, connected
    data = request.get_json() or {}
    client_id = data.get("client_id", "")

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
