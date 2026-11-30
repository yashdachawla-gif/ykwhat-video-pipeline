import os
import base64
import requests
from datetime import datetime

# Get the Web App URL from GitHub Secrets
WEB_APP_URL = os.environ.get("WEB_APP_URL")
if not WEB_APP_URL:
    raise ValueError("WEB_APP_URL secret is missing! Add it in GitHub Settings.")

print("Creating a test file in memory...")

# 1. Create a text file in memory (No downloads, cannot fail)
file_content = b"This is a test upload from GitHub Actions to prove the Web App works!"
base64_file = base64.b64encode(file_content).decode('utf-8')

# 2. Prepare the payload for the Apps Script
payload = {
    "filename": "github_test.txt",
    "file": base64_file,
    "mimeType": "text/plain",
    "folderName": "TEST_FOLDER_" + datetime.now().strftime("%Y%m%d_%H%M%S"),
    "newsId": "test_123"
}

# 3. Send to Google Apps Script
print(f"Sending request to: {WEB_APP_URL}")
post_res = requests.post(WEB_APP_URL, json=payload)
        
print("Response status:", post_res.status_code)
print("Response body:", post_res.text)

if post_res.status_code == 200:
    print("SUCCESS: File uploaded to Drive!")
else:
    print("FAILED to upload.")
