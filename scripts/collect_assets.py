import os
import base64
import requests
from datetime import datetime

# Get the Web App URL from GitHub Secrets
WEB_APP_URL = os.environ.get("WEB_APP_URL")
if not WEB_APP_URL:
    raise ValueError("WEB_APP_URL secret is missing! Add it in GitHub Settings.")

print("Creating a test file in memory...")
file_content = b"This is a test upload from GitHub Actions to prove the Web App works!"
base64_file = base64.b64encode(file_content).decode('utf-8')

payload = {
    "filename": "github_test.txt",
    "file": base64_file,
    "mimeType": "text/plain",
    "folderName": "TEST_FOLDER_" + datetime.now().strftime("%Y%m%d_%H%M%S"),
    "newsId": "test_123"
}

print(f"Sending request to: {WEB_APP_URL}")
post_res = requests.post(WEB_APP_URL, json=payload)
        
print("Response status:", post_res.status_code)
print("Response body:", post_res.text)

if post_res.status_code == 200:
    # THIS IS THE FIX: Actually check if Google said "ok": true
    data = post_res.json()
    if data.get("ok") == True:
        print("SUCCESS: File uploaded to Drive!")
    else:
        print(f"FAILED! Google Apps Script said: {data.get('message')}")
        exit(1) # Force GitHub to show a red X
else:
    print("FAILED to reach Apps Script.")
    exit(1)
