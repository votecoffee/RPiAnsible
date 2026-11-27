# RPiAnsible

Push a Python application from Windows to a Raspberry Pi, run it as the Pi SSH user, and manage its systemd service. The Windows program is `windows_gui.py`. The Pi program is `pi_agent.py`, invoked on demand by OpenSSH. The user systemd service starts the deployed app at boot after you enable it.

## 1. Prepare the Pi

Use Raspberry Pi OS with systemd. Enable SSH in Raspberry Pi Imager or use a local Pi terminal:

```bash
sudo apt update
sudo apt install openssh-server python3 python3-venv
sudo systemctl enable --now ssh
hostname -I
```

## 2. Set up SSH from Windows

Install Python 3.12 or later with Tkinter, and enable the Windows OpenSSH Client. Open PowerShell in the RPiAnsible folder. Substitute your Pi username and hostname or IPv4 address. On the first connection, verify the host fingerprint before accepting it. The Pi can show its Ed25519 host fingerprint with `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.

```powershell
Set-Location -LiteralPath "$env:USERPROFILE\OneDrive\Documents\~Walden\PycharmProjects\RPiAnsible"
$PiTarget = 'YOUR_PI_USER@raspberrypi.local'
ssh $PiTarget
```

Type `exit` to return to PowerShell. If you do not already have a working SSH key, create and authorize one. Keep your private key on Windows. For a passphrase-protected key, load it into the Windows OpenSSH agent before running the GUI.

```powershell
$RpKey = "$env:USERPROFILE\.ssh\rpiansible_ed25519"
ssh-keygen -t ed25519 -f $RpKey
Get-Content -LiteralPath "$RpKey.pub" | ssh $PiTarget 'umask 077; mkdir -p ~/.ssh; tr -d "\r" >> ~/.ssh/authorized_keys'
ssh -o BatchMode=yes -i $RpKey $PiTarget 'id -un'
```

Use an existing key if the destination key file already exists. If SSH key login already works without `-i`, leave the GUI key field empty.

## 3. Install the Pi program

From the same PowerShell session:

```powershell
ssh $PiTarget 'mkdir -p ~/rpiansible-setup'
scp pi_agent.py install-pi.sh "${PiTarget}:rpiansible-setup/"
ssh -t $PiTarget 'bash ~/rpiansible-setup/install-pi.sh'
ssh $PiTarget 'systemctl --user status sensor-station.service --no-pager'
```

The installer may prompt for sudo to enable systemd user lingering. The service should initially show `inactive` and `disabled`. An inactive status command can return a nonzero code.

## 4. Deploy and verify

Launch with `py -3 windows_gui.py` or run the script using your Python installation. Enter the Pi hostname, SSH user, and optional key. For a smoke test, browse to this project's `demo` directory.

1. Click **Deploy app**. The first deployment stages the app without starting it.
2. Click **Start / restart** and check **Status**. For the demo, **Logs** should show `RPiAnsible demo started`.
3. Select the real application's folder. It must have `main.py` at the top level. Stop the demo before deploying if you want the real app staged for manual testing first.
4. Install the application's Pi dependencies before starting it. Install application-specific Python dependencies into `~/.local/share/rpiansible/venv` as needed.
5. Enable boot startup after verifying the actual application. **Disable at boot** leaves a running service active. **Stop** stops it for the current session.

Deployment of a new release restarts the service if it is active or boot-enabled. A quick startup failure causes the agent to restore the prior release and attempt to restore its prior running state. **Roll back app** selects the previous release. The startup check verifies that systemd reports an active process after three seconds. Use the logs and the app's diagnostics to verify readiness.

The first release containing `config.json` seeds a persistent config file. Releases preserve it. Applications can read its path from `SENSOR_STATION_CONFIG`. Store mutable files outside the release directory. The Windows client packages common source and asset types and excludes hidden paths, links, virtual environments, caches, captures, and build directories. Only deploy trusted project folders.

## Update RPiAnsible remotely

Put the new `pi_agent.py` next to `windows_gui.py` on Windows, then click **Update Pi agent**. The running agent compiles the candidate and checks its protocol before replacing itself atomically. Click **Status** to verify the new agent responds. **Roll back Pi agent** restores the previous version. The Windows GUI runs locally from the files you launch.

If a replacement fails to handle requests, restore the saved agent directly over SSH:

```powershell
ssh $PiTarget 'cd ~/.local/lib/rpiansible && cp pi_agent.previous.py pi_agent.recovery && mv pi_agent.recovery pi_agent.py'
```

The project uses the Pi's existing SSH server and your regular SSH account. The Pi agent requires no extra network listener, cloud account, or password storage.
