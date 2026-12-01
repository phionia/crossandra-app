# PC上でスマホUIをすぐ確認するためのローカル起動スクリプト (外部パッケージ不要)
import http.server
import os
import socketserver
import webbrowser

PORT = 8080
DOCS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs")
os.chdir(DOCS_DIR)

print(f"Crossandra UI ローカルプレビュー起動: http://localhost:{PORT}")
print("終了するには Ctrl+C を押してください。")
webbrowser.open(f"http://localhost:{PORT}")
with socketserver.TCPServer(("", PORT), http.server.SimpleHTTPRequestHandler) as httpd:
    httpd.serve_forever()
