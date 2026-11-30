import os
import base64
import requests
from datetime import datetime

# Get the Web App URL from GitHub Secrets
WEB_APP_URL = os.environ.get("WEB_APP_URL")
if not WEB_APP_URL:
    raise ValueError("WEB_APP_URL secret is missing! Add it in GitHub Settings.")

# 1. Download a test image (Wikimedia)
img_url = "https://upload.wikimedia.org/wikipedia/commons/thumb/4/47/PNG_transparency_demonstration_1.png/280px-PNG_transparency_demonstration_1.png"
print(f"Downloading test image from: {img_url}")

# THIS IS THE FIX: Tell Wikimedia who we are so it doesn't block us
headers = {
    'User-Agent': 'YKWHAT-Pipeline/1.0 (https://github.com/yashdachawla-gif/ykwhat-video-pipeline; yashdachawla@gmail.com)'
}

# Notice we are passing headers=headers here now
response = requests.get(img_url, headers=headers)
response.raise_for_status()

# 2. Encode the file to Base64
base64_file = base64.b64encode(response.content).decode('utf-8')

# 3. Prepare the payload for the Apps Script
payload = {
    "filename": "test_asset.png",
    "file": base64_file,
    "mimeType": "image/png",
    "folderName": "TEST_FOLDER_" + datetime.now().strftime("%Y%m%d_%H%M%S"),
    "newsId": "test_123"
}

# 4. Send to Google Apps Script
print("Uploading to Google Drive via Web App...")
post_res = requests.post(WEB_APP_URL, json=payload)
        
print("Response status:", post_res.status_code)
print("Response body:", post_res.text)

if post_res.status_code == 200:
    print("SUCCESS: File uploaded to Drive!")
else:
    print("FAILED to upload.")
