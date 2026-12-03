# AI Bot Projects Gen Video

Source code for the desktop video-generation workflow. Application code is in `src/`.

## Build and run on macOS

The app and the watermark-removal tool are separate projects. Install Git, Python 3 with Tkinter, Node.js/npm, and Google Chrome first.

### 1. Clone and build the watermark-removal tool

The app calls the external [gemini-watermark-remover](https://github.com/GargantuaX/gemini-watermark-remover) project. Clone it separately and build its local files:

```bash
mkdir -p ~/Developer
cd ~/Developer
git clone https://github.com/GargantuaX/gemini-watermark-remover.git
cd gemini-watermark-remover
npm install --global pnpm@10.11.0
pnpm install
pnpm build
```

Keep this folder on the Mac. The app expects `bin/gwr.mjs` and `dist/video-preview.html` to exist in it; `pnpm build` creates the build output.

### 2. Clone and configure this app

```bash
cd ~/Developer
git clone https://github.com/thanhnguyenduyy/AI_bot_project_gen_video.git AI_Bot_Projects_Gen_Video_Git
cd AI_Bot_Projects_Gen_Video_Git
cp .env.example .env
nano .env
```

Add your own Gemini key to `GEMINI_API_KEY=` in `.env`, save the file, then start the app:

```bash
bash run_mac.sh
```

On first launch, `run_mac.sh` creates `.venv/` and installs the Python packages from `requirements.txt`. Later launches reuse that environment. If you change Python dependencies, refresh them with:

```bash
.venv/bin/python -m pip install -r requirements.txt
```

Never commit `.env` or share your API key. If the app cannot import Tkinter, install a Python 3 distribution that includes Tcl/Tk.

### 3. Connect the watermark tool

In the app, use the watermark-tool folder chooser and select `~/Developer/gemini-watermark-remover`. The folder must contain `bin/gwr.mjs` and `dist/video-preview.html`. The default path in the app is Windows-only; choosing the Mac folder saves the correct local path in `.env`.

### 4. Create a Chrome bot profile

The app creates `bot_profiles/` when it starts. Select `TaiKhoan_1` and click **Mở Chrome**; this creates its profile folder and opens a separate Chrome window. Sign in to Google there, then close the window. To add another account, create `bot_profiles/TaiKhoan_2` and click the app's refresh-profile button.

Chrome profiles and sign-in sessions are local to that computer and are excluded from Git. After cloning on the Mac, sign in again; profiles from the Windows machine are not transferred.

The app was originally developed on Windows. macOS behavior for Tkinter, browser automation, and external video tools still needs to be verified on the target Mac.

## Repository hygiene

Local browser profiles, generated project media, logs, backups, virtual environments, and secrets are excluded by `.gitignore`.