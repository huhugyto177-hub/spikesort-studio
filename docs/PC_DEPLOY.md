# Deploying on your own PC + how Muse edits the app there

## Install (one command)
**Windows (PowerShell):**
```powershell
git clone https://github.com/huhugyto177-hub/spikesort-studio.git
cd spikesort-studio
powershell -ExecutionPolicy Bypass -File setup_pc.ps1
```
Or download `setup_pc.ps1` alone and run it — it clones for you.
**Mac/Linux:** `bash setup_pc.sh` (same idea).

Prereqs the script checks for: Git, Python 3.10+ (3.11 recommended). Everything else installs into a
local `.venv` — nothing touches your system Python or your data.

## How editing works — two modes

### Mode 1: GitHub bridge (works today, no extra setup)
Muse edits the code in its workspace → pushes to GitHub → you run `git pull` on your PC → you run the
test → you paste the output/error back. Muse fixes, pushes again. This is how v0.1 → the Plexon fix →
the Vercel fix were already shipped. Downside: you are the hands — every test run is a copy/paste round trip.

### Mode 2: Direct access via Tailscale + SSH (Muse's hands on your PC)
With this, Muse can SSH into your PC, edit files in place, run the app on your actual huge PLX/PL2
files, read the errors itself, and iterate without you copying anything.

Setup on your PC (one time, ~10 min):
1. Install **Tailscale** (tailscale.com/download) and sign in with your usual account.
2. Enable the SSH server:
   - **Windows:** Settings → Apps → Optional features → add **OpenSSH Server** → then in Services set
     "OpenSSH SSH Server" to Automatic and Start it. (Or in admin PowerShell:
     `Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0; Start-Service sshd; Set-Service sshd -StartupType Automatic`)
   - **Mac:** System Settings → General → Sharing → **Remote Login** on.
   - **Linux:** `sudo apt install openssh-server` (or your distro's equivalent).
3. Tell Muse your PC's Tailscale name/IP (Tailscale app shows it, e.g. `my-pc`) and your Windows/Mac
   username on that machine. Do NOT send your password in chat — Muse will use the secure sign-in flow.
4. Muse joins your Tailscale network (you'll get an approval link to click once), connects by SSH
   through Tailscale, and from then on can deploy, edit, and test directly.

Security notes: Tailscale is a private mesh — nothing is exposed to the public internet. SSH only
listens inside that mesh if you leave Windows Firewall's default OpenSSH rule scoped as installed.
You can revoke either side any time (Tailscale admin console → remove the `muse` device; or turn off
the SSH server), which cuts Muse's access instantly.

## Which mode should you pick?
- Just want to test this week with a few files? **Mode 1** — zero setup, start now.
- Want Muse to really work on the app against your huge dataset, iterating on errors? **Mode 2** —
  worth the 10 minutes, and it also unlocks direct work on any future project on that PC.
