# PCDrop

A lightweight Windows application that lets you send files, images and links directly from your iPhone to your PC through the iOS Share Sheet.

Simply tap **Share → PCDrop** and your file is automatically transferred to your computer over your local network.

## Features

- **iPhone to PC** - Share any file, photo or link to your PC from the iOS Share Sheet.
- **PC to iPhone** - Drag files onto the PCDrop window, then tap the PCDrop icon on your iPhone to get them.
- **Local network only** - No cloud, no account, nothing to install on the iPhone except the shortcut.
- **Runs in the background** - PCDrop stays in the system tray and notifies you when files arrive.

## iPhone Shortcut

> **Requires iOS 27 or later.** The shortcut stores its configuration with the *Store Content* action, which is only available from iOS 27.

1. On your iPhone, tap: **[Install the PCDrop shortcut](https://www.icloud.com/shortcuts/a21228c05f0045c290237aa9f0dc3ddf)**
2. Tap **Add Shortcut**.
3. Open PCDrop on your PC, click the QR code to reveal it, and scan it with the iPhone camera (only once per PC).

Alternative: [download the `.shortcut` file](https://github.com/Baffreaua/PCDrop/raw/main/PCDrop.shortcut) and open it from the Files app.

### Add PCDrop to your Home Screen

A 1x1 icon on your Home Screen fetches all the files waiting on your PC in one tap.

1. Open the **Shortcuts** app and long-press **PCDrop**.
2. Tap **Share**, then **Add to Home Screen**.
3. Tap **Add**.

## How It Works

1. Launch PCDrop on your Windows PC.
2. Install the **PCDrop** shortcut on your iPhone using the link above.
3. In the PCDrop window, click the QR code to reveal it, then scan it with your iPhone camera and approve the notifications.
4. Open any image, file or link and tap **Share → PCDrop**.
5. Files are transferred to your PC, and links are opened in your browser.

To send files from your PC to your iPhone:

1. Drag files or folders anywhere onto the PCDrop window. They wait in the list (click ✕ to remove one).
2. On your iPhone, tap the **PCDrop** icon on your Home Screen (see above).
3. The waiting files are downloaded: photos and videos to Photos, other files to *On My iPhone → Folder*.

Both devices must be connected to the same local network (Wi-Fi or iPhone hotspot).

## Known Limitations

- **`.txt` files are renamed.** iOS converts plain-text files shared from the Files app into text before the shortcut receives them, so the original name is lost. PCDrop saves them as `PCDrop YYYY-MM-DD HH.MM.SS.txt`. The content is unchanged.
- Some public or school Wi-Fi networks isolate devices from each other. If the transfer fails there, connect your PC to your iPhone's hotspot instead.
- If you click **Regenerate** or reinstall PCDrop on a new PC, scan the QR code again to update the shortcut. PCDrop also tells you to rescan if its port is taken by another app at startup.
- **Windows Firewall.** On first launch, allow PCDrop on **private networks**. If your Wi-Fi is set to *Public* in Windows, transfers are blocked: switch it to *Private* or allow PCDrop on public networks.
- **Transfers are not encrypted.** Files and the pairing token travel over plain HTTP on your local network. On a shared or public Wi-Fi, someone on the same network could intercept them: prefer your home network or your iPhone's hotspot, and click **Regenerate** if in doubt.
- Each file is limited to 4 GB, and PCDrop refuses a file that would leave less than 200 MB free on the destination disk.

## Download

No Python needed: download the latest `PCDrop.exe` from the [Releases page](https://github.com/Baffreaua/PCDrop/releases/latest).

> Windows SmartScreen may warn you because the app is not signed. Click **More info → Run anyway**.

## Installation

### Requirements

- Windows 10 / 11
- Python installed and added to PATH (only to build from source)
- An iPhone running **iOS 27 or later** with Apple's Shortcuts app
- Both devices connected to the same local network

### Build

Clone the repository, open a terminal in the project folder and run:

```powershell
.\install.bat
```

That's it! The script automatically installs all required Python dependencies and builds the executable.

The next runs skip the dependency install and only rebuild, unless `requirements.txt` changed. To force a reinstall: `.\install.bat --deps`.

Your executable will be available at:

```text
./PCDrop.exe
```

No additional commands are required.

## Tech Stack

- Python
- Tkinter
- HTTP server
- iOS Shortcuts
- PyInstaller

## License

© 2026 BAFFREAU AMAURY. All rights reserved. See [LICENSE](LICENSE).
