# Novice setup guide — Govee LAN Bridge

**Who this is for:** you have never set up a server, never used
Docker, and never typed a command into a terminal before. That is
fine. This guide starts at zero and explains every step, one at a
time, in order. Do not skip ahead: each part builds on the one
before it. Expect the whole thing to take about two hours, most of
it waiting for downloads.

**What you will end up with:** a small always-on computer in your
home (the *host*) running two programs in *containers* — the Govee
LAN Bridge, which controls your Govee lights over your home
network, and Music Assistant, which handles the music. You will
open the bridge in a web browser, see your lights, and start your
first scene.

> **Honest note about this guide.** The Docker build step in Part 5
> has not been run in the environment where this guide was written —
> there is no Docker daemon there, so the install steps below were
> verified by reading the official Docker and Ubuntu documentation
> and cross-checking every command and path against this repository
> (`docker-compose.yml`, `Dockerfile`, `README.md`), not by running
> them. The build itself is the proof: if `docker compose up
> --build` finishes cleanly, the steps worked. If the build fails,
> do not guess — read the error message at the end of the output,
> check the `COPY` list in `Dockerfile` and the packages in
> `requirements.txt`, then re-run the build with
> `docker compose build --no-cache` and read the error again. The
> troubleshooting section at the end covers the common failures.

## Words you will meet

You do not need to memorise these. They are explained here so the
rest of the guide makes sense the first time you read it.

- **Host** — the computer that runs everything. It can be a spare
  desktop or laptop, a small Raspberry Pi, or a virtual machine
  (a computer simulated inside another computer). This guide sets
  up a real computer with Ubuntu Server on it.
- **Server** — a computer that stays on and provides a service to
  other devices, instead of being used directly with a keyboard
  and screen all day. Your host is a server.
- **Terminal** — a window where you type text commands instead of
  clicking buttons. On a Mac it is called Terminal; on Ubuntu it is
  also called Terminal. Every command in this guide is typed into
  a terminal.
- **SSH** — *Secure Shell*. A way to open a terminal on the host
  from another computer over your home network, so you can type
  commands on the host without plugging a keyboard into it.
- **Container** — a sealed box that holds one program and
  everything that program needs to run, and nothing else. The
  bridge runs in one container, Music Assistant in another. If a
  container breaks, you delete it and start a fresh one; your
  settings survive because they live outside the box (see
  *volume* below).
- **Image** — the blueprint a container is built from. Running
  `docker compose up --build` builds the bridge image from the
  `Dockerfile` in this repository, and downloads the Music
  Assistant image ready-made.
- **Docker** — the program that builds images and runs containers.
- **Compose** — a Docker helper that starts several containers
  together from one recipe file, `docker-compose.yml`. One command
  starts the whole stack.
- **Volume** — a folder on the host that is shared into a
  container, so data survives when the container is replaced. Your
  rooms, zones, presets and tokens live in `./data` on the host.
- **USB stick / flash drive** — a small removable drive you plug
  into a computer. You will use one to install Ubuntu.
- **ISO file** — a single file that is an exact copy of an
  installation disc. You download Ubuntu as an ISO and write it
  onto the USB stick.
- **Subnet / VLAN** — a subdivision of your home network. Devices
  on the same subnet can find each other automatically; devices on
  different VLANs usually cannot. Your host and your lights must
  be on the same one (Part 4 explains why and how to check).

## Before you start — what you need

- A computer to be the host: a spare desktop or laptop (anything
  made in the last ten years will do), a Raspberry Pi 4 or 5, or
  an existing Ubuntu Server virtual machine. It needs to stay on
  all the time the lights are in use, and to be connected to your
  home network with a cable if possible — wired ethernet is more
  reliable than Wi-Fi for this.
- A USB stick of 8 GB or more. Everything on it will be erased.
- A second computer (your everyday laptop or desktop) to download
  Ubuntu and write it to the USB stick, and later to open the
  bridge in a browser.
- A keyboard, a screen, and an ethernet cable for the host, just
  for the install. After setup you can unplug the keyboard and
  screen and manage the host over SSH.
- Your Govee lights, plugged in and working in the Govee Home app
  on your phone.
- A Spotify account and/or local music files, if you want music
  sync. Scenes work without any music at all.
- About two hours, and patience with downloads.

---

## Part 1 — Set up the Linux host (Ubuntu Server)

### Step 1.1 — Download Ubuntu Server

1. On your everyday computer, open a browser and go to
   <https://ubuntu.com/download/server>.
2. Download **Ubuntu Server LTS**. LTS means *Long Term Support*:
   the version that gets security updates for years. Do not pick a
   daily build or a non-LTS version.
3. The download is an `.iso` file, roughly 2 GB. Wait for it to
   finish. Do not open it — it is not a program you run, it is a
   disc image you write to the USB stick in the next step.

**If the download fails or the page looks different:** the Ubuntu
website changes its layout from time to time. As long as you
downloaded a file ending in `.iso` from ubuntu.com whose name
contains `server` and `amd64` (or `arm64` if your host is a
Raspberry Pi), you have the right file.

### Step 1.2 — Write Ubuntu to the USB stick

This erases the USB stick completely. Copy anything on it you want
to keep somewhere else first.

The easiest tool is **balenaEtcher** (free, from
<https://etcher.balena.io>). Download and open it, then:

1. Click **Flash from file** and pick the `.iso` you downloaded.
2. Click **Select target** and pick your USB stick. Check the size
   shown matches your stick — picking the wrong drive is the one
   mistake that matters here.
3. Click **Flash!** and wait until it says the flash is complete
   and the stick is validated. This takes a few minutes.
4. Eject the stick safely (on a Mac, drag it to the bin / click
   Eject; on Linux, right-click → Eject).

**If Etcher will not start or cannot see the stick:** try a
different USB port, and try another stick if you have one. Some
very old sticks fail validation; a different stick almost always
fixes it.

### Step 1.3 — Install Ubuntu Server on the host

1. Plug the USB stick into the host. Plug in the keyboard, the
   screen, and the ethernet cable.
2. Switch the host on and immediately start pressing the key that
   opens the boot menu — this is usually **F12**, **F11**, **F10**
   or **Esc**, and the screen normally tells you which key in the
   first seconds ("Press F12 for boot menu"). If you miss it, the
   host boots into whatever was there before; switch it off and
   try again, pressing the key earlier.
3. In the boot menu, pick the USB stick (it is usually listed with
   the stick's brand name, sometimes under a "UEFI:" prefix).
4. The Ubuntu installer starts. Work through it with the keyboard
   (arrow keys to move, Enter to confirm):
   - **Language:** pick yours.
   - **Keyboard layout:** pick yours. The "Identify keyboard"
     option can detect it for you if you are unsure.
   - **Type of install:** choose **Ubuntu Server**.
   - **Network:** leave the defaults — the installer will get an
     address automatically from your router. If it asks, choose the
     wired connection.
   - **Storage:** choose **Use an entire disk** and pick the
     host's main drive. This erases that drive completely — make
     sure you picked the right computer and that nothing on it
     matters. Accept the partitioning it proposes.
   - **Profile:** enter your name, a name for the server (for
     example `govee-bridge`), a username (for example `michael`),
     and a password. **Write the username and password down on
     paper.** You will need them every time you log in, and there
     is no password reset if you forget them.
   - **Install OpenSSH server:** when the installer asks which
     extra software to install, make sure **OpenSSH server** is
     selected (move to it with the arrow keys and press Space to
     tick it). This is what lets you manage the host from your
     other computer later.
   - Leave everything else at its defaults.
5. The installer copies files (a few minutes), then asks you to
   reboot. Remove the USB stick when it tells you to, and press
   Enter.

**If the host boots back into the installer instead of Ubuntu:**
you probably left the USB stick in, or the boot order still points
at it. Switch off, remove the stick, switch on again.

### Step 1.4 — First login and update

You should now see a black screen with a login prompt, something
like:

```
govee-bridge login:
```

1. Type your username and press Enter, then your password and
   press Enter. The password will not show any characters as you
   type — no dots, no stars. That is normal. Press Enter and you
   are in.
2. Run the update. This downloads the latest security fixes, and
   takes a few minutes:

```bash
sudo apt update && sudo apt upgrade -y
```

`sudo` means "run this as the administrator" — the system will
ask for your password the first time. `apt` is Ubuntu's installer
for system software. The `-y` means "yes, go ahead" so it does not
stop and ask you questions.

Expected output: lines of package names scrolling past, ending
with something like `0 upgraded, 0 newly installed` or a summary
of what was installed. If it asks `Do you want to continue?`,
answer `y` (the `-y` above normally prevents this).

3. Reboot, so any updated parts take effect:

```bash
sudo reboot
```

The host will go dark for a minute and come back to the login
prompt. Log in again.

**If `sudo` says your password is wrong:** check Caps Lock, and
check you are typing the password you set during the install, not
your Wi-Fi password. Passwords are case-sensitive.

### Step 1.5 — Find the host's address

You need the host's address on your home network — four numbers
like `192.168.1.100`. (That exact address is an example; yours
will be different.) On the host, type:

```bash
hostname -I
```

Expected output: one or more addresses, for example:

```
192.168.1.100
```

The first one (starting `192.168.`) is the host's address on your
home network. **Write it down.** You will use it constantly from
here on — in this guide it appears as `<host>`, so
`http://<host>:8055` means, for example,
`http://192.168.1.100:8055`.

**If the output is empty or has no `192.168.` address:** the
ethernet cable may not be plugged in properly, or the host may be
on Wi-Fi only. Check the cable, then run the command again.

From now on you can do everything from your everyday computer over
SSH instead of sitting at the host. Open a terminal there and type
(replacing `michael` with your username and the address with yours):

```bash
ssh michael@192.168.1.100
```

The first time, it will ask `Are you sure you want to continue
connecting (yes/no)?` — type `yes`. Then type your password. You
are now typing commands on the host. Everything from here on
assumes you are logged into the host, either over SSH or sitting
at its keyboard — the commands are the same either way.

**If SSH says "Connection refused":** OpenSSH may not have been
installed. Sit at the host and run
`sudo apt install openssh-server -y`, then try again.

---

## Part 2 — Install Docker and Docker Compose

Docker is **not** installed from Ubuntu's own software catalogue
for this project. The Ubuntu catalogue carries old versions; the
steps below install Docker from Docker's own repository, which is
the official way and the way this guide was checked against.

Run each block in order, on the host, one at a time. Wait for each
one to finish before the next.

### Step 2.1 — Install the prerequisites

```bash
sudo apt-get update
sudo apt-get install ca-certificates curl -y
```

`ca-certificates` lets your host trust secure (https) downloads;
`curl` is a tool for downloading files from the internet.

### Step 2.2 — Add Docker's official key and repository

```bash
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
```

This downloads Docker's signing key — proof that the software you
are about to install really comes from Docker — and stores it
where Ubuntu expects it.

```bash
echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu \
  $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
```

That long command adds Docker's repository (its software shelf) to
your host's list of places to get software from. Copy it exactly,
including the backslashes at the ends of lines — each backslash
means "this command continues on the next line". If you would
rather type it as one line, delete the backslashes and the line
breaks and keep everything else identical.

### Step 2.3 — Install Docker

```bash
sudo apt-get update
sudo apt-get install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin -y
```

This installs Docker itself (`docker-ce`), its command-line tool,
and the Compose plugin (`docker-compose-plugin`) — the part that
provides the `docker compose` command used later. The download is
several hundred megabytes; wait for it to finish.

### Step 2.4 — Verify the install

```bash
sudo docker run hello-world
```

Expected output: a message starting `Hello from Docker!` — Docker
downloaded a tiny test image, ran it, and the test program printed
a greeting. That proves Docker works.

```bash
docker --version
docker compose version
```

Expected output: something like

```
Docker version 28.x.x, build xxxxxxx
Docker Compose version v2.x.x
```

The exact numbers will differ — that is fine. What matters is
that both commands print a version instead of an error.

**If `docker run hello-world` fails with a network or timeout
error:** the host may not have internet access. Check the ethernet
cable and run `ping -c 3 8.8.8.8` — if that fails too, the network
is the problem, not Docker.

### Step 2.5 — Let your user run Docker without `sudo`

By default only the administrator can run Docker commands, which
means typing `sudo` before every `docker` command. Add your user
to the `docker` group instead:

```bash
sudo usermod -aG docker $USER
```

`usermod -aG docker` means "add this user to the docker group";
`$USER` is automatically your own username. Then **log out and
log back in** (close the SSH connection and reconnect, or log out
at the host keyboard) — group membership only takes effect on a
fresh login. Then verify:

```bash
docker ps
```

Expected output: a table header (`CONTAINER ID  IMAGE  COMMAND
...`) with no containers listed yet. If it prints that header
without asking for a password, the group change worked.

**If `docker ps` still says "permission denied":** you have not
logged out and back in yet, or you typed the `usermod` command
with the wrong username. Log out fully and reconnect, then try
again.

---

## Part 3 — Get the code

### Step 3.1 — Install git

`git` is the tool that downloads a copy of a project from GitHub
(a website where program code is stored and shared). Install it
on the host:

```bash
sudo apt install git -y
git --version
```

Expected output: `git version 2.x.x`. Any version number is fine.

### Step 3.2 — Clone the repository

Make sure you are in your home directory first, then download the
project:

```bash
cd ~
git clone https://github.com/mtaylor45/govee-lan-bridge.git
cd govee-lan-bridge
```

Expected output from the clone: lines like

```
Cloning into 'govee-lan-bridge'...
remote: Enumerating objects: ...
Receiving objects: 100% ...
Resolving deltas: 100% ...
```

You are now inside the project folder, `~/govee-lan-bridge`.
**Stay in this folder for the rest of the guide** — every command
from here on assumes you are in it. If you ever get lost, type
`cd ~/govee-lan-bridge` and press Enter to come back.

Check you are in the right place:

```bash
ls
```

Expected output — these files and folders, among others:

```
Dockerfile  docker-compose.yml  README.md  bridge.py  content
data  docs  requirements.txt  static  tests
```

**If `ls` shows something else:** you are in the wrong folder.
Type `cd ~/govee-lan-bridge` and try `ls` again.

---

## Part 4 — Configure it

There are four things to set up before the first start: the
Govee lights themselves, the network they sit on, the Music
Assistant connection, and (only if you use it) Plexamp. None of
this needs a code change — it is all settings in one file,
`docker-compose.yml`, plus switches in the Govee app.

### Step 4.1 — Turn on LAN Control on every light

This is the step most people miss, and the bridge finds zero
lights without it.

1. On your phone, open the **Govee Home** app.
2. Tap a light, then the settings gear, then turn on
   **LAN Control**.
3. Repeat for **every** light you want the bridge to control.
   There is no "all lights" switch — it is per light.

LAN Control is what allows the bridge to talk to the light
directly over your home network instead of going through Govee's
servers on the internet. It stays on once set.

### Step 4.2 — The network rule (read this before you start)

**The host must be on the same subnet / VLAN as the lights.** In
plain terms: the host computer and the Govee lights must be on the
same part of your home network, so they can shout to each other
directly.

Why: the bridge finds lights by sending a *multicast* message —
one message addressed to every device at once — to address
`239.255.255.250` on port `4001`, and listening for the lights'
replies. It then controls them with direct messages on UDP port
`4003`. Multicast messages do not cross from one subnet or VLAN
to another; a router between the host and the lights silently
swallows them, and discovery finds nothing. Music Assistant has
the same limitation for finding music players (it uses mDNS/uPnP,
which also stays inside one network segment).

How to check: find your lights' address in your router's client
list or in the Govee app, and compare the first three numbers
with the host's address from Step 1.5. If the host is
`192.168.1.100` and a light is `192.168.1.45`, they share the
`192.168.1.` subnet — good. If the light is `192.168.10.45`
(a different third number, often an IoT VLAN), they are on
different networks — move the host onto the lights' network
(plug it into the same VLAN / switch port) before going further.

**If you cannot move the host:** all is not lost. Discovery will
not work, but control still does — you can add each light by hand
with its IP address in the bridge UI (Lights → Manual IP) once the
bridge is running. That is the fallback, not the plan.

Also note: the two containers use **host networking**
(`network_mode: host` in `docker-compose.yml`). That means the
containers share the host's network directly instead of getting
their own private network — which is exactly what multicast
discovery needs, and why the bridge is on port `8055` of the host
itself and Music Assistant on port `8095`. Do not change
`network_mode`, and do not add port mappings: with host
networking there is nothing to map.

### Step 4.3 — Look at the compose file (do not edit it yet)

```bash
cat docker-compose.yml
```

You will see two services:

- `music-assistant` — image
  `ghcr.io/music-assistant/server:2.10.12`, on host networking,
  its data in `./ma-data`, your music library mounted read-only
  at `/music`.
- `govee-lan-bridge` — built from this folder (`build: .`), on
  host networking, its data in `./data`, with the settings below
  under `environment:`.

The settings that matter:

| Setting | What it is | What you do |
|---|---|---|
| `MA_URL` | The address the bridge uses to talk to Music Assistant: `ws://127.0.0.1:8095/ws` | Nothing — it is already correct. `127.0.0.1` means "this same host", and `8095` is Music Assistant's port. |
| `MA_TOKEN` | A long-lived token (a secret password) that lets the bridge log into Music Assistant | Create it in Step 5.2, after the first start, and paste it in. |
| `PLEX_URL` / `PLEX_TOKEN` | Your Plex server, only if you use Plexamp direct following | Optional — leave commented out unless you use Plexamp (Step 4.5). |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | The old direct-Spotify path | Optional and legacy — leave commented out. Music Assistant handles Spotify login itself now. |
| `TZ` | Timezone for Music Assistant, `America/New_York` | Change it only if you live in a different timezone (for example `Europe/London`). |

The music library line reads
`/mnt/user/music:/music:ro` — that is an example path. The part
before the colon is a folder on the host; `:ro` means read-only,
so the bridge can never change your music files. If your music
lives somewhere else, change the left-hand path to where it
actually lives. If you have no local music files at all (Spotify
only), leave the line alone — it will simply point at an empty
folder.

### Step 4.4 — A note on the scheduler location

Sunset-timed shows are computed from a latitude, longitude and
timezone stored in `data/schedule.json` under `"config"`. The
defaults are Purcellville, VA (`39.13235, -77.70795`,
`America/New_York`). If your house is somewhere else, edit those
three values in `data/schedule.json` after the first start and
restart the bridge. You do not need to do this now — fixed-time
shows and scenes work regardless — but sunset shows will fire at
the wrong time until the values match your house.

### Step 4.5 — Plexamp (optional — skip if you do not use Plex)

Plex works two ways, and the first is preferred: add Plex as a
provider inside Music Assistant (Step 5.2), and it behaves like
any other music source — nothing else to configure.

The second way is Plexamp playing directly, which the bridge
follows through Plex sessions. That path is **off by default**.
Enable it only if you play Plexamp directly: either create
`data/plexamp.json` after the first start:

```json
{"server_url": "http://192.168.1.100:32400",
 "token": "your-plex-token",
 "player_name": "Plexamp",
 "enabled": true}
```

(use your Plex server's real address in place of the
`192.168.1.100` example), or set the `PLEX_URL` / `PLEX_TOKEN`
lines in `docker-compose.yml` (the environment values win over
the file). Check it afterwards with `GET /api/plexamp/status` —
the token is never shown back. If you do not use Plex, skip this
entire step.

---

## Part 5 — Deploy it

### Step 5.1 — Start the stack for the first time

Still in `~/govee-lan-bridge`, run:

```bash
docker compose up --build -d
```

What this does: builds the bridge image from the `Dockerfile`
(this takes a few minutes the first time — it installs Python,
Flask and the audio-analysis libraries), downloads the Music
Assistant image, then starts both containers in the background.
The `-d` means "detached": the command finishes and returns you
to the prompt while the containers keep running.

Expected output: lines like

```
[+] Building ... (several minutes on first run)
[+] Pulling music-assistant ...
[+] Running 3/3
 ✔ Container music-assistant Started
 ✔ Container govee-lan-bridge-govee-lan-bridge-1 Started
```

(The bridge container's exact name may differ slightly — Compose
names it from the project folder. What matters is that both lines
say `Started`.)

**If the build fails:** stop and read the last 20 lines of the
error — the cause is almost always named there (a failed download,
a missing file, or a Python package that would not install). Then:

```bash
docker compose build --no-cache
```

The `--no-cache` forces a completely fresh build instead of
reusing half-finished layers. If it fails again, read the new
error before trying anything else, and check that `Dockerfile`
and `requirements.txt` are the versions from the repository
(`git status` should show no changes to them). Remember the honest
note at the top of this guide: the build has not been run in the
environment where this guide was written, so a build failure here
is the one step that may need a real look at the error rather than
a retry.

Check both containers are actually running:

```bash
docker compose ps
```

Expected output: two rows, both with status `Up`:

```
NAME                              STATUS
music-assistant                   Up ...
govee-lan-bridge-...-1            Up ...
```

And look at the bridge's own log:

```bash
docker compose logs govee-lan-bridge
```

Expected output: something like

```
Scanning LAN for Govee devices...
Found 3 device(s):
  - Porch (H6076) at 192.168.1.45
  ...
Music Assistant: connecting to ws://127.0.0.1:8095/ws
...
Running on http://0.0.0.0:8055
```

The number of devices found depends on your lights and on LAN
Control being on (Step 4.1). If it says `Found 0 device(s)`,
do not panic yet — finish the token step below, then work through
"No lights found" in the troubleshooting section.

### Step 5.2 — Create the Music Assistant token

The first start was deliberately before any token existed: you
need Music Assistant's own web page to create the token the
bridge will use.

1. In a browser on any computer or phone on the same home network,
   open Music Assistant at `http://<host>:8095` — for example
   `http://192.168.1.100:8095`.
2. Add your music providers: **Spotify** (log in inside Music
   Assistant — no Spotify developer app or secret is needed),
   **Filesystem** (point it at `/music`, the read-only mount from
   the compose file), **Plex** if you use it.
3. Create a long-lived token: **Settings → Security → Create
   long-lived token** (the exact wording may vary slightly by
   Music Assistant version). Copy the token it shows you — it is
   a long string of letters and numbers. Treat it like a password:
   never paste it into a chat message, an issue, or a file you
   share.
4. Back on the host, open the compose file in a text editor:

```bash
nano docker-compose.yml
```

`nano` is a simple terminal text editor. Use the arrow keys to
move to the line that reads
`# MA_TOKEN=your-long-lived-token` under the `govee-lan-bridge`
service. Delete the `# ` at the start of the line (that is what
"uncomment" means — a `#` at the start of a line turns it off)
and replace `your-long-lived-token` with the token you copied,
so the line reads:

```yaml
      - MA_TOKEN=paste-your-token-here
```

Keep the two spaces of indentation and the `- ` at the start —
the file is YAML, and indentation matters. Save with **Ctrl+O**,
press Enter to confirm the filename, and quit with **Ctrl+X**.

5. Restart just the bridge so it picks the token up:

```bash
docker compose restart govee-lan-bridge
```

6. Check the bridge can see Music Assistant:

```bash
curl http://192.168.1.100:8055/api/music/status
```

(Use your host's real address.) You should get back a short JSON
answer showing Music Assistant connected. If it says Music
Assistant is not configured, the usual causes are: the token line
is still commented out, the token was pasted with a typo, or the
bridge was not restarted after the edit — check those three in
that order.

### Step 5.3 — Open the bridge and confirm it worked

In a browser on any computer or phone on the same home network,
open:

```
http://<host>:8055/
```

For example `http://192.168.1.100:8055/`. You should see the
bridge web page: your lights as cards, a scene gallery, and the
now-playing bar area. This is the moment everything before it
was for.

For a second, machine-readable check, open this address in the
browser:

```
http://<host>:8055/api/status
```

Expected output: a block of JSON that includes

```json
{"version": "1.0.0", "devices": 3, "scene": {...}, "ma": {...}, ...}
```

- `"version": "1.0.0"` — the bridge is running the release this
  guide was written for.
- `"devices"` — how many lights the bridge has found. It should
  match the number of lights with LAN Control on. Zero here means
  go to "No lights found" below.
- `"ma"` — Music Assistant's connection state. It should show
  connected once the token is in place.

From now on, the stack starts itself after a reboot (both services
have `restart: unless-stopped`), so you do not need to repeat this
part unless you change the code or the compose file. After any
change to `docker-compose.yml`, run `docker compose up -d`
(`--build` only when the bridge code itself changed); after a code
change, run `git pull` then `docker compose up --build -d`. Your
setup survives either way: rooms, zones, presets, sequences,
shows, layout and tokens live in `./data`, a folder on the host,
not inside the containers.

---

## Part 6 — First use

### Step 6.1 — Rescan for devices

In the bridge UI, open the Lights section and click **Rescan**
(or run `curl -X POST http://<host>:8055/api/devices/rescan`).
Discovery is a multicast scan that takes a few seconds. Found
lights appear as cards, each with power, brightness, a colour
picker and a colour-temperature slider (2000–9000 K). Try one:
tap a light's power button and watch the real light respond.

### Step 6.2 — Start a scene

In the scene gallery, tap **Classic Christmas** (or any scene).
The card highlights, the now-playing bar appears at the bottom
with a speed slider (0.2–2.0×), and the lights start moving. Try
the speed slider while it plays, then stop the scene. That loop —
start, watch, stop — is the whole of it. The scene keeps running
on the bridge even if you close the browser tab.

Per-light effects work the same way from a light's card:
**Candle** (a soft warm flicker) and **Fireplace** (ember reds
with bright flares). Starting an effect stops any running scene,
and starting a scene stops all effects — only one thing ever
drives the lights at a time.

### Step 6.3 — Load a Christmas content pack

The repository ships ready-made sequence packs under `content/`:
`christmas/` (4 sequences, 2 presets), `halloween/` (4 sequences,
2 presets) and `july4th/` (4 sequences, 2 presets). Every pack
sequence targets "all" lights, so it loads and plays on any setup
with no edits. The Christmas pack has no flashing patterns at all,
so it needs no strobe opt-in.

Import one sequence from the host, in the project folder. In the
commands below, `192.168.1.100` is an example address — use your
host's real address from Step 1.5 in its place:

```bash
curl -X POST http://192.168.1.100:8055/api/sequences/import \
  -H 'Content-Type: application/json' \
  --data @content/christmas/christmas-classic-carol.json
```

(Use your host's real address, and run it from
`~/govee-lan-bridge` so the `@content/...` path resolves.) A
successful import answers with the sequence and a fresh id. Repeat
for the other three files in `content/christmas/` if you want the
whole pack:

- `christmas-snowfall-night.json` — gentle snowfall, then warm
  breathing gold
- `christmas-candy-cane-chase.json` — peppermint chase, then a
  meteor sweep
- `christmas-golden-noel.json` — breathing gold, then twinkle gold

Or import from a public URL instead (a gist, or a raw file from
the repository), with no file needed on the host:

```bash
curl -X POST http://192.168.1.100:8055/api/sequences/import-url \
  -H 'Content-Type: application/json' \
  -d '{"url": "https://raw.githubusercontent.com/mtaylor45/govee-lan-bridge/main/content/christmas/christmas-classic-carol.json"}'
```

The bridge validates the document before storing it, and stores
it under a fresh id — the `id` inside the file is only a stable
reference and is not kept.

Presets from the pack (`content/christmas/presets.json`) are
imported one object at a time. The playlist fields are blank on
purpose — pick your own playlist in the UI after importing; the
scene, pattern and parameters are the part that ships:

```bash
python3 -c "import json; print(json.dumps(json.load(open('content/christmas/presets.json'))['presets'][0]))" \
  | curl -X POST http://192.168.1.100:8055/api/presets \
      -H 'Content-Type: application/json' --data @-
```

Then, in the UI, go to Sequences, find the imported sequence,
and press play. Or build a show from it: Shows → New show, add
the sequence, turn looping on, and schedule it (see
`docs/site/first-show.html`, served at
`http://<host>:8055/docs/first-show.html`, for a full first-show
evening, step by step).

### Step 6.4 — Make a zone and a preset (optional, five minutes)

- **Zone:** Add a zone (for example `Front Yard`), add the lights
  that face the street, and start a scene on the zone only. The
  rest of the house stays as it was — that is the point.
- **Preset:** Presets → Add a preset, pick a playlist, a player, a
  scene and a pattern, add a tag (for example `christmas`), and
  save. Tapping the preset card starts the playlist on its Music
  Assistant player and the light show together. Presets need Music
  Assistant connected (Step 5.2) — if a preset does nothing, check
  `/api/music/status` first.

### Step 6.5 — Put the bridge on your phone's home screen

On an iPhone, open the bridge URL in Safari → Share → Add to Home
Screen. It launches fullscreen with the bridge icon, and scenes
keep running on the bridge regardless of the phone. (Offline
caching needs HTTPS, so over plain `http://<host>:8055` the icon
and fullscreen launch work but offline caching does not.)

---

## Part 7 — Troubleshooting

When something goes wrong, start here, in this order:

1. **Read the logs.** Most answers are in the last few lines:

```bash
docker compose logs govee-lan-bridge        # last lines
docker compose logs -f govee-lan-bridge     # follow live (Ctrl+C to stop)
docker compose logs music-assistant         # the other container
```

2. **Check the status pages** in any browser:
   `http://<host>:8055/api/status` (bridge + engines),
   `http://<host>:8055/api/music/status` (Music Assistant
   connection, now-playing, beat clock),
   `http://<host>:8055/api/music-sync/status` (music-sync state,
   beat lock, flash rate).

### No lights found after rescan

- Enable **LAN Control** on each light in the Govee Home app
  (device → settings gear → LAN Control → on), then hit Rescan.
  This is the cause almost every time — the bridge previously
  found zero devices until this was enabled per light.
- Check the lights are powered on and reachable in the Govee app
  itself. If the app cannot see a light, the bridge cannot either.

### Discovery finds nothing, but the lights are on

- The host is probably on a different subnet / VLAN from the
  lights (Part 4, Step 4.2). Multicast discovery does not cross
  VLAN boundaries. Check with `hostname -I` on the host and
  compare the first three numbers with a light's address. Move
  the host onto the lights' network if you can.
- If you cannot move the host, add lights manually by IP: Lights
  → Manual IP in the UI, or
  `curl -X POST http://<host>:8055/api/devices/add -H 'Content-Type: application/json' -d '{"ip": "192.168.1.45", "name": "Porch"}'`
  (use the light's real address). Control still works; only
  discovery is lost.

### Port already in use

If `docker compose up` fails with an error about port `8055` or
`8095` already being allocated, something else on the host is
already listening on that port. Find it:

```bash
sudo ss -tlnp | grep -E '8055|8095'
```

The output names the program holding the port. Stop that program
(or, if it is an old copy of this stack, `docker compose down`
first and then `docker compose up -d`). Do not change the ports in
the compose file to dodge this — with host networking the ports
are the host's ports, and moving them just hides the conflict.

### Container won't start

- Run `docker compose ps`: a container that keeps restarting
  shows `Restarting` instead of `Up`.
- Run `docker compose logs govee-lan-bridge` and read the last
  lines — the cause is usually named there in under a minute.
  A Python error naming a missing module means the image was
  built from an incomplete copy of the code: check that
  `Dockerfile` lists every `.py` file (there is a test for this,
  `tests/test_dockerfile_copy.py`), then rebuild cleanly:
  `docker compose build --no-cache` followed by
  `docker compose up -d`.
- A container that exits immediately with no log output may have
  a bad `docker-compose.yml` — a YAML indentation slip from
  editing the token line, for example. Run
  `docker compose config` to check the file parses; it prints the
  full configuration, or an error naming the bad line.
- As a last resort, restart the stack — your setup lives in
  `./data`, so a restart never wipes it:

```bash
docker compose restart
```

or a full stop and start:

```bash
docker compose down && docker compose up -d
```

### Lights not responding

- A light that was found but does not react: check it is still
  powered and still on the same network, then rescan. A light
  that changed IP address (its router lease expired) reappears
  under its new address after a rescan.
- If one light responds and another does not, the silent one most
  often lost its LAN Control setting (a firmware update can reset
  it) — re-enable it in the Govee app.
- If nothing responds after an upgrade, hard-refresh the browser
  page (the service worker caches the app shell) and check
  `GET /api/status` — if the `version` there disagrees with the
  footer, you are looking at a cached page.

### Music Assistant not connecting

- Set `MA_URL` and `MA_TOKEN` in `docker-compose.yml` and restart
  the bridge (`docker compose restart govee-lan-bridge`).
  `GET /api/music/status` shows the connection state and the
  reason. The usual mistakes are: creating the token but
  forgetting to restart the bridge, or pasting the token while the
  `MA_TOKEN` line is still commented out (still starting with
  `#`).
- Presets do nothing for the same reason: presets need Music
  Assistant, because they start a playlist on an MA player. Check
  the MA connection first, then check the preset's player name
  matches a real player (`GET /api/music/players`) — a renamed or
  removed player silently strands the preset.
- Music sync runs but the beat never locks: local files need a
  library scan first (`POST /api/music/scan {"root": "/music"}`);
  streams (Spotify, Plexamp) use a BPM fallback and drift — that
  is expected, not a bug. True live beat detection for streams
  needs the live audio tap (`data/live_tap.json`; see Setup step 8
  in `docs/site/setup.html`). With no beat lock at all the engine
  falls back to a slow ambient fade — the lights never freeze or
  go dark.

### Still stuck?

- Restart the stack (`docker compose restart`, or a full
  `docker compose down && docker compose up -d`).
- Rebuild after a code change:
  `docker compose up --build -d`.
- Open an issue at
  <https://github.com/mtaylor45/govee-lan-bridge/issues> with the
  output of `GET /api/status` and the last lines of
  `docker compose logs govee-lan-bridge`. **Never paste tokens** —
  `MA_TOKEN`, `PLEX_TOKEN` and Spotify secrets live in `data/`
  and environment variables only, never in the repo or in an
  issue.

---

## Quick reference

| What | Address / command |
|---|---|
| Bridge web UI | `http://<host>:8055/` |
| Music Assistant UI | `http://<host>:8095` |
| Bridge status | `http://<host>:8055/api/status` |
| Music status | `http://<host>:8055/api/music/status` |
| Start the stack | `docker compose up --build -d` (from `~/govee-lan-bridge`) |
| Stop the stack | `docker compose down` |
| Restart the bridge | `docker compose restart govee-lan-bridge` |
| See the logs | `docker compose logs govee-lan-bridge` |
| Update the code | `git pull` then `docker compose up --build -d` |
| Docs (served by the bridge) | `http://<host>:8055/docs/` |
| Full setup reference | `docs/site/setup.html` in the repo |
| First-show evening | `docs/site/first-show.html` in the repo |
| Troubleshooting reference | `docs/site/troubleshooting.html` in the repo |

*Govee LAN Bridge v1.0.0 · MIT licence. Strobe safety reminder:
strobe is opt-in per preset, capped at 4 Hz by default (8 Hz
hard), and auto-disables the moment beat lock is lost.*
